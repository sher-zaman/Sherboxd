"""The jobs: read the feed, read the lists, check the inbox, build and publish the pages."""

import datetime as dt
import fcntl
import json
import os
import re
import shutil
import time
import traceback
from pathlib import Path

from . import dataset, export_zip, feed, schedule
from .library import Library
from .lists import ListFiles, watchlist_changes
from .pages import Pages
from .publish import Site, own_avatar, write_private
from .settings import Problem
from .state import State
from .stats import Stats
from .tmdb import Tmdb

REFRESH_PER_RUN = 300  # how many old films are fetched again in one go
REPO = re.compile(r"[A-Za-z0-9][\w.-]{0,95}/[A-Za-z0-9][\w.-]{0,95}", re.A)  # author/name on Hugging Face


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
        self.before = (settings.data / "films-before.parquet", settings.data / "dataset-before.db")  # to go back
        self.note, self.missed = "", None  # how this run went, for the private page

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
            "dataset": self._dataset_status(),
        }
        try:
            write_private(self.settings, "status.json", json.dumps(body, ensure_ascii=False).encode())
        except OSError as error:
            self.say(f"The private page could not be updated: {error}")
        self.write_jobs()

    def write_jobs(self):
        """The schedule on the private page. Its time also shows that cron is alive."""
        try:
            write_private(self.settings, "jobs.json", json.dumps(schedule.overview(self.settings, self.state), ensure_ascii=False).encode())
        except OSError as error:
            self.say(f"The schedule could not be shown: {error}")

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
            self.missed = str(error)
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
        now = dataset.Dataset(self.dataset_file)
        source, current = now.source(self.settings), now.info("version")
        now.close()
        try:
            version, size = dataset.newest_version(self.settings, source["repo"], source["file"])
        except Problem as error:
            if self.dataset_file.is_file():
                self.say(f"Dataset: {error}")  # the old one still works, so this is not urgent
            else:
                self.problem("dataset", error)
            return False
        if not force:
            if version == current:
                self.problem("dataset", None)
                return False
            if version == self.state.get("dataset_refused"):
                return False
        new = self.settings.data / "films-new.parquet"
        try:
            if not (self.parquet.is_file() and current is None and self.parquet.stat().st_size == size):
                self.say("Dataset: downloading a new version (about 50 MB)")
                dataset.download(self.settings, new, size, version, source["repo"], source["file"])
            count = dataset.build(new if new.is_file() else self.parquet, self.dataset_file, version, self.say, source)
            if new.is_file():
                os.replace(new, self.parquet)
            self.say(f"Dataset: {count:,} films ready")
            self.problem("dataset", None)
            return True
        except Problem as error:
            if new.is_file():  # complete, but not usable: do not download it again twice a day
                self.state.set("dataset_refused", version)
                self.problem("dataset", f"There is a new version of the dataset, but it cannot be used. {error} The old averages stay in use.")
            elif self.dataset_file.is_file():
                self.say(f"Dataset: {error}")
            else:
                self.problem("dataset", error)
            return False
        finally:
            new.unlink(missing_ok=True)

    def dataset_from_file(self, path):
        if Path(path).resolve() != self.parquet.resolve():
            shutil.copyfile(path, self.parquet)
        count = dataset.build(self.parquet, self.dataset_file, None, self.say)
        self.say(f"Dataset: {count:,} films ready")

    def switch_dataset(self, repo):
        """Changes to another dataset, after checking it against the owner's films. The one in use is kept to go back."""
        now = dataset.Dataset(self.dataset_file)
        used = now.source(self.settings)["repo"] if now.ready else ""
        now.close()
        if used.lower() == repo.lower():
            raise Problem("This dataset is in use already. New versions of it are found automatically.")
        source, tables = dataset.look_up(self.settings, repo)
        parquet, target = self.settings.data / "films-new.parquet", self.settings.data / "dataset-new.db"
        films = [(r["name"], r["year"]) for r in self.state.rows("SELECT name, year FROM zip_film")]
        reason = None
        try:
            for file, version, size in tables:
                try:
                    self.say(f"Dataset: trying {file} from {repo} ({size / 1e6:.0f} MB)")
                    dataset.download(self.settings, parquet, size, version, repo, file)
                    count = dataset.build(parquet, target, version, self.say, {**source, "file": file})
                    break
                except Problem as error:  # maybe the next file is the film table
                    reason = reason or error
            else:
                raise reason
            old, new = dataset.Dataset(self.dataset_file), dataset.Dataset(target)
            known, without = dataset.compare(old, new, films) if old.ready else 0, new.info("without")
            old.close()
            new.close()
            if self.dataset_file.is_file() and self.parquet.is_file():
                os.replace(self.dataset_file, self.before[1])
                os.replace(self.parquet, self.before[0])
            os.replace(target, self.dataset_file)
            os.replace(parquet, self.parquet)
        finally:
            for left in (parquet, target):
                left.unlink(missing_ok=True)
        self.problem("dataset", None)
        self.state.set("dataset_refused", None)
        self.say(f"Dataset: now using {repo}")
        return (f"{source['name']} is in use now: {count:,} films, with averages for {known:,} of yours."
                + (f" It has no {without}, so those parts are missing on your pages." if without else ""))

    def dataset_back(self):
        """Swaps the dataset in use with the one before."""
        if not all(p.is_file() for p in self.before):
            raise Problem("There is no earlier dataset to go back to.")
        for now, before in ((self.dataset_file, self.before[1]), (self.parquet, self.before[0])):
            aside = now.with_name(now.name + ".aside")
            os.replace(now, aside)
            os.replace(before, now)
            os.replace(aside, before)
        self.problem("dataset", None)
        self.state.set("dataset_refused", None)
        old = dataset.Dataset(self.dataset_file)
        name = old.source(self.settings)["name"]
        old.close()
        self.say(f"Dataset: back to {name}")
        return f"{name} is in use again."

    def _dataset_status(self):
        now, before = dataset.Dataset(self.dataset_file), dataset.Dataset(self.before[1])
        facts = {**now.source(self.settings), "films": now._all("SELECT count(*) FROM film")[0][0] if now.ready else 0,
                 "before": before.source(self.settings)["name"] if before.ready and self.before[0].is_file() else None,
                 "result": self.state.get("dataset_result")}
        now.close()
        before.close()
        return facts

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
            tmdb.forget()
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
                file = site.picture(f"{self.settings.tmdb_images}/w1280{path}", path.strip("/").replace("/", "-"), renew=True)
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
    def run(self, work, name=None):
        """Runs one job. Whatever goes wrong ends up as a line on the private page, never as a broken site.

        name is the job in the schedule. Then the private page shows when it ran and how it went.
        """
        began, ok, self.note, self.missed = time.time(), False, "", None
        self._stopped_halfway()
        if name in schedule.JOBS and name != "inbox":  # the inbox only counts as working when something is in it
            self.working(name)
        try:
            work()
            ok = True
        except Problem as error:
            self.problem("build", error)
            self.note = str(error)
        except Exception as error:
            self.note = f"Something unexpected went wrong ({type(error).__name__}). Details are in log.txt."
            self.problem("build", f"{self.note} The old pages stay online.")
            self.say(traceback.format_exc())
        if name in schedule.JOBS:
            self._finished(name, began, ok and (name == "inbox" or not self.missed), self.note)
        if not ok:
            self.write_status()
        elif name in schedule.JOBS:
            self.write_jobs()
        return ok

    def working(self, name):
        self.state.set("running", {"job": name, "since": dt.datetime.now(self.settings.zone).isoformat(timespec="seconds")})
        self.write_jobs()

    def _finished(self, name, began, ok, note=""):
        runs = self.state.get("runs", {})
        runs[name] = {"at": dt.datetime.fromtimestamp(began, self.settings.zone).isoformat(timespec="seconds"), "ok": ok, "note": note, "seconds": round(time.time() - began)}
        self.state.set("runs", runs)
        self.state.set("running", None)

    def _stopped_halfway(self):
        """Only one run can work at a time. If another one still counts as working now, it was killed."""
        left = self.state.get("running")
        if left:
            runs = self.state.get("runs", {})
            runs[left["job"]] = {"at": left["since"], "ok": False, "note": "It was stopped halfway, for example by a restart of the server.", "seconds": None}
            self.state.set("runs", runs)
            self.state.set("running", None)

    def feed_job(self):
        changed = self.read_feed()
        built = self.state.get("built") or ""
        new_day = built[:10] != self.settings.today().isoformat()
        if changed or new_day or self.state.get("problems", {}).get("tmdb") or self.state.get("problems", {}).get("build"):
            self.build()
            self.note = "Something new, pages updated." if changed else "Pages updated."
        else:
            self.write_status()
            self.note = "Nothing new."
        self.note = self.missed or self.note

    def refresh_job(self):
        self.read_feed()
        self.update_dataset()
        library = self.build(refresh=REFRESH_PER_RUN)
        logged = {e.film.slug: e.day for e in library.entries if e.film.slug}
        watchlist_changes(self.state, library.lists.watchlist, logged, self.settings.today().isoformat())
        self.backup()
        self.write_status(library)
        self.note = "Pages updated, but the Letterboxd feed could not be read." if self.missed else "Pages updated."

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
        if any((inbox / name).is_file() for name in ("export.json", "fixes.json", "dataset.json")):
            self.working("inbox")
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
        if (inbox / "dataset.json").is_file():
            self._take_dataset(inbox / "dataset.json")
            return True
        if work:
            self.build()
            return True
        if self._others_done():
            self._run_inside("refresh", self.refresh_job)  # the new lists go onto the pages
            return True
        return self._take_buttons(inbox)

    def _others_done(self):
        """Is a list job ready that was started with a button?"""
        started = self.state.get("others", [])
        left = [job for job in started if schedule.working(self.settings, job)]
        if left != started:
            self.state.set("others", left)
        return len(left) < len(started)

    def _take_buttons(self, inbox):
        """A job that was started on the private page. It is the same job that cron runs."""
        for wish in sorted(inbox.glob("run-other-*.json")):  # these can take long, so they work on their own
            job = wish.stem.removeprefix("run-")
            if schedule.start(self.settings, job):
                self.say(f"Button: {job}")
                self.state.set("others", [*self.state.get("others", []), job])
            wish.unlink()
        for name, work in (("refresh", self.refresh_job), ("feed", self.feed_job)):
            wish = inbox / f"run-{name}.json"
            if wish.is_file():
                self.say(f"Button: {name}")
                self.working(name)
                wish.unlink()
                if name == "refresh":  # it reads the feed too
                    (inbox / "run-feed.json").unlink(missing_ok=True)
                self._run_inside(name, work)
                return True
        return False

    def _run_inside(self, name, work):
        """Runs another job from within the inbox."""
        self.state.set("running", None)
        self.run(work, name)
        self.note, self.missed = "", None  # this was about that job, not about the inbox

    def _take_dataset(self, path):
        """Another dataset was chosen on the private page. If the pages cannot be made with it, the old one comes back."""
        taking = path.with_name("dataset.taking.json")  # the private page says "being checked" as long as this is there
        try:
            wish = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            wish = {}
        os.replace(path, taking)
        taking.unlink(missing_ok=True)
        taking.write_text("{}", encoding="utf-8")
        wish = wish if isinstance(wish, dict) else {}
        repo, changed = wish.get("repo"), False
        result = {"id": (self.state.get("dataset_result") or {}).get("id", 0) + 1, "at": self.settings.now().isoformat(timespec="minutes")}
        try:
            if wish.get("back") is True:
                text = self.dataset_back()
            elif isinstance(repo, str) and REPO.fullmatch(repo):
                text = self.switch_dataset(repo)
            else:
                raise Problem("That was not the address of a dataset.")
            changed = True
            self.state.set("dataset_result", {**result, "ok": True, "text": text})
            self.build()
        except Exception as error:
            if not isinstance(error, Problem):
                self.say(traceback.format_exc())
            if changed:
                self.dataset_back()
                if repo:  # the one that did not work is not kept
                    for file in self.before:
                        file.unlink(missing_ok=True)
            text = str(error) if isinstance(error, Problem) else f"Something unexpected went wrong ({type(error).__name__}). The dataset was not changed."
            self.say(f"Dataset: {text}")
            self.state.set("dataset_result", {**result, "ok": False, "text": text})
            self.build()
        finally:
            taking.unlink(missing_ok=True)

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
