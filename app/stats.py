"""Works out every number on the pages. No HTML here."""

import calendar
import datetime as dt
from collections import Counter, defaultdict

from .lists import watchlist_year
from .names import COUNTRIES, CREW, LANGUAGE_LINKS, LANGUAGES, ON_MAP
from .text import plural, slugify, sort_title

NOT_FEATURES = {"Documentary", "Music", "TV Movie"}
LANGUAGE_CODES = {name: code for code, name in reversed(LANGUAGES.items())}


def average(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def best_first(film):
    """His rating, then films he liked, then Letterboxd's average, then how known a film is."""
    return (-(film.rating or 0), not film.liked, -film.score, -film.votes, film.name)


class Stats:
    def __init__(self, library, settings):
        self.lib = library
        self.settings = settings
        self.limits = settings.limits
        self.today = settings.today()
        self.profile = settings.profile
        self.films = [f for f in library.films.values() if f.seen]
        self.entries = library.entries
        self.by_year = defaultdict(list)
        for entry in self.entries:
            self.by_year[int(entry.day[:4])].append(entry)

    def years(self):
        """The years that get a page of their own, newest first."""
        needed = self.limits["year_page_needs_entries"]
        return sorted((y for y, e in self.by_year.items() if len(e) >= needed), reverse=True)

    # ---- links to Letterboxd ----------------------------------------------------
    def _films_link(self, year, path, rated=False):
        base = f"{self.profile}/films/" + (f"diary/for/{year}/" if year else "")
        return base + ("rated/.5-5/" if rated else "") + path

    def _person_link(self, year, role, name):
        return self._films_link(year, f"with/{role}/{self.lib.people.get(name) or slugify(name)}/")

    # ---- the whole pages ----------------------------------------------------------
    def main(self):
        films = self.films
        rated = [f for f in films if f.rating]
        return {
            "year": None,
            "numbers": self.main_numbers(),
            "top": self.top_tabs(),
            "by_year": self.release_years(),
            "decades": self.decades(rated),
            "featured": self.featured("allstats", self.limits["featured_lists_main"]),
            "tables": self.tables(films, None, {"genre": 10, "country": 5, "language": 5}),
            "themes": self.themes(films, None, 10, 5),
            "rings": self.rings(),
            "nominated": self.nominated(),
            "collections": self.collections(),
            "most_watched": self.most_watched(self.entries, 36, count_marked=True),
            "higher": self.against_average(films, 12, True),
            "lower": self.against_average(films, 12, False),
            "cast": self.people(films, None, "actor", lambda f: f.cast, 5, 20),
            "directors": self.people(films, None, "director", lambda f: f.directors, 3, 20),
            "crew": self.crew(films, None, 5),
            "map": self.world(films, None),
            "completeness": self.completeness(),
        }

    def year(self, year):
        entries = self.by_year[year]
        films = list(dict.fromkeys(e.film for e in entries))
        return {
            "year": year,
            "current": year == self.today.year,
            "numbers": self.year_numbers(year, entries, films),
            "top": self.featured(f"top{year}", 1),
            "highest": self.highest_rated(year, entries),
            "weeks": self.weeks(year, entries),
            "heatmap": self.heatmap(year, entries),
            "milestones": self.milestones(entries),
            "most_watched": self.most_watched(entries, 8),
            "featured": self.featured(f"yir{year}", self.limits["featured_lists_year"]),
            "tables": self.tables(films, year, {"genre": 3, "country": 3, "language": 3}),
            "themes": self.themes(films, year, 5, 3),
            "breakdown": self.breakdown(year, entries),
            "cast": self.people(films, year, "actor", lambda f: f.cast, 3, 20),
            "directors": self.people(films, year, "director", lambda f: f.directors, 2, 20),
            "crew": self.crew(films, year, 3),
            "highs": self.highs_and_lows(films),
            "higher": self.against_average(films, 6, True),
            "lower": self.against_average(films, 6, False),
            "watched": [e.film for e in reversed(entries)],
            "map": self.world(films, year),
            "yet_to_see": self.yet_to_see(year),
        }

    def background(self):
        """The lines beside the title: one per month for the latest 24 months with films, newest first.

        A line runs from day 1 to day 31. Days in a row with a film make one piece. The first ten
        days of a month are orange, the next ten green, the rest blue. Short pieces keep one colour.
        """
        months = defaultdict(set)
        for e in self.entries:
            months[e.day[:7]].add(int(e.day[8:]))
        out = []
        for month in sorted(months, reverse=True)[:24]:
            runs = []
            for day in sorted(months[month]):
                if runs and day == runs[-1][1] + 1:
                    runs[-1][1] = day
                else:
                    runs.append([day, day])
            pieces = []
            for start, end in runs:
                if end - start >= 8:
                    for edge in (10, 20):
                        if start <= edge < end:
                            pieces.append((start, edge))
                            start = edge + 1
                pieces.append((start, end))
            out.append([(a, b, 0 if a + b <= 21 else 1 if a + b <= 41 else 2) for a, b in pieces])
        return out

    # ---- the numbers at the top ------------------------------------------------------
    def main_numbers(self):
        per_day = Counter(e.day for e in self.entries)
        return [
            ("Films", f"{len(self.films):,}", f"{self.profile}/films/"),
            ("Hours", f"{round(sum(f.minutes for f in self.films) / 60):,}", ""),
            ("Directors", f"{len({d[0] for f in self.films for d in f.directors}):,}", ""),
            ("Countries", f"{len({c for f in self.films for c in f.countries}):,}", ""),
            ("Longest streak", f"{self.longest_streak()}w", ""),
            ("2+ film days", f"{sum(1 for n in per_day.values() if n > 1):,}", ""),
        ]

    def longest_streak(self):
        """The most weeks in a row (Monday to Sunday) with at least one film."""
        weeks = sorted({(d := dt.date.fromisoformat(e.day)).toordinal() - d.weekday() for e in self.entries})
        best = run = 1 if weeks else 0
        for before, after in zip(weeks, weeks[1:]):
            run = run + 1 if after - before == 7 else 1
            best = max(best, run)
        return best

    def year_numbers(self, year, entries, films):
        lists = [one for one in self.lib.lists.mine.values() if one.created[:4] == str(year)]
        return [
            ("Diary entries", f"{len(entries):,}", f"{self.profile}/films/diary/for/{year}/"),
            ("Reviews", f"{sum(e.review for e in entries):,}", f"{self.profile}/films/reviews/for/{year}/"),
            ("Lists", f"{len(lists):,}", f"{self.profile}/lists/"),
            ("Directors", f"{len({d[0] for f in films for d in f.directors}):,}", ""),
            ("Countries", f"{len({c for f in films for c in f.countries}):,}", ""),
            ("Hours", f"{sum(e.film.minutes for e in entries) / 60:,.1f}", ""),
        ]

    # ---- lists ---------------------------------------------------------------------------
    def _block(self, one, label=""):
        items = one.items[:20]
        return {
            "label": label, "name": one.name, "link": one.link, "about": one.about, "ranked": one.ranked, "total": len(one.items),
            "films": [self.lib.from_item(i) for i in items],
        }

    def featured(self, tag, limit):
        return [self._block(one) for one in self.lib.lists.tagged(tag)[:limit]]

    def top_tabs(self):
        """All time, then the decades, then the years. Only lists that exist get a tab."""
        tags = [("topstats", "All time")]
        decades = range(self.today.year // 10 * 10, 1869, -10)
        tags += [(f"top{d}s", f"{d}s") for d in decades]
        tags += [(f"top{y}", str(y)) for y in range(self.today.year, 1999, -1)]
        out = []
        for tag, label in tags:
            found = self.lib.lists.tagged(tag)
            if found:
                out.append(self._block(found[0], label))
        return out

    # ---- by year and decades ------------------------------------------------------------------
    def release_years(self):
        count, ratings = Counter(), defaultdict(list)
        for f in self.films:
            if f.year:
                count[f.year] += 1
                if f.rating:
                    ratings[f.year].append(f.rating)
        if not count:
            return None
        span = range(min(count), max(count) + 1)
        films = [(y, count[y], plural(count[y], "film"), f"{self.profile}/films/year/{y}/") for y in span]
        rated = [(y, average(ratings[y]) or 0, f"{average(ratings[y]):.2f} average" if ratings[y] else "No ratings", f"{self.profile}/films/year/{y}/by/entry-rating/") for y in span]
        diary = [(y, len(self.by_year[y]) if y in self.by_year else 0, plural(len(self.by_year.get(y, ())), "diary entry", "diary entries"), f"{self.profile}/films/diary/for/{y}/")
                 for y in range(min(self.by_year), max(self.by_year) + 1)]
        return {"films": films, "ratings": rated, "diary": diary}

    def decades(self, rated):
        groups = defaultdict(list)
        for f in rated:
            if f.year:
                groups[f.year // 10 * 10].append(f)
        ranked = sorted(((average([f.rating for f in films]), d, films) for d, films in groups.items() if len(films) >= self.limits["decade_needs_films"]), reverse=True)
        return [{"decade": d, "average": avg, "films": sorted(films, key=best_first)[:20],
                 "link": self._films_link(None, f"decade/{d}s/by/entry-rating/", True)} for avg, d, films in ranked[:3]]

    # ---- counting things in films ---------------------------------------------------------------
    def _count(self, films, values):
        """id -> [label, photo, films]"""
        found = {}
        for film in films:
            for one in values(film):
                key, label, photo = one if isinstance(one, tuple) else (one, one, None)
                row = found.setdefault(key, [label, None, []])
                row[1] = row[1] or photo
                row[2].append(film)
        return found

    def _both(self, films, values, minimum, size, link, least=1):
        """The most watched and the highest rated of anything."""
        found = self._count(films, values)
        rows = [{"name": label, "photo": photo, "count": len(those), "average": average([f.rating for f in those]),
                 "rated": sum(1 for f in those if f.rating), "id": key} for key, (label, photo, those) in found.items()]
        most = sorted((r for r in rows if r["count"] >= least), key=lambda r: (-r["count"], -(r["average"] or 0), r["name"]))[:size]
        best = sorted((r for r in rows if r["rated"] >= minimum), key=lambda r: (-round(r["average"], 4), -r["count"], r["name"]))[:size]
        for rows_, rated in ((most, False), (best, True)):
            for i, r in enumerate(rows_):
                rows_[i] = {**r, "link": link(r["name"], rated)}
        return {"most": most, "best": best}

    def tables(self, films, year, minimum):
        def link(kind, special=None):
            return lambda name, rated: self._films_link(year, f"{kind}/{(special or slugify)(name)}/", rated)

        language = lambda name: LANGUAGE_LINKS.get(LANGUAGE_CODES.get(name), slugify(name))
        genre = lambda name: "science-fiction" if name == "Sci Fi" else slugify(name)
        return {
            "genre": self._both(films, lambda f: f.genres, minimum["genre"], 10, link("genre", genre)),
            "country": self._both(films, lambda f: [(c, COUNTRIES[c], None) for c in f.countries], minimum["country"], 10, link("country")),
            "language": self._both(films, lambda f: [f.language] if f.language else [], minimum["language"], 10, link("language", language)),
        }

    def themes(self, films, year, theme_minimum, nano_minimum):
        return {
            "themes": self._both(films, lambda f: f.themes, theme_minimum, 10, lambda n, r: self._films_link(year, f"theme/{slugify(n)}/", r), least=2),
            "nanos": self._both(films, lambda f: f.nanos, nano_minimum, 10, lambda n, r: self._films_link(year, f"nanogenre/{slugify(n)}/", r), least=2),
        }

    def people(self, films, year, role, values, minimum, size):
        return self._both(films, values, minimum, size, lambda n, r: self._person_link(year, role, n), least=2)

    def crew(self, films, year, minimum):
        out = []
        for title, role, _ in CREW:
            both = self._both(films, lambda f, t=title: f.crew.get(t, ()), minimum, 20, lambda n, r, role=role: self._person_link(year, role, n), least=2)
            out.append((title, both))
        out.append(("Studios", self._both(films, lambda f: [(s[0], s[1], None) for s in f.studios], minimum, 20,
                                          lambda n, r: f"https://letterboxd.com/studio/{slugify(n)}/", least=2)))
        return out

    def world(self, films, year):
        count = Counter(c for f in films for c in f.countries)
        on_map = Counter()
        for code, number in count.items():
            for shown in ON_MAP.get(code, [code]):
                on_map[shown] += number
        return {code: (COUNTRIES.get(code, code), number, self._films_link(year, f"country/{slugify(COUNTRIES.get(code, code))}/")) for code, number in on_map.items()}

    # ---- list progress and collections ----------------------------------------------------------------
    def _ring(self, first, second, one):
        seen, total = sum(self.lib.is_seen(i) for i in one.items), len(one.items)
        return {"first": first, "second": second, "seen": seen, "total": total, "percent": seen * 100 // total, "link": one.link}

    def rings(self):
        return [self._ring(first, second, self.lib.lists.rings[file]) for file, first, second in self.settings.rings if file in self.lib.lists.rings]

    def nominated(self):
        return [self._ring(one.name, "", one) for one in self.lib.lists.tagged("liststats")]

    def collections(self):
        today = self.today.isoformat()
        wanted = {f.collection[0]: f.collection[1] for f in self.films if f.collection}
        done, almost = [], []
        for number, name in wanted.items():
            found = self.lib.tmdb.collection(number)
            if not found:
                continue
            parts = sorted((p for p in found["parts"] if p["date"] and p["date"] <= today), key=lambda p: p["date"])
            if len(parts) < 3:
                continue
            films = [self.lib.find(kind="movie", tmdb=p["id"]) for p in parts]
            seen = sum(1 for f in films if f)
            votes = []
            for part, film in zip(parts, films):
                row = None if film else self.lib.dataset.by_tmdb(part["id"])
                votes.append(film.votes if film else (row["votes"] or 0) if row else part["votes"] * 60)
            one = {"name": found["name"] or name, "seen": seen, "total": len(parts), "popular": sum(votes) / len(votes),
                   "posters": [(p["poster"], p["title"]) for p in parts[:3]],
                   "link": f"https://letterboxd.com/films/in/{slugify(found['name'] or name)}/by/release-earliest/size/large/"}
            if seen == len(parts):
                done.append(one)
            elif seen * 3 >= len(parts) * 2:
                almost.append(one)
        by_name = lambda c: sort_title(c["name"])
        return {"popular": sorted(done, key=lambda c: -c["popular"])[:12], "complete": sorted(done, key=by_name), "almost": sorted(almost, key=by_name)}

    # ---- films -------------------------------------------------------------------------------------------
    def most_watched(self, entries, limit, count_marked=False):
        """Films logged more than once. With count_marked, a first entry marked as a rewatch counts as twice."""
        count, first, last = Counter(), {}, {}
        for e in entries:
            count[e.film] += 1
            first.setdefault(e.film, e)
            last[e.film] = e.day
        if count_marked:
            for film, e in first.items():
                if e.rewatch:
                    count[film] += 1
        found = sorted(((n, last[f], f) for f, n in count.items() if n > 1), key=lambda x: (-x[0], best_first(x[2])))
        return [(film, "Twice" if n == 2 else f"{n} times") for n, _, film in found[:limit]]

    def against_average(self, films, size, higher):
        found = [(f.rating - f.avg, f) for f in films if f.rating and f.avg]
        found = [(d, f) for d, f in found if (d > 0) == higher and abs(d) >= 0.05]
        found.sort(key=lambda x: (-abs(x[0]), -x[1].votes))
        return [f for _, f in found[:size]]

    def highest_rated(self, year, entries):
        best = {}
        for e in entries:
            if e.rating:
                best[e.film] = max(e.rating, best.get(e.film, 0))
        order = lambda f: (-best[f], not f.liked, -f.score, -f.votes, f.name)
        new = sorted((f for f in best if f.year and f.year >= year), key=order)[:8]
        old = sorted((f for f in best if not f.year or f.year < year), key=order)[:8]
        return {"new": [(f, best[f]) for f in new], "old": [(f, best[f]) for f in old]}

    def yet_to_see(self, year):
        """Well known films from that year with the best averages that are not in his list of seen films."""
        out = []
        for votes in (self.limits["yet_to_see_votes"], 10000, 2000):
            out = []
            for row in self.lib.dataset.of_year(year, votes):
                genres = row["genres"] or ""
                if (row["minutes"] or 0) < 40 or any(f'"{g}"' in genres for g in NOT_FEATURES):
                    continue
                if (row["released"] or "9") > self.today.isoformat() or self.lib.find(row["slug"], "movie", row["tmdb"]):
                    continue
                out.append(self.lib.other(row["title"], row["year"], row["slug"], "movie", row["tmdb"]))
                if len(out) == 8:
                    return out
        return out

    def completeness(self):
        """How much of a director's work he has seen. Counts released films of 40 minutes or more."""
        today, rows = self.today.isoformat(), []
        for _, (name, photo, films) in self._count(self.films, lambda f: f.directors).items():
            if len(films) < 5:
                continue
            seen, left = 0, []
            for row in self.lib.dataset.of_director(name):
                if (row["minutes"] or 0) < 40 or not row["year"] or (row["released"] or f"{row['year']}-12-31") > today:
                    continue
                if self.lib.find(row["slug"], "movie", row["tmdb"]):
                    seen += 1
                else:
                    left.append((-(row["votes"] or 0), row["title"], row["year"], row["slug"]))
            if seen >= 5:
                rows.append({"name": name, "photo": photo, "seen": seen, "total": seen + len(left), "left": [x[1:] for x in sorted(left)],
                             "link": f"https://letterboxd.com/director/{self.lib.people.get(name) or slugify(name)}/"})
        near = sorted(rows, key=lambda r: (-r["seen"] / r["total"], -r["seen"], r["name"]))[:12]
        most = sorted(rows, key=lambda r: (-r["seen"], -r["seen"] / r["total"], r["name"]))[:12]
        return {"near": near, "most": most}

    # ---- one year ------------------------------------------------------------------------------------------
    def weeks(self, year, entries):
        films, lists, days = [0] * 53, [0] * 53, [0] * 7
        place = lambda day: (dt.date.fromisoformat(day) - dt.date(year, 1, 1)).days // 7
        for e in entries:
            films[place(e.day)] += 1
            days[dt.date.fromisoformat(e.day).weekday()] += 1
        made = 0
        for one in self.lib.lists.mine.values():
            if one.created[:4] == str(year):
                lists[place(one.created)] += 1
                made += 1

        def bars(counts, word):
            out = []
            for i, n in enumerate(counts):
                start = dt.date(year, 1, 1) + dt.timedelta(days=7 * i)
                end = min(start + dt.timedelta(days=6), dt.date(year, 12, 31))
                out.append((f"{start:%b} {start.day} to {end:%b} {end.day}" if start != end else f"{start:%b} {start.day}", n, plural(n, word), ""))
            return out

        months, weeks = 12, 52
        if year == self.today.year:  # the year is not over: only count the part that has passed
            months = self.today.month
            weeks = min(52, (self.today - dt.date(year, 1, 1)).days // 7 + 1)
        return {"films": bars(films, "film"), "lists": bars(lists, "list"), "lists_made": made, "days": days, "logged": len(entries),
                "per_month": len(entries) / months, "per_week": len(entries) / weeks}

    def heatmap(self, year, entries):
        count = Counter(e.day for e in entries)
        first, days = dt.date(year, 1, 1), 366 if calendar.isleap(year) else 365
        cells = [(first + dt.timedelta(days=i)) for i in range(days)]
        most = max(count.values())
        busiest = max(count, key=lambda d: (count[d], d))
        return {"days": [(d, count.get(d.isoformat(), 0)) for d in cells], "active": len(count), "most": most, "busiest": busiest}

    def milestones(self, entries):
        steps = [(n, entries[n - 1]) for n in range(50, min(len(entries), self.limits["milestones_until"]) + 1, 50)]
        return {"first": entries[0], "last": entries[-1], "steps": steps}

    def breakdown(self, year, entries):
        total = len(entries)
        new = sum(1 for e in entries if e.film.year and e.film.year >= year)
        again = sum(e.rewatch for e in entries)
        reviewed = sum(e.review for e in entries)
        ratings = Counter(e.rating for e in entries if e.rating)
        return {"total": total, "new": new, "again": again, "reviewed": reviewed,
                "ratings": [(step / 2, ratings.get(step / 2, 0)) for step in range(1, 11)],
                "average": average([e.rating for e in entries]), "watchlist": watchlist_year(self.lib.state, year)}

    def highs_and_lows(self, films):
        out = []
        with_avg = [f for f in films if f.avg is not None]
        if with_avg:
            high, low = max(with_avg, key=lambda f: (f.avg, f.votes)), min(with_avg, key=lambda f: (f.avg, -f.votes))
            known = max(with_avg, key=lambda f: f.votes)
            out += [("Highest Average", high, "star", f"{high.avg:.2f}"), ("Lowest Average", low, "star", f"{low.avg:.2f}"), ("Most Popular", known, "star", f"{known.avg:.2f}")]
        # Films the dataset does not know are obscure, unless they are simply too new for it.
        recent = (self.today - dt.timedelta(days=150)).isoformat()
        old_enough = lambda f: (f.released or f"{f.year or 9999}-12-31") < recent
        measured = [(f.votes, f) for f in films if f.votes] + [(f.tmdb_votes, f) for f in films if not f.votes and f.avg is None and old_enough(f)]
        if measured:
            out.append(("Most Obscure", min(measured, key=lambda x: (x[0], x[1].name))[1], "", ""))
        dated = [f for f in films if f.released]
        if dated:
            new, old = max(dated, key=lambda f: f.released), min(dated, key=lambda f: f.released)
            day = lambda f: f"{(d := dt.date.fromisoformat(f.released[:10])).day} {d:%B %Y}"
            out += [("Newest", new, "", day(new)), ("Oldest", old, "", day(old))]
        timed = [f for f in films if f.minutes]
        if timed:
            long, short = max(timed, key=lambda f: f.minutes), min(timed, key=lambda f: f.minutes)
            out += [("Longest", long, "", plural(long.minutes, "minute")), ("Shortest", short, "", plural(short.minutes, "minute"))]
        return out
