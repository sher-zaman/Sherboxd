"""Turns the numbers from stats.py into HTML pages."""

import datetime as dt
import json
from html import escape as E
from urllib.parse import urlsplit

from .names import CREW
from .text import ordinal, plural

BARS = ('<rect x="2" y="12" width="5" height="10" rx="2.5" fill="#ff8000"/><rect x="9.5" y="2" width="5" height="20" rx="2.5" fill="#00d95a"/>'
        '<rect x="17" y="7" width="5" height="15" rx="2.5" fill="#40bcf4"/>')
# Icons: Tabler Icons (MIT).
SYMBOLS = """<svg hidden aria-hidden="true">
<symbol id="star" viewBox="1 1.2 22 21"><path d="M8.243 7.34l-6.38 .925l-.113 .023a1 1 0 0 0 -.44 1.684l4.622 4.499l-1.09 6.355l-.013 .11a1 1 0 0 0 1.464 .944l5.706 -3l5.693 3l.1 .046a1 1 0 0 0 1.352 -1.1l-1.091 -6.355l4.624 -4.5l.078 -.085a1 1 0 0 0 -.633 -1.62l-6.38 -.926l-2.852 -5.78a1 1 0 0 0 -1.794 0l-2.853 5.78z"/></symbol>
<symbol id="user" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 7a4 4 0 1 0 8 0a4 4 0 0 0 -8 0"/><path d="M6 21v-2a4 4 0 0 1 4 -4h4a4 4 0 0 1 4 4v2"/></symbol>
<symbol id="out" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 6h-6a2 2 0 0 0 -2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2 -2v-6"/><path d="M11 13l9 -9"/><path d="M15 4h5v5"/></symbol>
<symbol id="link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 15l6 -6"/><path d="M11 6l.463 -.536a5 5 0 0 1 7.071 7.072l-.534 .464"/><path d="M13 18l-.397 .534a5.068 5.068 0 0 1 -7.127 0a4.972 4.972 0 0 1 0 -7.071l.524 -.463"/></symbol>
<symbol id="arrow" viewBox="0 0 30 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M1 10h27"/><path d="M20 2l8 8l-8 8"/></symbol>
<symbol id="eye" viewBox="0 0 24 24" fill="none" stroke="#00d95a" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 12a2 2 0 1 0 4 0a2 2 0 0 0 -4 0"/><path d="M21 12c-2.4 4 -5.4 6 -9 6c-3.6 0 -6.6 -2 -9 -6c2.4 -4 5.4 -6 9 -6c3.6 0 6.6 2 9 6"/></symbol>
</svg>"""
LINE_COLOURS = ("#ff8000", "#00d95a", "#40bcf4")


def icon(name, size=None):
    return f'<svg aria-hidden="true"{f" width={size} height={size}" if size else ""}><use href="#{name}"/></svg>'


def attrs(**values):
    return "".join(f' {k.rstrip("_").replace("_", "-")}="{E(str(v))}"' for k, v in values.items() if v not in (None, "", False))


def tip(text, small=""):
    return attrs(data_t=text, data_s=small)


def out(link):
    """A link that leaves the site."""
    return f' href="{E(link)}" target="_blank" rel="noopener"' if link else ""


def stars(rating):
    full = int(rating)
    label = f"{rating:g} stars"
    return f'<span class="st" role="img" aria-label="{label}">' + '<svg><use href="#star"/></svg>' * full + ("<i>½</i>" if rating > full else "") + "</span>"


def colour(part):
    """Between green (0) and blue (1)."""
    return "#%02x%02x%02x" % (round(64 * part), round(217 - 29 * part), round(90 + 154 * part))


class Pages:
    def __init__(self, settings, stats, assets, avatar=None, backdrops=None):
        self.settings = settings
        self.stats = stats
        self.assets = assets  # plain name -> name with fingerprint
        self.avatar = avatar
        self.backdrops = backdrops or {}  # film key -> file on this site
        self.base = urlsplit(settings.site).path.rstrip("/")
        self.years = stats.years()
        self.name = settings.name
        self.art = self._art()

    # ---- pieces -------------------------------------------------------------------
    def asset(self, name):
        return f"{self.base}/assets/{self.assets.get(name, name)}"

    def picture(self, path, size):
        return f"{self.settings.tmdb_images}/{size}{path}"

    def poster(self, film, size="w185", rank=None, css=""):
        if film is None:
            return f'<i class="p e{css}"></i>'
        year = f" ({film.year})" if film.year else ""
        inside = f"<b>{rank}</b>" if rank else ""
        if film.poster:
            inside += f'<img src="{E(self.picture(film.poster, size))}" alt="{E(film.name)}" loading="lazy">'
        else:
            inside += f"<span>{E(film.name)}</span>"
        tag = "a" if film.link else "div"
        return f'<{tag} class="p{css}"{out(film.link)}{tip(film.name + year)}>{inside}</{tag}>'

    def face(self, size_class="face"):
        if self.avatar:
            return f'<img class="{size_class}" src="{E(self.avatar)}" alt="">'
        return f'<span class="{size_class}" aria-hidden="true">{E(self.name[:1])}</span>'

    def head(self, title, tabs="", css=""):
        return f'<div class="h{css}"><h2>{E(title)}</h2><i></i>{tabs}</div>'

    def tabs(self, ident, labels, css=""):
        if len(labels) < 2:
            return ""
        buttons = "".join(
            f'<button type="button" role="tab" id="{ident}-t{i}" aria-controls="{ident}-{i}" aria-selected="{"true" if i == 0 else "false"}"{"" if i == 0 else " tabindex=-1"}>{E(label)}</button>'
            for i, label in enumerate(labels))
        return f'<div class="tabs{css}" role="tablist">{buttons}</div>'

    @staticmethod
    def panels(ident, bodies):
        if len(bodies) < 2:
            return bodies[0] if bodies else ""
        return "".join(f'<div role="tabpanel" id="{ident}-{i}" aria-labelledby="{ident}-t{i}"{"" if i == 0 else " hidden"}>{body}</div>' for i, body in enumerate(bodies))

    def section(self, ident, title, parts, css=""):
        """One section. parts is [(tab label, html)]; empty parts are left out."""
        parts = [(label, body) for label, body in parts if body]
        if not parts:
            return ""
        return (f'<section class="s wrap{css}" id="{ident}">{self.head(title, self.tabs(ident, [p[0] for p in parts]))}'
                f'{self.panels(ident, [p[1] for p in parts])}</section>')

    # ---- the whole page ----------------------------------------------------------------
    def page(self, year, numbers, body, top=()):
        now, data = self.settings.now(), self.stats.lib.dataset.source(self.settings)
        if year is None:
            title, sub, name = "A Life in Film", "all-time stats", f"A Life in Film: {self.name}'s all-time stats"
        else:
            sub = "year to date" if year == self.settings.today().year else "year in film"
            title, name = str(year), f"{year}: {self.name}'s {sub}"
        images = urlsplit(self.settings.tmdb_images)
        policy = (f"default-src 'self'; img-src 'self' data: {images.scheme}://{images.netloc}; style-src 'self' 'unsafe-inline'; "
                  "script-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'")
        address = f"{self.settings.site}/{f'{year}/' if year else ''}"
        about = f"{self.name}'s film stats: " + ", ".join(f"{value} {label.lower()}" for label, value, _ in numbers[:4]) + "."
        cover = next((self.backdrops[f.key] for block in top[:1] for f in block["films"] if f.key in self.backdrops), None)
        shared = f'<meta property="og:image" content="{E(f"{self.settings.site}/{cover}")}">\n<meta name="twitter:card" content="summary_large_image">\n' if cover else ""
        robots = "" if self.settings.raw.get("show_in_search_engines") else '<meta name="robots" content="noindex, nofollow">\n'
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=1200">
<meta http-equiv="Content-Security-Policy" content="{E(policy)}">
<title>{E(name)} · Sherboxd</title>
<meta name="description" content="{E(about)}">
{robots}<meta name="referrer" content="strict-origin-when-cross-origin">
<meta name="theme-color" content="#101417">
<meta property="og:type" content="website">
<meta property="og:title" content="{E(name)}">
<meta property="og:description" content="{E(about)}">
<meta property="og:url" content="{E(address)}">
{shared}<link rel="canonical" href="{E(address)}">
<link rel="icon" href="{self.asset('icon.svg')}" type="image/svg+xml">
<link rel="preload" href="{self.asset('fonts/source-serif-4-latin-wght-normal.woff2')}" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="{self.asset('fonts/inter-latin-wght-normal.woff2')}" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{self.asset('style.css')}">
<script src="{self.asset('app.js')}" defer></script>
</head>
<body>
{SYMBOLS}
<header class="bar"><div class="wrap"><a class="logo" href="{self.base}/" aria-label="Sherboxd, all-time stats"><svg width="27" height="27" viewBox="0 0 24 24" aria-hidden="true">{BARS}</svg>SHERBOXD</a>
<a class="out"{out(self.settings.profile + '/')}>LETTERBOXD{icon('out', 15)}</a></div></header>
<main>
<div class="hero">{self.art}
<div class="wrap"><h1{' class="y"' if year else ''}>{E(title)}<span class="pick"><button type="button" id="pick" aria-label="Choose a year" aria-expanded="false" aria-controls="years"><svg width="21" height="12" aria-hidden="true"><path d="M0 0H21L10.500 12Z" fill="#99aabb"/></svg></button>{self._years(year)}</span></h1>
<p class="who">{self.face()}<span><a{out(self.settings.profile + '/')}>{E(self.name)}</a>’s {sub}</span></p>
<button type="button" class="copy" id="copy" data-link="{E(address)}">{icon('link', 13)}<span>COPY LINK</span></button>
<div class="six">{''.join(self._number(*n) for n in numbers)}</div></div></div>
{body}
{self._ending()}
</main>
<footer class="foot"><div class="wrap"><p><b>Updated {now.day} {now:%B %Y}, {now:%H:%M}</b><br>Not affiliated with Letterboxd.<br>Averages, themes and nanogenres: <a{out('https://huggingface.co/datasets/' + data['repo'])}><u>{E(data['name'])}</u></a> by {E(data['author'])} ({E(data['license'])}).</p>
<p class="by"><a{out('https://www.themoviedb.org/')}><img src="{self.asset('tmdb.svg')}" alt="TMDB" style="height:26px"></a>This product uses the TMDB API but is not endorsed or certified by TMDB.</p></div></footer>
</body>
</html>
"""

    def _years(self, current):
        def item(year, label):
            return f'<li><a href="{self.base}/{f"{year}/" if year else ""}"{" aria-current=page" if year == current else ""}>{label}</a></li>'

        now = self.settings.today().year
        return f'<ul class="years" id="years" hidden>{item(None, "All time")}{"".join(item(y, f"{y}…" if y == now else y) for y in self.years)}</ul>'

    @staticmethod
    def _number(label, value, link):
        inside = f"<b>{E(value)}</b><span>{E(label)}</span>"
        return f'<a class="six-l"{out(link)}>{inside}</a>' if link else f"<div>{inside}</div>"

    def _art(self):
        """The thin lines beside the title, the same on both sides."""
        step, day = 11.5, 9.35
        lines = []
        for i, month in enumerate(self.stats.background()):
            x = 24 * step - 6 - i * step
            pieces = "".join(f'<rect x="{x:g}" y="{(a - 1) * day:.1f}" width="4" height="{(b - a) * day + 4:.1f}" rx="2" fill="{LINE_COLOURS[c]}"/>' for a, b, c in month)
            lines.append(f'<g opacity="{1 - i * 0.033:.2f}">{pieces}</g>')
        art = f'width="{24 * step:g}" height="{30 * day + 4:.0f}" aria-hidden="true">{"".join(lines)}</svg>'
        return f'<div class="art"><div class="grid"></div><svg class="lines l" {art}<svg class="lines r" {art}</div>'

    def _ending(self):
        if not self.settings.github:  # nothing to offer until the code has an address
            return ""
        return (f'<aside class="like"><svg width="46" height="46" viewBox="0 0 24 24" aria-hidden="true">{BARS}</svg><h2>Like what you see?</h2>'
                f'<p>Sherboxd is free and open source. Make a page like this from your own diary.</p><a class="btn"{out(self.settings.github)}>Get the code</a></aside>')

    # ---- lists ----------------------------------------------------------------------------
    def list_block(self, block, heading="h3", first=False):
        films = block["films"] + [None] * (20 - len(block["films"]))
        if len(block["films"]) <= 10:  # short lists get one row
            films = films[:10]
        rank = (lambda i: i + 1) if block["ranked"] else (lambda i: None)
        backdrop = next((self.backdrops[f.key] for f in block["films"] if f.key in self.backdrops), None)
        lazy = "" if first else ' loading="lazy"'
        image = f'<div class="bd"><img src="{self.base}/{E(backdrop)}" alt=""{lazy}></div>' if backdrop else ""
        name = f"<a{out(block['link'])}>{E(block['name'])}</a>" if block["link"] else E(block["name"])
        about = f"<span>{E(block['about'])}</span>" if block["about"] else f"<span>{plural(block['total'], 'film')}</span>"
        row1 = "".join(self.poster(f, "w154", rank(i)) for i, f in enumerate(films[1:10], 1))
        row2 = "".join(self.poster(f, "w154", rank(i)) for i, f in enumerate(films[10:20], 10))
        return (f'<div class="l{"" if backdrop else " nb"}">{image}<div class="in">{self.poster(films[0], "w342", rank(0), " big")}'
                f'<div class="t"><{heading}>{name}</{heading}><p>{self.face()}{about}</p></div><div class="r1">{row1}</div>'
                f'{f"""<div class="r2">{row2}</div>""" if row2 else ""}</div></div>')

    def top_films(self, blocks):
        if not blocks:
            return ""
        shown = 9  # All time and eight more fit on the line, the rest goes behind the arrow
        button = lambda i, b: (f'<button type="button" role="tab" id="top-t{i}" aria-controls="top-{i}" aria-selected="{"true" if i == 0 else "false"}"'
                               f'{"" if i == 0 else " tabindex=-1"}>{E(b["label"] if i else b["label"].upper())}</button>')
        first, rest = blocks[:shown], blocks[shown:]
        tabs = button(0, first[0]) + ('<i class="v"></i>' if len(first) > 1 else "") + "".join(button(i, b) for i, b in enumerate(first[1:], 1))
        if rest:
            items = "".join(f'<li>{button(i, b)}</li>' for i, b in enumerate(rest, shown))
            tabs += (f'<span class="more-tabs"><button type="button" aria-label="More lists" aria-expanded="false" aria-controls="top-more"><svg width="15" height="9" aria-hidden="true"><path d="M0 0H15L7.5 9Z" fill="#99aabb"/></svg></button>'
                     f'<ul id="top-more" hidden>{items}</ul></span>')
        head = self.head("Top Films", f'<div class="tabs k" role="tablist">{tabs}</div>')
        return f'<section class="s" id="top"><div class="wrap">{head}</div>{self.panels("top", [self.list_block(b, first=i == 0) for i, b in enumerate(blocks)])}</section>'

    def featured(self, blocks):
        if not blocks:
            return ""
        return f'<section class="s" id="featured"><div class="wrap">{self.head("Featured Lists")}</div>{"".join(self.list_block(b) for b in blocks)}</section>'

    # ---- charts -----------------------------------------------------------------------------
    @staticmethod
    def bars(rows, css="", top=None, label=str, link=True):
        """rows: (name, value, text, link). Bars run from green to blue."""
        top = top or max((r[1] for r in rows), default=0) or 1
        out_ = []
        for i, (name, value, text, address) in enumerate(rows):
            style = f"height:{max(value / top * 100, 1.2):.1f}%;background:{colour(i / max(len(rows) - 1, 1))}" if value else "background:#3a4652"
            tag = "a" if address and value else "span"
            out_.append(f'<{tag}{out(address) if tag == "a" else ""} style="{style}"{tip(text, label(name))}></{tag}>')
        return f'<div class="chart{css}">{"".join(out_)}</div>'

    def by_year(self, data):
        if not data:
            return ""
        ends = lambda rows: f'<div class="ends"><span>{rows[0][0]}</span><span>{rows[-1][0]}</span></div>'
        year = lambda name: f"Released in {name}"
        films, ratings, diary = data["films"], data["ratings"], data["diary"]
        many = " thin" if len(films) > 60 else ""
        diary_bars = self.bars(diary, " wide", label=lambda name: f"Watched in {name}")
        names = "".join(f'<span style="flex:0 1 46px;margin:0 3px;text-align:center">{r[0]}</span>' for r in diary)
        return self.section("by-year", "By Year", [
            ("Films", self.bars(films, many, label=year) + ends(films)),
            ("Ratings", self.bars(ratings, many, top=5, label=year) + ends(ratings)),
            ("Diary", diary_bars + f'<div class="ends" style="justify-content:center">{names}</div>'),
        ])

    def decades(self, rows):
        if not rows:
            return ""
        body = "".join(
            f'<div class="dec"><div><h3><a{out(r["link"])}>{r["decade"]}s</a></h3><p>{icon("star")}Average {r["average"]:.2f}</p></div>'
            f'<div class="ps">{"".join(self.poster(f, "w154") for f in r["films"])}</div></div>' for r in rows)
        return self.section("decades", "Highest Rated Decades", [("", body)])

    def tables(self, data):
        shades = {"genre": "#00d95a", "country": "#40bcf4", "language": "#ff8000"}

        def panel(which):
            columns = []
            for kind, shade in shades.items():
                rows = data[kind][which]
                if which == "most":
                    top = rows[0]["count"] if rows else 1
                    part = lambda r: r["count"] / top
                    text = lambda r: (plural(r["count"], "film"), f"{r['average']:.2f} average" if r["average"] else "")
                else:
                    top = rows[0]["average"] if rows else 1
                    part = lambda r: r["average"] / top
                    text = lambda r: (f"{r['average']:.2f} average", plural(r["count"], "film"))
                lines = "".join(f'<li><a{out(r["link"])}{tip(*text(r))}><span>{E(r["name"])}</span><i style="width:{max(part(r) * 100, .8):.1f}%;background:{shade};opacity:{1 - i * .035:.3g}"></i></a></li>'
                                for i, r in enumerate(rows))
                columns.append(f'<ul>{lines or "<li class=none>Not enough films yet</li>"}</ul>')
            return f'<div class="three">{"".join(columns)}</div>'

        if not data["genre"]["most"]:
            return ""
        return self.section("genres", "Genres, Countries & Languages", [("Most watched", panel("most")), ("Highest rated", panel("best") if data["genre"]["best"] else "")])

    def themes(self, data):
        def panel(which):
            columns = []
            for title, key in (("Themes", "themes"), ("Nanogenres", "nanos")):
                rows = data[key][which]
                value = (lambda r: r["count"]) if which == "most" else (lambda r: r["average"])
                text = (lambda r: plural(r["count"], "film")) if which == "most" else (lambda r: f"★ {r['average']:.2f}")
                hint = (lambda r: f"{r['average']:.2f} average" if r["average"] else "") if which == "most" else (lambda r: plural(r["count"], "film"))
                top = value(rows[0]) if rows else 1
                lines = "".join(f'<li><a{out(r["link"])}{tip(hint(r))}><i style="width:{value(r) / top * 100:.1f}%"></i><span>{E(r["name"])}</span><b>{text(r)}</b></a></li>' for r in rows)
                columns.append(f'<div><h3>{title}</h3><ul>{lines or "<li class=none>Not enough films yet</li>"}</ul></div>')
            return f'<div class="two">{"".join(columns)}</div>'

        if not data["themes"]["most"]:
            return ""
        return self.section("themes", "Themes & Nanogenres", [("Most watched", panel("most")), ("Highest rated", panel("best") if data["themes"]["best"] else "")])

    # ---- rings and collections --------------------------------------------------------------------
    @staticmethod
    def ring(r, css=""):
        size, radius = 204, 97.5
        length = 2 * 3.14159265 * radius
        done = r["seen"] >= r["total"]
        part = r["seen"] / r["total"]
        circle = f'<circle cx="{size / 2:g}" cy="{size / 2:g}" r="{radius}"'
        name = E(r["first"]) + (f"<br>{E(r['second'])}" if r["second"] else "")
        arc = f'{circle} stroke-dasharray="{length * part:.1f} {length:.1f}"/>' if r["seen"] else ""
        text = "Complete!" if done else f"{r['seen']:,} of {r['total']:,}"
        return (f'<a class="ring{css}{" done" if done else ""}"{out(r["link"])}><svg viewBox="0 0 {size} {size}" aria-hidden="true">{circle}/>{arc}</svg>'
                f'<strong>{name}</strong><b>{r["percent"]}%</b><small>{text}</small></a>')

    def rings(self, featured, nominated):
        grid = lambda rows, css="": f'<div class="rings">{"".join(self.ring(r, css) for r in rows)}</div>' if rows else ""
        return self.section("progress", "List Progress", [("Featured", grid(featured)), ("Nominated", grid(nominated, " nom"))])

    def collections(self, data):
        def grid(rows, almost=False):
            cells = []
            for c in rows:
                images = "".join(f'<img src="{E(self.picture(p, "w154"))}" alt="" loading="lazy">' if p else "<i></i>" for p, _ in c["posters"])
                text = f"{c['seen']} of {c['total']} watched" if almost else f"{c['seen']} watched"
                cells.append(f'<a class="col"{out(c["link"])}><div class="tri">{images}</div><p>{E(c["name"])} <small>{text}</small></p></a>')
            return f'<div class="cols">{"".join(cells)}</div>' if cells else ""

        return self.section("collections", "Collections", [
            ("Most popular", grid(data["popular"])),
            (f"Complete ({len(data['complete'])})", grid(data["complete"])),
            (f"Almost complete ({len(data['almost'])})", grid(data["almost"], True)),
        ])

    # ---- films -----------------------------------------------------------------------------------------
    def most_watched(self, rows):
        if not rows:
            return ""
        cells = "".join(f'<div>{self.poster(f)}<p class="cap">{E(text)}</p></div>' for f, text in rows)
        button = f'<p class="mid"><a class="btn"{out(self.settings.profile + "/films/diary/by/diary-count/")}>Show in diary</a></p>'
        return self.section("most-watched", "Most Watched", [("", f'<div class="g6">{cells}</div>{button}')])

    def versus(self, ident, title, films):
        if not films:
            return ""
        cells = "".join(f'<div>{self.poster(f)}<p class="cap">{stars(f.rating)} vs {f.avg:.2f}</p></div>' for f in films)
        return self.section(ident, title, [("", f'<div class="g6">{cells}</div>')])

    # ---- people ----------------------------------------------------------------------------------------------
    def person(self, r, best, extra):
        photo = f'<img src="{E(self.picture(r["photo"], "w185"))}" alt="" loading="lazy">' if r["photo"] else icon("user", 62)
        text = f"★ {r['average']:.2f}" if best else plural(r["count"], "film")
        hint = plural(r["count"], "film") if best else (f"{r['average']:.2f} average" if r["average"] else "")
        return f'<a class="person{" x" if extra else ""}"{out(r["link"])}{tip(hint)}><span class="ph">{photo}</span><strong>{E(r["name"])}</strong><small>{text}</small></a>'

    def people(self, ident, title, data):
        def panel(rows, best=False):
            if not rows:
                return ""
            more = '<p class="mid"><button type="button" class="btn" data-open>Show more</button></p>' if len(rows) > 10 else ""
            return f'<div class="fold"><div class="people">{"".join(self.person(r, best, i >= 10) for i, r in enumerate(rows))}</div>{more}</div>'

        return self.section(ident, title, [("Most watched", panel(data["most"])), ("Highest rated", panel(data["best"], True) if data["most"] else "")])

    def crew(self, groups):
        def panel(which):
            cells, long = [], False
            for title, data in groups:
                rows = data[which]
                if not rows:
                    continue
                long = long or len(rows) > 5
                value = (lambda r: f"{r['count']}") if which == "most" else (lambda r: f"{r['average']:.2f}")
                hint = (lambda r: f"{r['average']:.2f} average" if r["average"] else "") if which == "most" else (lambda r: plural(r["count"], "film"))
                names = "".join(f'<li{" class=x" if i >= 5 else ""}><a{out(r["link"])}{tip(hint(r))}>{E(r["name"])}</a> <small>{value(r)}</small></li>' for i, r in enumerate(rows))
                cells.append(f"<div><h3>{title}</h3><ul>{names}</ul></div>")
            more = '<p class="mid"><button type="button" class="btn" data-open>Show more</button></p>' if long else ""
            return f'<div class="fold"><div class="crew">{"".join(cells)}</div>{more}</div>' if cells else ""

        return self.section("crew", "Crew & Studios", [("Most watched", panel("most")), ("Highest rated", panel("best"))])

    def completeness(self, data):
        def panel(rows):
            cells = []
            for r in rows:
                photo = f'<img src="{E(self.picture(r["photo"], "w185"))}" alt="" loading="lazy">' if r["photo"] else icon("user", 28)
                percent = r["seen"] * 100 // r["total"]
                if r["left"]:
                    films = ", ".join(f'<a{out(f"https://letterboxd.com/film/{slug}/")}>{E(title)}</a>' for title, _, slug in r["left"][:4])
                    left = f"{len(r['left'])} left: {films}"
                else:
                    left = "Complete!"
                cells.append(f'<li{"" if r["left"] else " class=full"}><span class="ph">{photo}</span><div><p class="hd"><a{out(r["link"])}>{E(r["name"])}</a><small>{r["seen"]} of {r["total"]} · {percent}%</small></p>'
                             f'<div class="mt"><i style="width:{r["seen"] / r["total"] * 100:.1f}%"></i></div><p class="lf">{left}</p></div></li>')
            return f'<ul class="near">{"".join(cells)}</ul>' if cells else ""

        return self.section("completeness", "Director Completeness", [("Most complete", panel(data["near"])), ("Most watched", panel(data["most"]))])

    def world(self, data):
        if not data:
            return ""
        shown = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        return (f'<section class="s wrap" id="map"><div class="map" data-land="{self.asset("world.json")}"><h2>World Map</h2><div class="box"></div>'
                f'<div class="zoom"><button type="button" data-zoom="1" aria-label="Zoom in">+</button><button type="button" data-zoom="-1" aria-label="Zoom out">−</button></div>'
                f'<span class="src">Map: Natural Earth</span><script type="application/json">{shown}</script></div></section>')

    # ---- only on year pages ---------------------------------------------------------------------------------------
    def highest(self, year, data):
        row = lambda rows: (f'<div class="g8">{"".join(f"<div>{self.poster(f)}<p class=cap>{stars(r)}</p></div>" for f, r in rows)}'
                            f'{"".join("<div>" + self.poster(None) + "</div>" for _ in range(8 - len(rows)))}</div>') if rows else ""
        return self.section("highest", "Highest Rated Films", [(str(year), row(data["new"])), ("Older", row(data["old"]))])

    def weeks(self, data):
        ends = '<div class="ends"><span>Jan</span><span>Dec</span></div>'
        same = lambda name: name
        most = max(data["days"]) or 1
        names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        days = "".join(f'<li style="height:{n / most * 100:.0f}%"{tip(plural(n, "film"), name)}>{name[0]}</li>' for name, n in zip(names, data["days"]))
        arrow = f"<i>{icon('arrow')}</i>".replace("<svg", '<svg width="30" height="20"')
        pace = (f'<div class="pace"><dl><div><dd>{data["logged"]:,}</dd><dt>Films logged</dt></div>{arrow}<div><dd>{data["per_month"]:.1f}</dd><dt>Average per month</dt></div>'
                f'{arrow}<div><dd>{data["per_week"]:.1f}</dd><dt>Average per week</dt></div></dl><ol>{days}</ol></div>')
        parts = [("Films", self.bars(data["films"], label=same) + ends)]
        if data["lists_made"]:
            parts.append(("Lists", self.bars(data["lists"], label=same) + ends))
        body = self.section("weeks", "By Week", parts)
        return body.replace("</section>", pace + "</section>")

    def heatmap(self, data):
        level = lambda n: f' class="c{min(n, 4)}"' if n else ""
        first = data["days"][0][0].weekday()
        cells = "".join(
            f'<i{level(n)}{f" style=grid-row-start:{first + 1}" if i == 0 else ""}{tip(plural(n, "film") if n else "No films", f"{d:%A}, {d:%B} {d.day}")}></i>' for i, (d, n) in enumerate(data["days"]))
        column = lambda d: 1 if d.month == 1 else -(-(d.timetuple().tm_yday - 1 + first) // 7) + 1  # the first full week of the month
        months = "".join(f'<span style="grid-column-start:{column(d)}">{d:%b}</span>' for d, _ in data["days"] if d.day == 1)
        columns = (len(data["days"]) + first + 6) // 7
        busy = dt.date.fromisoformat(data["busiest"])
        key = f'<div class="key"><p>Films on {plural(data["active"], "day")}. Busiest day: {busy:%B} {busy.day} with {plural(data["most"], "film")}.</p><span>Less <i></i><i class="c1"></i><i class="c2"></i><i class="c3"></i><i class="c4"></i> More</span></div>'
        body = (f'<div class="heat"><div class="mo" style="grid-template-columns:repeat({columns},1fr)">{months}</div>'
                f'<div class="wd" aria-hidden="true"><span>Mon</span><span></span><span>Wed</span><span></span><span>Fri</span><span></span><span></span></div>'
                f'<div class="dy">{cells}</div></div>{key}')
        return self.section("heatmap", "Viewing Heatmap", [("", body)])

    def milestones(self, data, watched):
        day = lambda e: f"{(d := dt.date.fromisoformat(e.day)):%b} {d.day}"
        one = lambda title, e: f'<div class="one"><h3>{title}</h3>{self.poster(e.film)}<p class="cap">{day(e)}</p></div>'
        steps = data["steps"]
        columns = (len(steps) + 1) // 2 if len(steps) > 5 else len(steps)
        middle = ""
        if steps:
            cells = "".join(f'<div>{self.poster(e.film)}<p class="cap"><b>{ordinal(n).upper()}</b>{day(e)}</p></div>' for n, e in steps)
            middle = f'<div><h3>Diary Milestones</h3><div class="steps" style="grid-template-columns:repeat({columns},110px)">{cells}</div></div>'
        body = f'<div class="miles">{one("First Film", data["first"])}{middle}{one("Last Film", data["last"])}</div>'
        if watched:
            cells = "".join(f'<div>{self.poster(f)}<p class="cap">{E(text)}</p></div>' for f, text in watched) + "".join(f"<div>{self.poster(None)}</div>" for _ in range(8 - len(watched)))
            body += f'<h3 class="sub">Most Watched</h3><div class="g8">{cells}</div>'
        return self.section("milestones", "Milestones", [("", body)])

    def breakdown(self, year, data):
        total = data["total"]

        def pie(first, second, part):
            share = part / total * 100
            text = tip(f"{first}: {part:,}", f"{second}: {total - part:,}")
            return f'<div class="pie"><p><span>{E(first)}</span><span>{E(second)}</span></p><i style="background:conic-gradient(var(--green) {share:.2f}%,#445566 0)"{text}></i></div>'

        most = max((n for _, n in data["ratings"]), default=0) or 1
        columns = "".join(f'<li style="height:{n / most * 100:.1f}%"{tip(plural(n, "film"), f"{r:g} stars" if r != 1 else "1 star")}></li>' for r, n in data["ratings"])
        spread = f'<figure><div class="spread">{stars(1)}<ol>{columns}</ol>{stars(5)}</div><figcaption>{year} Ratings</figcaption></figure>' if any(n for _, n in data["ratings"]) else ""
        box = ""
        if data["watchlist"]:
            watched, added = data["watchlist"]
            box = f'<figure><div class="seen"><b>{icon("eye", 26)}{watched:,}</b><small>Added {added:,}</small></div><figcaption>Watchlist</figcaption></figure>'
        body = (f'<div class="pies">{pie(f"{year} Premieres", "Older", data["new"])}{pie("Watches", "Re-watches", total - data["again"])}{pie("Reviewed", "Not Reviewed", data["reviewed"])}</div>'
                f'<div class="lower">{spread}{box}</div>')
        return self.section("breakdown", "Breakdown", [("", body)])

    def highs(self, rows):
        if not rows:
            return ""
        cells = "".join(f'<div><h3>{title}</h3>{self.poster(film)}<p{" class=big" if kind else ""}>{icon("star") if kind else ""}{E(text)}</p></div>' for title, film, kind, text in rows)
        return self.section("highs", "Highs and Lows", [("", f'<div class="high">{cells}</div>')])

    def all_films(self, year, films):
        cells = "".join(self.poster(f, "w154", css=" x" if i >= 120 else "") for i, f in enumerate(films))
        more = f'<p class="mid"><button type="button" class="btn" data-open>See all {len(films):,}</button></p>' if len(films) > 120 else ""
        return self.section("films", f"Films {self.name} watched in {year}", [("", f'<div class="fold"><div class="g12">{cells}</div>{more}</div>')])

    def yet_to_see(self, films):
        if not films:
            return ""
        return self.section("yet-to-see", f"Highly rated films {self.name} is yet to see", [("", f'<div class="g8">{"".join(self.poster(f) for f in films)}</div>')])

    # ---- putting it together ------------------------------------------------------------------------------------------------
    def main(self, d):
        return self.page(None, d["numbers"], "\n".join(filter(None, [
            self.top_films(d["top"]), self.by_year(d["by_year"]), self.decades(d["decades"]), self.featured(d["featured"]), self.tables(d["tables"]),
            self.themes(d["themes"]), self.rings(d["rings"], d["nominated"]), self.collections(d["collections"]), self.most_watched(d["most_watched"]),
            self.versus("higher", "Rated Higher than Average", d["higher"]), self.versus("lower", "Rated Lower than Average", d["lower"]),
            self.people("cast", "Cast", d["cast"]), self.people("directors", "Directors", d["directors"]), self.crew(d["crew"]), self.world(d["map"]),
            self.completeness(d["completeness"]),
        ])), d["top"])

    def year(self, d):
        year = d["year"]
        top = f'<section class="s" id="top"><h2 class="off">Top Films</h2>{self.list_block(d["top"][0], first=True)}</section>' if d["top"] else ""
        return self.page(year, d["numbers"], "\n".join(filter(None, [
            top, self.highest(year, d["highest"]), self.weeks(d["weeks"]), self.heatmap(d["heatmap"]),
            self.milestones(d["milestones"], d["most_watched"]), self.featured(d["featured"]), self.tables(d["tables"]), self.themes(d["themes"]),
            self.breakdown(year, d["breakdown"]), self.people("cast", "Cast", d["cast"]), self.people("directors", "Directors", d["directors"]), self.crew(d["crew"]),
            self.highs(d["highs"]), self.versus("higher", "Rated Higher than Average", d["higher"]), self.versus("lower", "Rated Lower than Average", d["lower"]),
            self.all_films(year, d["watched"]), self.world(d["map"]), self.yet_to_see(d["yet_to_see"]),
        ])), d["top"] or d["featured"])


CREW_TITLES = [c[0] for c in CREW]
