"""Small helpers for names, links and Letterboxd's short codes."""

import re
import unicodedata

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_VALUE = {c: i for i, c in enumerate(_ALPHABET)}


def code_to_id(link):
    """https://boxd.it/hSkdhh -> 1637699789, the same number the feed uses for that entry.

    The short code is a base-62 number. Its last digit is the kind of thing
    (0 film, 1 diary entry) and the rest is the number itself.
    """
    code = link.rstrip("/").rsplit("/", 1)[-1]
    number = 0
    for char in code:
        if char not in _VALUE:
            raise ValueError(f"not a short link: {link}")
        number = number * 62 + _VALUE[char]
    return number // 10


def id_to_code(number, kind):
    number = number * 10 + kind
    out = ""
    while number:
        number, rest = divmod(number, 62)
        out = _ALPHABET[rest] + out
    return out or "0"


def norm(text):
    """A title without case, accents, spaces and punctuation, for comparing."""
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("&", "and")
    return re.sub(r"\W", "", text)


def film_key(name, year):
    return f"{norm(name)}|{year or ''}"


def slugify(text):
    """The way Letterboxd writes names in links: Robert Downey Jr. -> robert-downey-jr."""
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("ø", "o").replace("ł", "l").replace("đ", "d").replace("ß", "ss").replace("æ", "ae").replace("ı", "i")
    text = re.sub(r"['’.`]", "", text).replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def sort_title(text):
    return re.sub(r"^(the|a|an)\s+", "", text.lower()).strip()


def number(value):
    return f"{value:,}"


def plural(count, one, many=None):
    return f"{count:,} {one if count == 1 else (many or one + 's')}"


def ordinal(value):
    if 10 <= value % 100 <= 20:
        return f"{value}th"
    return f"{value}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(value % 10, 'th') }"
