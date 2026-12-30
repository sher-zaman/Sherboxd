"""The jobs: read the feed, read the lists, check the inbox, build and publish the pages."""

import datetime as dt
import fcntl
import json
import os
import shutil
import time
import traceback
from pathlib import Path

from . import dataset, export_zip, feed
from .library import Library
from .lists import ListFiles, watchlist_changes
from .pages import Pages
from .publish import Site, own_avatar, write_private
from .settings import Problem
from .state import State
from .stats import Stats
from .tmdb import Tmdb

REFRESH_PER_RUN = 300  # how many old films are fetched again in one go


class Busy(Exception):
    pass


class Job:
    """One run of Sherboxd. Only one can work at a time."""

    def __init__(self, settings, wait=0, quiet=False):
        self.settings, self.quiet = settings, quiet
        settings.data.mkdir(parents=True, exist_ok=True)
        self._lock(wait)
        self.state = State(settings.data / "state.db")
        self.parquet = settings.data / "films.parquet"
        self.dataset_file = settings.data / "dataset.db"

    def _lock(self, wait):
        self.lock = open(self.settings.data / "lock", "a")
        until = time.time() + wait
        while True:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                if time.time() > until:
                    raise Busy
                time.sleep(2)

    def say(self, text):
        line = f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M:%S} {text}"
        log = self.settings.data / "log.txt"
        if log.is_file() and log.stat().st_size > 1_000_000:
            os.replace(log, self.settings.data / "log.old.txt")
        with open(log, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if not self.quiet:
            print(text, flush=True)

    # ---- problems are shown on the private page until they are solved -------------------
    def problem(self, about, text):
        found = self.state.get("problems", {})
        if text is None:
            if found.pop(about, None) is None:
                return
        else:
            since = found.get(about, {}).get("since") or self.settings.now().isoformat(timespec="minutes")
            found[about] = {"text": str(text), "since": since}
            self.say(f"PROBLEM ({about}): {text}")
        self.state.set("problems", found)

    def write_status(self, library=None):
        """What the private page shows."""
        if library is not None:
            doubtful = [{"key": f.key, "name": f.name, "year": f.year, "why": f.doubt, "link": f.link,
                         "tmdb": f"https://www.themoviedb.org/{f.kind}/{f.tmdb}" if f.tmdb else ""} for f in library.doubtful()]
            self.state.set("doubtful", doubtful)
            self.state.set("counts", {"films": len(library.films), "entries": len(library.entries)})
        body = {
            "now": self.settings.now().isoformat(timespec="minutes"),
            "built": self.state.get("built"), "feed": self.state.get("feed_checked"), "zip": self.state.get("zip"),
            "counts": self.state.get("counts", {}), "problems": list(self.state.get("problems", {}).values()),
            "doubtful": self.state.get("doubtful", []), "upload": self.state.get("upload"),
        }
        try:
            write_private(self.settings, "status.json", json.dumps(body, ensure_ascii=False).encode())
        except OSError as error:
            self.say(f"The private page could not be updated: {error}")

    # ---- reading ---------------------------------------------------------------------------
    def read_feed(self):
        """True when there is something new in the diary."""
        try:
            entries, lists = feed.parse(feed.fetch(self.settings))
        except Problem as error:
            # one missed look is normal, a whole day is not
            missed = self.state.get("feed_missed", 0) + 1
            self.state.set("feed_missed", missed)
            self.say(f"Feed: {error}")
            if missed >= 12:
                self.problem("feed", error)
            return False
        self.state.set("feed_missed", 0)
        self.problem("feed", None)
        changed = feed.store(self.state, entries, lists)
        self.state.set("feed_checked", self.settings.now().isoformat(timespec="minutes"))
        gap = self.state.get("feed_gap")
        self.problem("feed gap", "More than ten films were logged since the last look, so some may be missing here. A new export zip brings them in." if gap else None)
        self.say(f"Feed: {len(entries)} entries read, {'something changed' if changed else 'nothing new'}")
        return changed

    def update_dataset(self, force=False):
        """Looks for a new version of the averages and themes, and installs it."""
        try:
            version, size = dataset.newest_version(self.settings)
            current = dataset.Dataset(self.dataset_file).info("version")
            if version == current and not force:
                self.problem("dataset", None)
                return False
            if not (self.parquet.is_file() and current is None and self.parquet.stat().st_size == size):
                self.say("Dataset: downloading a new version (about 50 MB)")
                dataset.download(self.settings, self.parquet, size, version)
            count = dataset.build(self.parquet, self.dataset_file, version, self.say)
            self.say(f"Dataset: {count:,} films ready")
            self.problem("dataset", None)
            return True
        except Problem as error:
            if self.dataset_file.is_file():
                self.say(f"Dataset: {error}")  # the old one still works, so this is not urgent
            else:
                self.problem("dataset", error)
            return False

    def dataset_from_file(self, path):
        if Path(path).resolve() != self.parquet.resolve():
            shutil.copyfile(path, self.parquet)
        count = dataset.build(self.parquet, self.dataset_file, None, self.say)
        self.say(f"Dataset: {count:,} films ready")

    # ---- building ----------------------------------------------------------------------------
    def build(self, refresh=0):
        """Works everything out and publishes it. The old pages stay when anything looks wrong."""
        started, settings = time.time(), self.settings
        if not self.state.get("zip"):
            raise Problem("There is no export zip yet, so there is nothing to show.")
        tmdb = Tmdb(settings, settings.tmdb_key())
        lists = ListFiles(settings, self.state)
        library = Library(settings, self.state, dataset.Dataset(self.dataset_file), tmdb, lists)
        stats = Stats(library, settings)
        names = lambda films: [f"{f.kind}/{f.tmdb}" for f in films if f.tmdb]
        tell = lambda text: self.say(f"TMDB: {text} films")
        fetched = 0
        try:
            library.search_missing()
            fetched += tmdb.fetch(names(library.films.values()), refresh, tell)
            library.fill(library.films.values())
            years = stats.years()
            blocks = [*stats.top_tabs(), *stats.featured("allstats", settings.limits["featured_lists_main"])]
            for year in years:
                blocks += stats.featured(f"top{year}", 1) + stats.featured(f"yir{year}", settings.limits["featured_lists_year"])
                stats.yet_to_see(year)
            fetched += tmdb.fetch(names(library.others.values()), refresh)
            fetched += tmdb.fetch([f"collection/{f.collection[0]}" for f in library.films.values() if f.collection])
            fetched += tmdb.fetch([f"{f.kind}/{f.tmdb}/pictures" for b in blocks for f in b["films"][:1] if f.tmdb])
            self.problem("tmdb", None)
        except Problem as error:
            self.problem("tmdb", error)
        if tmdb.odd:
            self.say(f"TMDB: {len(tmdb.odd)} answers could not be used, for example {'; '.join(tmdb.odd[:3])}")
        library.fill([*library.films.values(), *library.others.values()])
        library.check_titles()
        known = sum(1 for f in library.films.values() if f.poster or f.cast or f.minutes)
        if known < len(library.films) * 0.9:
            raise Problem(f"Only {known} of {len(library.films)} films have details so far, so the pages were not changed.")
        self._learn_names(library)

        site = Site(settings)
        assets = site.assets()
        site.private_page(assets)
        avatar = own_avatar(settings, site)
        backdrops = self._backdrops(site, tmdb, stats)
        pages = Pages(settings, stats, assets, f"{urlbase(settings)}/{avatar}" if avatar else None, backdrops)
        finished = {"index.html": pages.main(stats.main())}
        for year in stats.years():
            finished[f"{year}/index.html"] = pages.year(stats.year(year))
        self._check(finished, library)
        for name in sorted(finished, reverse=True):  # the front page last
            site.write(name, finished[name].encode("utf-8"))
        site.tidy({*backdrops.values(), *([avatar] if avatar else [])}, finished)
        self.state.set("built", settings.now().isoformat(timespec="minutes"))
        self.state.set("published", {"films": len(library.films), "zip": (self.state.get("zip") or {}).get("made", "")})
        self.problem("build", None)
        self.write_status(library)
        self.say(f"Pages: {len(finished)} published, {len(library.films):,} films, {len(library.entries):,} diary entries, {fetched} things from TMDB, {time.time() - started:.0f} seconds")
        return library

    def _learn_names(self, library):
        """Lets the dataset tell how people are written in links. Only needed after bigger changes."""
        slugs = {f.slug for f in library.films.values() if f.slug}
        known = int(library.dataset.info("people_for") or 0)
        if library.dataset.ready and self.parquet.is_file() and abs(len(slugs) - known) > 40:
            try:
                dataset.add_people(self.parquet, self.dataset_file, slugs)
                library.people = dataset.Dataset(self.dataset_file).people()
            except Problem as error:  # links to people are then worked out from their names
                self.say(f"Dataset: {error}")

    def _backdrops(self, site, tmdb, stats):
        """One wide picture per list, from its first film that has one."""
        blocks = [*stats.top_tabs(), *stats.featured("allstats", self.settings.limits["featured_lists_main"])]
        for year in stats.years():
            blocks += stats.featured(f"top{year}", 1) + stats.featured(f"yir{year}", self.settings.limits["featured_lists_year"])
        found = {}
        for block in blocks:
            for film in block["films"][:6]:
                if film.key in found:
                    break
                paths = tmdb.pictures(film.kind, film.tmdb) if film.tmdb else []
                path = paths[0] if paths else film.backdrop
                if not path:
                    continue
                file = site.picture(f"{self.settings.tmdb_images}/w1280{path}", path.strip("/").replace("/", "-"))
                if file:
                    found[film.key] = file
                    break
        return found

    def _check(self, finished, library):
        """The last look before anything goes online."""
        before = self.state.get("published")
        made = (self.state.get("zip") or {}).get("made", "")
        if before and before.get("zip") == made and len(library.films) < before["films"] * 0.95:
            raise Problem(f"The new pages have only {len(library.films)} films, the old ones {before['films']}. Nothing was changed.")
        for name, page in finished.items():
            if not page.rstrip().endswith("</html>") or len(page) < 20000 or "Traceback" in page:
                raise Problem(f"The page {name} did not come out right. The old pages stay online.")

    # ---- the jobs ------------------------------------------------------------------------------
    def run(self, work):
        """Runs one job. Whatever goes wrong ends up as a line on the private page, never as a broken site."""
        try:
            work()
            return True
        except Problem as error:
            self.problem("build", error)
        except Exception as error:
            self.problem("build", f"Something unexpected went wrong ({type(error).__name__}). Details are in log.txt. The old pages stay online.")
            self.say(traceback.format_exc())
        self.write_status()
        return False

    def feed_job(self):
        changed = self.read_feed()
        built = self.state.get("built") or ""
        new_day = built[:10] != self.settings.today().isoformat()
        if changed or new_day or self.state.get("problems", {}).get("tmdb") or self.state.get("problems", {}).get("build"):
            self.build()
        else:
            self.write_status()

    def refresh_job(self):
        self.read_feed()
        self.update_dataset()
        library = self.build(refresh=REFRESH_PER_RUN)
        logged = {e.film.slug: e.day for e in library.entries if e.film.slug}
        watchlist_changes(self.state, library.lists.watchlist, logged, self.settings.today().isoformat())
        self.backup()
        self.write_status(library)

    def backup(self):
        folder = self.settings.data / "backups"
        self.state.backup(folder / f"state-{self.settings.today():%Y-%m-%d}.db")
        for old in sorted(folder.glob("state-*.db"))[:-14]:
            old.unlink()

    def load_zip(self, path, name=None, force=False):
        facts = export_zip.load(self.state, Path(path), self.settings.username, name, force)
        kept = self.settings.data / "exports"
        kept.mkdir(exist_ok=True)
        shutil.copyfile(path, kept / f"letterboxd-{facts['made'][:10]}.zip")
        for old in sorted(kept.glob("letterboxd-*.zip"))[:-3]:
            old.unlink()
        self.say(f"Export zip from {facts['made'][:10]}: {facts['films']:,} films, {facts['entries']:,} diary entries")
        return facts

    def inbox_job(self):
        """Handles what came in through the private page. Quiet when there is nothing."""
        inbox = self.settings.private / "inbox"
        zip_file, note, fixes = inbox / "export.zip", inbox / "export.json", inbox / "fixes.json"
        work = False
        if zip_file.is_file() and note.is_file():
            work = True
            taken = inbox / "taken.zip"  # a second upload in the meantime waits for the next run
            os.replace(zip_file, taken)
            try:
                name = str(json.loads(note.read_text(encoding="utf-8")).get("name") or "")
            except (OSError, ValueError, AttributeError):
                name = ""
            note.unlink(missing_ok=True)
            result = {"id": (self.state.get("upload") or {}).get("id", 0) + 1, "at": self.settings.now().isoformat(timespec="minutes")}
            try:
                facts = self.load_zip(taken, name)
                self.state.set("upload", {**result, "ok": True, "text": f"Export from {facts['made'][:10]} is in use: {facts['films']:,} films and {facts['entries']:,} diary entries."})
                self.read_feed()
            except Problem as error:
                self.state.set("upload", {**result, "ok": False, "text": str(error)})
                self.say(f"Upload: {error}")
            finally:
                taken.unlink(missing_ok=True)
        for left in inbox.glob("*.part"):  # an upload that was never finished
            if time.time() - left.stat().st_mtime > 86400:
                left.unlink(missing_ok=True)
        if fixes.is_file():
            work = self._take_fixes(fixes) or work
        if work:
            self.build()
        return work

    def _take_fixes(self, path):
        taking = path.with_name("fixes.taking.json")
        os.replace(path, taking)
        try:
            wishes = json.loads(taking.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            wishes = []
        finally:
            taking.unlink(missing_ok=True)
        known = {d["key"] for d in self.state.get("doubtful", [])}
        now, done = self.settings.now().isoformat(timespec="minutes"), 0
        with self.state.db as db:
            for wish in wishes if isinstance(wishes, list) else []:
                if not isinstance(wish, dict) or wish.get("film") not in known:
                    continue
                if wish.get("ok") is True:
                    db.execute("INSERT OR REPLACE INTO accepted VALUES(?,?)", (wish["film"], now))
                    done += 1
                elif wish.get("kind") in ("movie", "tv") and isinstance(wish.get("tmdb"), int) and wish["tmdb"] > 0:
                    db.execute("INSERT OR REPLACE INTO fix VALUES(?,?,?,?)", (wish["film"], wish["kind"], wish["tmdb"], now))
                    done += 1
        if done:
            self.say(f"Fixes: {done} taken over")
        return bool(done)


def urlbase(settings):
    from urllib.parse import urlsplit

    return urlsplit(settings.site).path.rstrip("/")
