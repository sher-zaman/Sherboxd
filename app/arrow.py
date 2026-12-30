"""Gets pyarrow, the only thing Sherboxd needs that does not come with Python.

It reads the dataset file and nothing else. If this Python does not have it, the
ready-made package is fetched from PyPI, checked against its fingerprint and kept in
the data folder. After an update of Python the right one is fetched again by itself.
"""

import hashlib
import importlib
import json
import os
import platform
import re
import shutil
import sys
import urllib.request
import zipfile

from . import VERSION
from .settings import Problem

INDEX = "https://pypi.org/pypi/pyarrow/json"
BY_HAND = "Install it by hand (pip install pyarrow) and try again."


def ready(folder, tell=None):
    """Makes "import pyarrow" work, or raises a Problem."""
    try:
        import pyarrow.parquet  # noqa: F401

        return
    except ImportError:
        pass
    here = folder / f"python-{sys.version_info.major}.{sys.version_info.minor}"
    if not (here / "pyarrow").is_dir():
        if tell:
            tell("Getting pyarrow from pypi.org, it reads the dataset (about 60 MB, once)")
        _fetch(here)
    sys.path.insert(0, str(here))
    importlib.invalidate_caches()
    try:
        import pyarrow.parquet  # noqa: F401
    except ImportError as error:
        raise Problem(f"pyarrow does not work on this server ({error}). {BY_HAND}")


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"Sherboxd/{VERSION}"}), timeout=60)


def _pick(files):
    """The package for this Python and this Linux."""
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    system, version = platform.libc_ver()
    for f in files:
        found = re.fullmatch(rf"pyarrow-[^-]+-{tag}-{tag}-(?:.*\.)?manylinux_(\d+)_(\d+)_(\w+)\.whl", f["filename"])
        if found and found.group(3) == platform.machine() and system == "glibc":
            if tuple(map(int, version.split(".")[:2])) >= (int(found.group(1)), int(found.group(2))):
                return f
    raise Problem(f"There is no ready-made pyarrow for this server. {BY_HAND}")


def _fetch(here):
    part, new = here.with_suffix(".part"), here.with_suffix(".new")
    here.parent.mkdir(parents=True, exist_ok=True)
    try:
        with _open(INDEX) as answer:
            chosen = _pick(json.load(answer)["urls"])
        check = hashlib.sha256()
        with _open(chosen["url"]) as answer, open(part, "wb") as out:
            while block := answer.read(1 << 20):
                check.update(block)
                out.write(block)
        if check.hexdigest() != chosen["digests"]["sha256"]:
            raise Problem("The download of pyarrow was damaged. Please try again.")
        shutil.rmtree(new, ignore_errors=True)
        with zipfile.ZipFile(part) as wheel:
            wheel.extractall(new)
        shutil.rmtree(here, ignore_errors=True)
        os.replace(new, here)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        raise Problem(f"pyarrow could not be fetched from pypi.org ({type(error).__name__}). {BY_HAND}")
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(new, ignore_errors=True)
