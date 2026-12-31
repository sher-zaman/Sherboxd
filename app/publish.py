"""Puts finished files into the website folder, one safe step at a time."""

import hashlib
import json
import os
import shutil
import time
import urllib.request

from . import VERSION
from .settings import ROOT, Problem
from .tmdb import KEEP, LIMIT

ASSETS = ROOT / "assets"


class Site:
    def __init__(self, settings):
        self.settings = settings
        self.web = settings.web
        self.store = settings.data / "pictures"
        self.store.mkdir(parents=True, exist_ok=True)
        self.renewals = 10  # old pictures fetched again in one run, so a slow TMDB never holds everything up
        if not self.web.is_dir():
            raise Problem(f"The website folder {self.web} was not found. Is the web app installed?")

    def folder(self, path):
        for part in [*reversed(path.relative_to(self.web).parents), path.relative_to(self.web)]:
            here = self.web / part
            if here != self.web and not here.is_dir():
                here.mkdir()
                os.chmod(here, 0o755)  # everybody may read, only Sherboxd may change
        return path

    def write(self, name, body):
        """Writes next to the old file and swaps them, so a visitor never gets half a file."""
        target = self.web / name
        self.folder(target.parent)
        if target.is_file() and target.stat().st_size == len(body) and target.read_bytes() == body:
            return False
        part = target.with_name(f".{target.name}.new")
        part.write_bytes(body)
        os.chmod(part, 0o644)
        os.replace(part, target)
        return True

    def assets(self):
        """Copies styles, scripts, fonts and the map. Their names change with their content, so browsers never show old ones."""
        names, keep = {}, set()
        for source in sorted(p for p in ASSETS.rglob("*") if p.is_file()):
            name = source.relative_to(ASSETS).as_posix()
            body = source.read_bytes()
            shown = name
            if "/" not in name:
                shown = f"{source.stem}.{hashlib.sha256(body).hexdigest()[:10]}{source.suffix}"
                names[name] = shown
            self.write(f"assets/{shown}", body)
            keep.add(self.web / "assets" / shown)
        for old in (self.web / "assets").iterdir():
            if old.is_file() and old not in keep and old.name != "index.html" and time.time() - old.stat().st_mtime > 7 * 86400:
                old.unlink()
        return names

    def private_page(self, names):
        """The upload page. It only learns where its folder is, never what is in it."""
        from urllib.parse import urlsplit

        here, site = self.web / "upload", urlsplit(self.settings.site)
        base = site.path.rstrip("/")
        script = (ROOT / "web" / "upload.js").read_bytes()
        page = (ROOT / "web" / "upload.php").read_text(encoding="utf-8")
        for word, value in {
            "__PRIVATE__": os.path.relpath(self.settings.private, here), "__PATH__": f"{base}/upload/", "__SECURE__": "true" if site.scheme == "https" else "false",
            "__BASE__": base, "__STYLE__": names["style.css"], "__ICON__": names["icon.svg"], "__STAMP__": hashlib.sha256(script).hexdigest()[:10], "__CODE__": str(ROOT),
        }.items():
            page = page.replace(word, value)
        self.write("upload/page.js", script)
        self.write("upload/index.php", page.encode("utf-8"))

    def picture(self, address, name, renew=False):
        """Fetches a picture, keeps it in the data folder and copies it to the site. None if it fails.

        With renew it is fetched again after five months, because TMDB allows keeping its pictures for six at most.
        """
        kept = self.store / name
        age = time.time() - kept.stat().st_mtime if kept.is_file() else None
        if age is None:
            if not self._download(address, kept):
                return None
        elif renew and age > KEEP and self.renewals > 0:
            self.renewals = self.renewals - 1 if self._download(address, kept) else 0  # one that fails is enough for this run
        if renew and age is not None and time.time() - kept.stat().st_mtime > LIMIT:
            kept.unlink()
            return None
        self.write(f"img/{name}", kept.read_bytes())
        return f"img/{name}"

    @staticmethod
    def _download(address, kept):
        try:
            request = urllib.request.Request(address, headers={"User-Agent": f"Sherboxd/{VERSION}"})
            with urllib.request.urlopen(request, timeout=40) as answer:
                body = answer.read(12 * 1024 * 1024)
        except (OSError, ValueError):
            return False
        if not body.startswith((b"\xff\xd8", b"\x89PNG", b"RIFF")):
            return False
        part = kept.with_suffix(".part")
        part.write_bytes(body)
        os.replace(part, kept)
        return True

    def tidy(self, pictures, pages):
        """Removes pictures and year pages that are not used any more, and hides the folder listings."""
        folder = self.web / "img"
        if folder.is_dir():
            for old in folder.iterdir():
                if old.name != "index.html" and f"img/{old.name}" not in pictures:
                    old.unlink()
        for old in self.store.iterdir():  # kept for a while, a list can get its old first film back
            if f"img/{old.name}" not in pictures and time.time() - old.stat().st_mtime > KEEP:
                old.unlink()
        listed = self.settings.data / "pages.json"
        before = set(json.loads(listed.read_text())) if listed.is_file() else set()
        for gone in before - set(pages):
            target = self.web / gone
            if target.is_file():
                target.unlink()
                if target.parent != self.web and not any(target.parent.iterdir()):
                    target.parent.rmdir()
        listed.write_text(json.dumps(sorted(pages)))
        for name in ("assets", "assets/fonts", "img"):
            if (self.web / name).is_dir():
                self.write(f"{name}/index.html", b"")


def avatar_address(settings):
    """The owner's own picture: the link his list script has already found, if there is one."""
    try:
        found = json.loads((settings.lists / "profile-state.json").read_text(encoding="utf-8")).get("avatar") or ""
    except (OSError, ValueError, AttributeError):
        return None
    return found if found.startswith("https://a.ltrbxd.com/") else None


def own_avatar(settings, site):
    """avatar.jpg or avatar.png in the data folder wins over everything else."""
    for name in ("avatar.jpg", "avatar.png"):
        mine = settings.data / name
        if mine.is_file():
            shown = f"avatar-{hashlib.sha256(mine.read_bytes()).hexdigest()[:10]}{mine.suffix}"
            shutil.copyfile(mine, site.store / shown)
            return site.picture("", shown)
    address = avatar_address(settings)
    if address:
        return site.picture(address, f"avatar-{hashlib.sha256(address.encode()).hexdigest()[:10]}.jpg")
    return None


def set_mode(path, mode):
    """Changes who may use a file, also when it was handed to the web app before."""
    try:
        os.chmod(path, mode)
    except PermissionError:
        os.chown(path, os.geteuid(), os.getegid())
        os.chmod(path, mode)


def _hand_over(settings, path, mode):
    """Gives a file or folder to the web app. Sherboxd keeps its own access through the group,
    because on some servers even root may not open the files of others."""
    if settings.private_open:  # this server does not let us give files away, so everybody who finds the folder may use it
        mode |= (mode >> 3) & 0o7
    try:
        set_mode(path, mode)
        os.chown(path, settings.private_owner[0] if settings.private_owner else settings.web.stat().st_uid, os.getegid())
    except OSError:
        pass


def private_folder(settings):
    """The folder that only the web app and Sherboxd can read. New files in it get our group."""
    for path in (settings.private, settings.private / "inbox"):
        path.mkdir(parents=True, exist_ok=True)
        _hand_over(settings, path, 0o2770)
    return settings.private


def write_private(settings, name, body):
    target = private_folder(settings) / name
    part = target.with_name(f".{name}.new")
    part.write_bytes(body)
    _hand_over(settings, part, 0o660)
    os.replace(part, target)
