#!/usr/bin/env python3
"""Sets up Sherboxd on this server. It is safe to run it again at any time.

  python3 install.py              checks everything, asks for a password, fills the pages, adds the schedule
  python3 install.py --remove     takes the schedule out again (nothing else is deleted)
"""

import json
import os
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.request

if sys.version_info < (3, 11):
    sys.exit("Sherboxd needs Python 3.11 or newer.")

from app import VERSION, feed
from app.lists import ListFiles
from app.publish import private_folder, set_mode
from app.settings import ROOT, Problem, Settings
from app.tmdb import Tmdb
from app.update import Busy, Job
from sherboxd import set_password

START, END = "# Sherboxd: start", "# Sherboxd: end"
PROBE = """<?php
header('Content-Type: application/json');
header('Cache-Control: no-store');
echo json_encode(['sherboxd' => true, 'writes' => @file_put_contents(__DIR__ . '/%s', 'ok') === 2]);
"""


def head(text):
    print(f"\n{text}", flush=True)


def good(text):
    print(f"   ok   {text}", flush=True)


def note(text):
    print(f"   --   {text}", flush=True)


def get(address):
    request = urllib.request.Request(address, headers={"User-Agent": f"Sherboxd/{VERSION} setup"})
    with urllib.request.urlopen(request, timeout=20) as answer:
        return answer.read(2_000_000).decode("utf-8", "replace")


# ---- checks ---------------------------------------------------------------------------------
def check_folders(settings):
    good(f"Python {sys.version.split()[0]}")
    test = settings.web / f".sherboxd-{secrets.token_hex(6)}"
    try:
        test.write_text("ok")
        test.unlink()
    except OSError as error:
        raise Problem(f"Files cannot be written to the website folder {settings.web} ({error.strerror}).")
    good(f"Website folder: {settings.web}")
    settings.data.mkdir(parents=True, exist_ok=True)
    good(f"Data folder: {settings.data}")


def check_key(settings):
    film = Tmdb(settings, settings.tmdb_key()).ask("/movie/238")
    if not film.get("title"):
        raise Problem("TMDB answered in an unexpected way. Try again in a few minutes.")
    good("TMDB key works")
    if settings.key_file.stat().st_mode & 0o077:
        os.chmod(settings.key_file, 0o600)
        note("The key file could be read by others on this server. That is fixed now.")


def check_feed(settings):
    try:
        entries, _ = feed.parse(feed.fetch(settings))
        good(f"Your Letterboxd feed works: the {len(entries)} newest diary entries")
    except Problem as error:
        note(f"{error} Until then the pages show what is in your export.")


def check_lists(settings):
    lists = ListFiles(settings)
    good(f"List files: {len(lists.rings)} for the rings, {len(lists.mine)} of your own, {len(lists.watchlist.items) if lists.watchlist else 0:,} films on the watchlist")
    absent = [file for file, _, _ in settings.rings if file not in lists.rings]
    if absent:
        note("Rings without a file are left out: " + ", ".join(absent))


class Unreachable(Exception):
    """The website did not answer the way a website should."""


def ask_web_app(settings, open_door=False):
    """Lets the web app write a test file, with a page that is there for a moment.

    Returns the owner of that file as this server sees it, or None when it could not write.
    With open_door everybody may write for that moment, to find out who the web app is.
    """
    private = private_folder(settings)
    page = settings.web / f"check-{secrets.token_hex(16)}.php"
    file = private / "inbox" / f"check-{secrets.token_hex(8)}"
    try:
        if open_door:
            set_mode(private, 0o755)
            set_mode(private / "inbox", 0o777)
        page.write_text(PROBE % os.path.relpath(file, settings.web))
        os.chmod(page, 0o644)
        try:
            text = get(f"{settings.site}/{page.name}")
        except urllib.error.HTTPError as error:
            raise Unreachable(f"{settings.site} answered with error {error.code} for a test page. Is {settings.web} really its folder?")
        except OSError as error:
            raise Unreachable(f"{settings.site} could not be opened from this server ({getattr(error, 'reason', error)}).")
        if "<?php" in text:
            raise Problem("PHP does not run on this website. Sherboxd needs a web app with PHP for the private page.")
        try:
            right = json.loads(text)["sherboxd"] is True
        except (ValueError, KeyError, TypeError):
            right = False
        if not right:
            raise Problem(f"{settings.site} answered, but not from the folder {settings.web}. Check the folder in config.json.")
        return [file.stat().st_uid, file.stat().st_gid] if file.is_file() else None
    finally:
        page.unlink(missing_ok=True)
        file.unlink(missing_ok=True)
        private_folder(settings)


def hide_inside(settings):
    """Takes a hidden place with a secret name inside the website folder."""
    settings.remember({"folders": {"private": str(settings.web / f".sherboxd-{secrets.token_hex(16)}")}})
    private_folder(settings)


def check_web_app(settings):
    """Finds a place for the private folder that the web app and Sherboxd can both use."""
    try:
        private_folder(settings)
        os.listdir(settings.private / "inbox")
    except OSError:  # this server only lets us write inside the website folder
        hide_inside(settings)
    try:
        works = ask_web_app(settings)
        if not works:
            owner = ask_web_app(settings, open_door=True)
            if not owner and settings.web not in settings.private.parents:  # the web app only sees its own folder
                hide_inside(settings)
                owner = ask_web_app(settings, open_door=True)
            if owner:
                settings.remember({"private_owner": owner})
                works = ask_web_app(settings)
                if not works:
                    settings.remember({"private_open": True})
                    works = ask_web_app(settings)
    except Unreachable as error:
        note(str(error))
        note(f"Open {settings.site}/upload/ in your browser at the end. It should ask for a password.")
        return
    if works:
        good("The website works and can use the private folder")
    else:
        note("The web app cannot write to the private folder, so uploads will not work yet. The stats pages will.")


def check_result(settings):
    try:
        page = get(f"{settings.site}/")
    except OSError:
        return  # already told in step 1
    if "Sherboxd</title>" in page:
        good("Your page is online")
    else:
        note(f"{settings.site} shows something else. Is there another index file in {settings.web}?")


# ---- the schedule ------------------------------------------------------------------------------
def crontab():
    try:
        found = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    except FileNotFoundError:
        raise Problem("This server has no cron, so nothing can be scheduled.")
    if found.returncode == 0:
        return found.stdout
    if "no crontab" in found.stderr.lower():
        return ""
    raise Problem(f"The schedule could not be read ({found.stderr.strip()}). Nothing was changed.")


def without_ours(text):
    return re.sub(rf"\n*^{START}$.*?^{END}$\n?", "\n", text, flags=re.S | re.M).strip("\n")


def schedule(settings, remove=False):
    before = crontab()
    own = without_ours(before)
    run = f"{sys.executable} {ROOT / 'sherboxd.py'}"
    ours = "" if remove else (f"{START}\n10 */2 * * * {run} feed --quiet\n30 7,19 * * * {run} refresh --quiet\n*/5 * * * * {run} inbox --quiet\n{END}\n")
    new = (own + "\n\n" if own and ours else own + "\n" if own else "") + ours
    if new == before:
        good("The schedule was already right")
        return
    copy = settings.data / "crontab-before.txt"
    if before.strip() and not copy.is_file():
        copy.write_text(before)
    done = subprocess.run(["crontab", "-"], input=new, capture_output=True, text=True)
    if done.returncode or without_ours(crontab()) != own:
        subprocess.run(["crontab", "-"], input=before, text=True)
        raise Problem(f"The schedule could not be saved ({done.stderr.strip() or 'unknown reason'}). Your old one is still there.")
    lines = sum(1 for line in own.splitlines() if line.strip() and not line.lstrip().startswith("#"))
    good("Schedule removed" if remove else "Schedule added: new films every 2 hours, everything else twice a day, uploads every 5 minutes")
    if lines:
        good(f"Your own {lines} lines in cron were not touched")


# ---- all of it ------------------------------------------------------------------------------------
def newest_export(settings):
    """The newest export in the data folder. The date is in the file name."""
    found = sorted(settings.data.glob("letterboxd-*.zip"), key=lambda p: re.sub(r"\D", "", p.name))
    return found[-1] if found else None


def main():
    settings = Settings()
    if "--remove" in sys.argv:
        schedule(settings, remove=True)
        return
    print(f"Sherboxd {VERSION} for {settings.site}")
    head("1. Checking the server")
    check_folders(settings)
    check_key(settings)
    check_feed(settings)
    check_lists(settings)
    check_web_app(settings)

    head("2. Password for the private page")
    if (settings.private / "login.json").is_file():
        good("There is one already. To change it: python3 sherboxd.py password")
    else:
        print("   Nothing shows while you type. That is normal.")
        for tries in range(5):
            try:
                set_password(settings)
                break
            except Problem as error:
                print(f"   {error}")
        else:
            raise Problem("No password was set. Run this again when you are ready.")

    head("3. Averages, themes and your export")
    job = Job(settings, wait=900)
    if not job.dataset_file.is_file():
        given = settings.data / "films.parquet"
        if not job.update_dataset():
            if not given.is_file():
                raise Problem(f"The dataset could not be downloaded. Put films.parquet into {settings.data} and run this again.")
            job.dataset_from_file(given)
    else:
        good("Averages and themes are there")
    export = newest_export(settings)
    if export:
        try:
            job.load_zip(export)
        except Problem as error:
            if not job.state.get("zip"):
                raise
            note(str(error))
    elif not job.state.get("zip"):
        raise Problem(f"Put your Letterboxd export (letterboxd-...zip) into {settings.data} and run this again.")

    head("4. Film details from TMDB, and the pages (about 5 minutes the first time)")
    if not job.run(job.refresh_job):
        raise Problem("The pages could not be made. The reason is above. Nothing is lost, just run this again.")

    head("5. Schedule")
    schedule(settings)

    head("Done")
    check_result(settings)
    print(f"   Your page:      {settings.site}/")
    print(f"   Private page:   {settings.site}/upload/")
    doubtful = job.state.get("doubtful", [])
    if doubtful:
        print(f"   {len(doubtful)} films need a look. They are on the private page.")


if __name__ == "__main__":
    try:
        main()
    except Problem as error:
        sys.exit(f"\n   STOP  {error}")
    except PermissionError as error:
        sys.exit(f"\n   STOP  This server does not allow access to {error.filename}.")
    except Busy:
        sys.exit("\n   STOP  Sherboxd is busy with a scheduled run. Try again in a few minutes.")
    except KeyboardInterrupt:
        sys.exit("\n   Stopped. Run it again to go on.")
