"""The schedule: what cron runs, when every job ran last and when it runs next."""

import datetime as dt
import fcntl
import re
import shlex
import subprocess
import sys
from pathlib import Path

from .settings import ROOT, Problem

START, END = "# Sherboxd: start", "# Sherboxd: end"
# job: (when, name on the private page, what it does, is shown there with a button)
JOBS = {
    "feed": ("10 */2 * * *", "New films", "Reads your diary feed and updates the pages when something is new.", True),
    "refresh": ("30 7,19 * * *", "Full update", "Reads the feed and your list files, renews film details and averages, makes a backup.", True),
    "inbox": ("* * * * *", "Private page", "Picks up uploads, corrections and the buttons.", False),
}
OURS = re.compile(r"sherboxd\.py['\"]?\s+(feed|refresh|inbox)\b")
SHORT = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}
MONTHS = {n: i for i, n in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
DAYS = {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())}


# ---- cron ------------------------------------------------------------------------------------------
def crontab():
    try:
        found = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        raise Problem("This server has no cron, so nothing can be scheduled.")
    if found.returncode == 0:
        return found.stdout
    if "no crontab" in found.stderr.lower():
        return ""
    raise Problem(f"The schedule could not be read ({found.stderr.strip()}). Nothing was changed.")


def without_ours(text):
    return re.sub(rf"\n*^{START}$.*?^{END}$\n?", "\n", text, flags=re.S | re.M).strip("\n")


def save(settings, remove=False):
    """Puts our jobs into cron, or takes them out. All other lines stay. Returns (changed, number of other jobs)."""
    before = crontab()
    own = without_ours(before)
    run = f"{sys.executable} {ROOT / 'sherboxd.py'}"
    ours = "" if remove else "\n".join([START, *(f"{when} {run} {job} --quiet" for job, (when, *_) in JOBS.items()), END]) + "\n"
    new = (own + "\n\n" if own and ours else own + "\n" if own else "") + ours
    others = sum(1 for line in own.splitlines() if line.strip() and not line.lstrip().startswith("#"))
    if new == before:
        return False, others
    copy = settings.data / "crontab-before.txt"
    if before.strip() and not copy.is_file():
        copy.write_text(before)
    done = subprocess.run(["crontab", "-"], input=new, capture_output=True, text=True)
    if done.returncode or without_ours(crontab()) != own:
        subprocess.run(["crontab", "-"], input=before, text=True)
        raise Problem(f"The schedule could not be saved ({done.stderr.strip() or 'unknown reason'}). Your old one is still there.")
    return True, others


# ---- reading the times ---------------------------------------------------------------------------------
def _field(text, low, high, names=()):
    """One of the five fields of a cron line as a set of numbers."""
    out = set()
    for part in text.lower().split(","):
        span, _, step = part.partition("/")
        first, dash, last = span.partition("-")
        number = lambda v: names[v] if v in names else int(v)
        a, b = (low, high) if span == "*" else (number(first), number(last) if dash else high if step else number(first))
        if not low <= a <= high or not low <= b <= high:
            raise ValueError(text)
        out |= set(range(a, b + 1, int(step or 1)))
    return out


def runs(when, after):
    """All times a cron line fires after this moment, one by one. Nothing for lines like @reboot."""
    fields = SHORT.get(when.strip().lower(), when).split()
    try:
        minutes, hours = sorted(_field(fields[0], 0, 59)), sorted(_field(fields[1], 0, 23))
        dates, months, weekdays = _field(fields[2], 1, 31), _field(fields[3], 1, 12, MONTHS), {d % 7 for d in _field(fields[4], 0, 7, DAYS)}
    except (ValueError, IndexError):
        return
    either = not fields[2].startswith("*") and not fields[4].startswith("*")  # cron: with both given, one of them is enough
    for ahead in range(1500):
        day = after.date() + dt.timedelta(days=ahead)
        by_date, by_weekday = day.day in dates, (day.weekday() + 1) % 7 in weekdays
        if day.month in months and (by_date or by_weekday if either else by_date and by_weekday):
            for hour in hours:
                for minute in minutes:
                    at = dt.datetime.combine(day, dt.time(hour, minute), after.tzinfo)
                    if at > after:
                        yield at


def words(when, now, zone):
    """A cron line in plain words, in the owner's time: every 2 hours, daily at 11:30 and 23:30."""
    day, end = [], now + dt.timedelta(days=1)
    for at in runs(when, now):
        if at > end:
            break
        day.append(at)
    fields = SHORT.get(when.strip().lower(), when).split()
    if not day or len(fields) != 5 or any(f != "*" for f in fields[2:]):
        return when.strip()
    gaps = {(b - a).total_seconds() / 60 for a, b in zip(day, day[1:])}
    if len(day) > 4 and len(gaps) == 1:
        gap = int(gaps.pop())
        many, unit = (gap // 60, "hour") if gap % 60 == 0 else (gap, "minute")
        return f"every {unit}" if many == 1 else f"every {many} {unit}s"
    if len(day) > 4:
        return f"{len(day)} times a day"
    times = sorted(f"{at.astimezone(zone):%H:%M}" for at in day)
    return "daily at " + (", ".join(times[:-1]) + " and " if times[1:] else "") + times[-1]


def lines(text):
    """(when, command) for every job in the crontab."""
    for line in text.splitlines():
        found = re.match(r"\s*(@\w+|(?:[^\s#=]+\s+){4}[^\s#=]+)\s+(\S.*)$", line)
        if found:
            yield found.group(1), found.group(2)


def _log_of(command):
    """The file a job writes its output to, if the line says so."""
    try:
        parts = shlex.split(command, comments=True)
    except ValueError:
        return None
    for i, part in enumerate(parts):
        found = re.fullmatch(r"1?>>?(.*)", part)
        name = (found.group(1) or (parts[i + 1] if i + 1 < len(parts) else "")) if found else ""
        if name.startswith("/") and name != "/dev/null":
            return Path(name)
    return None


# ---- the other jobs in cron, like the ones that make the list files ------------------------------------------
def others(settings, text):
    """Every job in cron that is not ours. Only the ones described under other_jobs in config.json get a button."""
    out, seen = [], set()
    for when, command in lines(text):
        if OURS.search(command):
            continue
        job = {"id": "", "when": when, "command": command, "log": _log_of(command)}
        for part, (name, about) in settings.raw.get("other_jobs", {}).items():
            if part in command:
                job.update(name=name, about=about)
                number = "other-" + re.sub(r"[^a-z0-9]+", "-", part.lower()).strip("-")
                if number not in seen and not re.search(r"(?<!\\)%", command):  # cron reads a % in its own way
                    seen.add(number)
                    job["id"] = number
                break
        else:
            found = re.findall(r"([\w.-]+\.(?:sh|py|mjs|js|php|pl|rb))\b", command)
            job.update(name=found[-1] if found else "Another job", about="Another job in your cron.")
        out.append(job)
    return out


def _files(settings, number):
    folder = settings.data / "jobs"
    folder.mkdir(exist_ok=True)
    return folder / f"{number}.lock", folder / f"{number}.code"


def working(settings, number):
    """The job holds a lock as long as it works. It lets go of it by itself, also when it is killed."""
    lock, _ = _files(settings, number)
    if not lock.is_file():
        return False
    with open(lock, "a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
    return False


def start(settings, number):
    """Starts one of the other jobs with exactly the line that is in cron, and does not wait for it.

    The name can come from the private page, the command never does. True if it was started.
    """
    job = next((j for j in others(settings, crontab()) if j["id"] and j["id"] == number), None)
    if not job:
        return False
    lock, code = _files(settings, number)
    with open(lock, "a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False  # it is working already
        code.unlink(missing_ok=True)
        file.truncate(0)
        file.write(dt.datetime.now(settings.zone).isoformat(timespec="seconds"))
        file.flush()
        command = job["command"].replace("\\%", "%")
        subprocess.Popen(["/bin/sh", "-c", f"(\n{command}\n)\necho $? > {shlex.quote(str(code))}"], cwd=Path.home(), start_new_session=True, pass_fds=[file.fileno()],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def _other(settings, job, now, stamp):
    """One of the other jobs for the private page: when it ran, and how it went if a button started it."""
    out = {"id": job["id"], "name": job["name"], "about": job["about"], "button": bool(job["id"]), "ok": None, "note": "", "seconds": None, "since": None}
    log, last = job["log"], None
    try:
        last = dt.datetime.fromtimestamp(log.stat().st_mtime, settings.zone) if log else None
    except OSError:
        pass
    if job["id"]:
        lock, code = _files(settings, job["id"])
        try:
            began = dt.datetime.fromisoformat(lock.read_text())
        except (OSError, ValueError):
            began = None
        following = next(runs(job["when"], began.astimezone()), None) if began else None
        if began and working(settings, job["id"]):
            out["since"] = stamp(began)
        elif began and (following is None or following > now):  # cron has not started it since
            last, out["ok"], out["note"] = began, False, "It was stopped halfway, for example by a restart of the server."
            if code.is_file():
                out["ok"] = code.read_text().strip() == "0"
                out["note"] = "Done." if out["ok"] else f"Not everything worked{f', see {log.name}' if log else ''}."
                out["seconds"] = round(code.stat().st_mtime - began.timestamp())
    return {**out, "last": stamp(last)}


def overview(settings, state, now=None):
    """Everything the private page shows about the schedule."""
    now = now or dt.datetime.now(settings.zone)
    try:
        text = crontab()
    except Problem:
        text = ""
    server, stamp = now.astimezone(), lambda t: t.astimezone(settings.zone).isoformat(timespec="seconds") if t else None
    ours = {found.group(1): when for when, command in lines(text) if (found := OURS.search(command))}
    done, out = state.get("runs", {}), []
    for job, (_, name, about, shown) in JOBS.items():
        if not shown:
            continue
        when, last = ours.get(job), done.get(job, {})
        out.append({"id": job, "name": name, "about": about, "button": True, "when": words(when, server, settings.zone) if when else "not in cron",
                    "last": last.get("at"), "ok": last.get("ok"), "note": last.get("note", ""), "seconds": last.get("seconds"),
                    "next": stamp(next(runs(when, server), None)) if when else None})
    for job in others(settings, text):
        out.append({**_other(settings, job, now, stamp), "when": words(job["when"], server, settings.zone), "next": stamp(next(runs(job["when"], server), None))})
    return {"now": stamp(now), "zone": settings.raw["timezone"], "running": state.get("running"), "jobs": out}
