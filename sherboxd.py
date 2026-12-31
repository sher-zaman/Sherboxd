#!/usr/bin/env python3
"""Sherboxd on the command line.

  feed       read the diary feed, build the pages when something is new  (every 2 hours)
  refresh    feed, lists, averages, TMDB, backup, and build the pages    (twice a day)
  inbox      take over uploads, film fixes and buttons                   (every minute)
  build      only build the pages again
  zip FILE   use this Letterboxd export (--force also accepts an older one)
  dataset [FILE]   get the averages and themes, or read them from a file
  password   set the password of the private page
  schedule   put these jobs into cron again, other lines stay
  status     show how things are
"""

import argparse
import getpass
import hashlib
import json
import os
import sys

if sys.version_info < (3, 11):
    sys.exit("Sherboxd needs Python 3.11 or newer.")

from app import schedule
from app.publish import write_private
from app.settings import Problem, Settings
from app.update import Busy, Job


def set_password(settings):
    first = getpass.getpass("New password for the private page (at least 10 characters): ")
    if len(first) < 10:
        raise Problem("That is too short. Nothing was changed.")
    if first != getpass.getpass("Type it again: "):
        raise Problem("The two were not the same. Nothing was changed.")
    salt, rounds = os.urandom(16), 600_000
    code = hashlib.pbkdf2_hmac("sha256", first.encode(), salt, rounds).hex()
    write_private(settings, "login.json", json.dumps({"salt": salt.hex(), "rounds": rounds, "code": code}).encode())
    print("Password saved.")


def show_status(settings, job):
    state = job.state
    zip_ = state.get("zip") or {}
    counts = state.get("counts", {})
    print(f"Films          {counts.get('films', 0):,}")
    print(f"Diary entries  {counts.get('entries', 0):,}")
    print(f"Export zip     {zip_.get('made', 'none')[:10]}")
    print(f"Feed read      {state.get('feed_checked') or 'not yet'}")
    print(f"Pages built    {state.get('built') or 'not yet'}")
    print(f"To check       {len(state.get('doubtful', []))} films")
    problems = state.get("problems", {})
    print(f"Problems       {'none' if not problems else ''}")
    for one in problems.values():
        print(f"  - {one['text']} (since {one['since']})")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["feed", "refresh", "inbox", "build", "zip", "dataset", "password", "schedule", "status"])
    parser.add_argument("file", nargs="?")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="only write to log.txt")
    given = parser.parse_args()
    settings = Settings()
    try:
        if given.what == "password":
            set_password(settings)
            return 0
        if given.what == "schedule":
            changed, others = schedule.save(settings)
            print("Schedule updated." if changed else "The schedule was already right.", f"The other {others} lines in cron were not touched." if others else "")
            return 0
        job = Job(settings, wait=0 if given.what in ("inbox", "status") else 900, quiet=given.quiet)
        if given.what == "status":
            show_status(settings, job)
        elif given.what == "zip":
            if not given.file:
                raise Problem("Say which file: sherboxd.py zip FILE")
            job.load_zip(given.file, os.path.basename(given.file), given.force)
        elif given.what == "dataset":
            if given.file:
                job.dataset_from_file(given.file)
            elif not job.update_dataset(given.force) and not job.dataset_file.is_file():
                return 1
        else:
            work = {"feed": job.feed_job, "refresh": job.refresh_job, "inbox": job.inbox_job, "build": job.build}[given.what]
            return 0 if job.run(work, given.what) else 1
    except Busy:
        if given.what not in ("inbox", "status"):
            print("Another run is still working. Try again in a few minutes.")
            return 1
        if given.what == "status":
            print("Sherboxd is working right now. Try again in a minute.")
    except Problem as error:
        print(f"Problem: {error}")
        return 1
    except KeyboardInterrupt:
        print("Stopped.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
