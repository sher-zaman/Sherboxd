"""Reads config.json, the folders and the private TMDB key."""

import datetime as dt
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Problem(Exception):
    """Something the owner can understand and fix. Shown as one plain sentence."""


def _merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


class Settings:
    def __init__(self, config=None):
        data = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        # config.local.json holds changes for one server. It is never put on GitHub.
        for extra in (ROOT / "config.local.json", os.environ.get("SHERBOXD_CONFIG")):
            if extra and Path(extra).is_file():
                _merge(data, json.loads(Path(extra).read_text(encoding="utf-8")))
        if config:
            _merge(data, config)
        self.raw = data
        self.username = data["username"].lower()
        self.name = data["name"]
        self.site = data["site"].rstrip("/")
        self.github = data.get("github", "").strip()
        self.limits = data["limits"]
        self.rings = data["rings"]
        folders = data["folders"]
        self.data = Path(folders["data"])
        self.lists = Path(folders["lists"])
        self.web = Path(folders["web"])
        self.private = Path(folders["private"])
        self.private_owner = data.get("private_owner")  # [user, group] of the web app, found by install.py
        self.private_open = bool(data.get("private_open"))  # set by install.py when files cannot be given to the web app
        self.key_file = Path(folders["key"])
        self.tmdb_api = data.get("tmdb_api", "https://api.themoviedb.org/3")
        self.tmdb_images = data.get("tmdb_images", "https://image.tmdb.org/t/p")
        self.feed_url = data.get("feed_url", f"https://letterboxd.com/{self.username}/rss/")
        self.dataset_repo = data.get("dataset_repo", "titouann/letterboxd-140M-movies-ratings-2026")
        self.dataset_host = data.get("dataset_host", "https://huggingface.co")
        self.profile = f"https://letterboxd.com/{self.username}"
        self._today = data.get("today")

    def remember(self, changes):
        """Keeps settings that only count for this server in config.local.json."""
        path = Path(os.environ.get("SHERBOXD_CONFIG") or ROOT / "config.local.json")
        try:
            kept = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        path.write_text(json.dumps(_merge(kept, changes), indent=2) + "\n", encoding="utf-8")
        self.__init__()

    # ---- time -------------------------------------------------------------
    @property
    def zone(self):
        try:
            from zoneinfo import ZoneInfo

            return ZoneInfo(self.raw["timezone"])
        except Exception:  # small servers may have no time zone files
            return dt.timezone(dt.timedelta(hours=self.raw.get("utc_offset_hours", 0)))

    def now(self):
        """The time now in the owner's own time zone."""
        if self._today:  # only for tests
            return dt.datetime.fromisoformat(self._today).replace(tzinfo=self.zone)
        return dt.datetime.now(self.zone)

    def today(self):
        return self.now().date()

    # ---- secrets ----------------------------------------------------------
    def tmdb_key(self):
        try:
            for line in self.key_file.read_text(encoding="utf-8").splitlines():
                name, _, value = line.partition("=")
                if name.strip() == "TMDB_API_KEY" and value.strip():
                    return value.strip().strip("\"'")
        except OSError:
            pass
        raise Problem(f"No TMDB key found. It should be in {self.key_file} as TMDB_API_KEY=...")
