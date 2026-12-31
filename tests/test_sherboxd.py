"""Run with: python3 -m unittest -v   (needs no key, no network and no real data)"""

import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import export_zip, feed  # noqa: E402
from app import dataset, schedule  # noqa: E402
from app.dataset import Dataset  # noqa: E402
from app.library import Library  # noqa: E402
from app.lists import FilmList, Item, ListFiles, parse, plain, watchlist_changes, watchlist_year  # noqa: E402
from app.names import crew_groups  # noqa: E402
from app.pages import Pages  # noqa: E402
from app.publish import Site  # noqa: E402
from app.settings import Problem, Settings  # noqa: E402
from app.state import State  # noqa: E402
from app.stats import Stats  # noqa: E402
from app.tmdb import DAY, Tmdb  # noqa: E402
from app.update import Job  # noqa: E402
from app.text import code_to_id, film_key, id_to_code, norm, slugify  # noqa: E402

FILMS = {1: ("Alpha", 1999), 2: ("Beta", 2005), 3: ("Gamma: The Return", 2024), 4: ("Twins", 1976), 5: ("Twins", 1976)}


def link(number, kind):
    return "https://boxd.it/" + id_to_code(number, kind)


def make_zip(path, entries, films=FILMS, ratings=None, likes=(), user="someone", reviews=(), leave_out=()):
    """entries: [(number, film, day watched, rating, rewatch)]"""

    def table(head, rows):
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(head)
        writer.writerows(rows)
        return out.getvalue()

    ratings = ratings if ratings is not None else {k: 3 for k in films}
    parts = {
        "profile.csv": table(["Username"], [[user]]),
        "watched.csv": table(["Date", "Name", "Year", "Letterboxd URI"], [["2024-01-01", *films[k], link(k, 0)] for k in films]),
        "ratings.csv": table(["Date", "Name", "Year", "Letterboxd URI", "Rating"], [["2024-01-01", *films[k], link(k, 0), r] for k, r in ratings.items()]),
        "likes/films.csv": table(["Date", "Name", "Year", "Letterboxd URI"], [["2024-01-01", *films[k], link(k, 0)] for k in likes]),
        "diary.csv": table(["Date", "Name", "Year", "Letterboxd URI", "Rating", "Rewatch", "Tags", "Watched Date"],
                           [[day, *films[k], link(n, 1), rating, "Yes" if again else "", "", day] for n, k, day, rating, again in entries]),
        "reviews.csv": table(["Date", "Name", "Year", "Letterboxd URI", "Rating", "Rewatch", "Review", "Tags", "Watched Date"],
                             [["2024-01-01", "x", "", link(n, 1), "", "", "secret text", "", ""] for n in reviews]),
        "lists/one.csv": 'Letterboxd list export v7\nDate,Name,Tags,URL,Description\n2024-01-01,My List,,https://boxd.it/abc,"Hello <b>there</b>"\n\nPosition,Name,Year,URL,Description\n',
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in parts.items():
            if name not in leave_out:
                archive.writestr(name, text)
    return path


def feed_item(number, name, year, day, rating=None, slug=None, tmdb=None, kind="watch", again="No", like="No"):
    return (f"<item><link>https://letterboxd.com/someone/film/{slug or slugify(name)}/</link><guid>letterboxd-{kind}-{number}</guid>"
            f"<pubDate>Fri, 03 Jan 2025 10:00:00 +0000</pubDate><letterboxd:watchedDate>{day}</letterboxd:watchedDate><letterboxd:rewatch>{again}</letterboxd:rewatch>"
            f"<letterboxd:filmTitle>{name}</letterboxd:filmTitle><letterboxd:filmYear>{year}</letterboxd:filmYear>"
            + (f"<letterboxd:memberRating>{rating}</letterboxd:memberRating>" if rating else "") + f"<letterboxd:memberLike>{like}</letterboxd:memberLike>"
            + (f"<tmdb:movieId>{tmdb}</tmdb:movieId>" if tmdb else "") + "</item>")


def make_feed(*items):
    return ('<?xml version="1.0"?><rss xmlns:letterboxd="https://letterboxd.com" xmlns:tmdb="https://themoviedb.org"><channel>' + "".join(items) + "</channel></rss>").encode()


class NoTmdb:
    def film(self, kind, number):
        return None

    collection = pictures = is_missing = film


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.settings = Settings({"username": "someone", "today": "2025-06-15T12:00:00", "folders": {k: str(self.folder / k) for k in ("data", "lists", "web", "private", "key")}})
        self.state = State(self.folder / "data" / "state.db")
        self.zip = self.folder / "letterboxd-someone-2025-01-02-10-00-utc.zip"
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.addCleanup(self.state.db.close)

    def library(self):
        library = Library(self.settings, self.state, Dataset(self.folder / "none.db"), NoTmdb(), ListFiles(self.settings, self.state))
        library.fill(library.films.values())
        return library

    def read(self, *items, now="2025-01-03T12:00:00+00:00"):
        return feed.store(self.state, *feed.parse(make_feed(*items)), now=now)


class Codes(unittest.TestCase):
    def test_short_links_and_feed_numbers_are_the_same_number(self):
        self.assertEqual(code_to_id("https://boxd.it/hSkdhh"), 1637699789)
        self.assertEqual(id_to_code(1637699789, 1), "hSkdhh")
        self.assertEqual(code_to_id("https://boxd.it/29YC"), 51501)

    def test_names(self):
        self.assertEqual(norm("Amélie & Co: Part-2"), "amelieandcopart2")
        self.assertEqual(slugify("Catherine O'Hara"), "catherine-ohara")
        self.assertEqual(slugify("Robert Downey Jr."), "robert-downey-jr")

    def test_crew_groups(self):
        for job, department, group in (("Producer", "Production", "Producers"), ("Executive Producer", "Production", "Exec. Producers"), ("Foley Artist", "Sound", "Sound"),
                                       ("Second Unit Director of Photography", "Camera", "Add. Photography"), ("Stunt Double", "Crew", "Stunts")):
            self.assertEqual(crew_groups(job, department), [group], job)
        self.assertEqual(crew_groups("Thanks", "Crew"), [])


class Zip(Base):
    def test_reads_a_good_export(self):
        make_zip(self.zip, [(100, 1, "2024-12-30", 4, False), (101, 2, "2025-01-01", 3.5, True)], likes=[2], reviews=[100])
        facts = export_zip.load(self.state, self.zip, "Someone")
        self.assertEqual((facts["films"], facts["entries"], facts["made"][:16]), (5, 2, "2025-01-02T10:00"))
        library = self.library()
        self.assertEqual([(e.film.name, e.day, e.rating, e.rewatch, e.review) for e in library.entries],
                         [("Alpha", "2024-12-30", 4.0, False, True), ("Beta", "2025-01-01", 3.5, True, False)])
        self.assertEqual([f.name for f in library.films.values() if f.liked], ["Beta"])
        dump = "\n".join(self.state.db.iterdump())
        self.assertNotIn("secret text", dump)  # review texts never get into the database

    def test_two_films_with_one_name_stay_two_films(self):
        make_zip(self.zip, [(100, 4, "2024-12-30", 4, False), (101, 5, "2025-01-01", 3, False)])
        export_zip.load(self.state, self.zip, "someone")
        library = self.library()
        self.assertEqual(len(library.films), 5)
        self.assertEqual(len({e.film.key for e in library.entries}), 2)

    def test_refuses_bad_files_and_keeps_the_old_data(self):
        make_zip(self.zip, [(100, 1, "2024-12-30", 4, False)])
        export_zip.load(self.state, self.zip, "someone")
        bad = {
            "other member": make_zip(self.folder / "a.zip", [(100, 1, "2024-12-30", 4, False)], user="other"),
            "no diary": make_zip(self.folder / "b.zip", [], leave_out=("diary.csv",)),
            "empty": make_zip(self.folder / "c.zip", []),
            "older": make_zip(self.folder / "letterboxd-someone-2024-01-02-10-00-utc.zip", [(100, 1, "2024-01-01", 4, False)]),
            "half": make_zip(self.folder / "letterboxd-someone-2025-02-02-10-00-utc.zip", [(100, 1, "2024-12-30", 4, False)], films={1: FILMS[1]}),
        }
        (self.folder / "d.zip").write_bytes(b"not a zip")
        bad["broken"] = self.folder / "d.zip"
        for name, path in bad.items():
            with self.subTest(name), self.assertRaises(Problem):
                export_zip.load(self.state, path, "someone")
        self.assertEqual(len(self.library().entries), 1)


class Feed(Base):
    def setUp(self):
        super().setUp()
        make_zip(self.zip, [(100, 1, "2024-12-28", 4, False), (101, 2, "2024-12-30", 3.5, False), (102, 3, "2025-01-01", 3, False)], likes=[2])
        export_zip.load(self.state, self.zip, "someone")
        self.known = [feed_item(100, "Alpha", 1999, "2024-12-28", 4), feed_item(101, "Beta", 2005, "2024-12-30", 3.5), feed_item(102, "Gamma: The Return", 2024, "2025-01-01", 3)]

    def test_known_entries_are_not_counted_twice(self):
        self.read(*self.known)
        self.assertEqual(len(self.library().entries), 3)
        self.assertFalse(self.read(*self.known, now="2025-01-03T14:00:00+00:00"))

    def test_new_film(self):
        self.assertTrue(self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5, tmdb=77, kind="review", like="Yes")))
        library = self.library()
        new = library.entries[-1]
        self.assertEqual((len(library.films), new.film.name, new.film.rating, new.film.tmdb, new.film.liked, new.review), (6, "Delta", 4.5, 77, True, True))

    def test_rewatch_of_a_seen_film_changes_its_rating(self):
        self.read(*self.known, feed_item(103, "Alpha", 1999, "2025-01-03", 5, again="Yes"))
        library = self.library()
        self.assertEqual((len(library.films), len(library.entries)), (5, 4))
        self.assertEqual(next(f.rating for f in library.films.values() if f.name == "Alpha"), 5.0)

    def test_changed_and_deleted_entries(self):
        changed = [self.known[0], feed_item(101, "Beta", 2005, "2024-12-31", 1), self.known[2]]
        self.assertTrue(self.read(*changed))
        entry = next(e for e in self.library().entries if e.id == 101)
        self.assertEqual((entry.day, entry.rating, entry.film.liked), ("2024-12-31", 1.0, True))
        self.assertTrue(self.read(self.known[0], self.known[2], now="2025-01-03T14:00:00+00:00"))
        self.assertEqual([e.id for e in self.library().entries], [100, 102])
        self.assertTrue(self.read(*changed, now="2025-01-03T16:00:00+00:00"))  # it was only hidden
        self.assertEqual(len(self.library().entries), 3)

    def test_backdated_entry_is_not_taken_for_deleted(self):
        self.read(*self.known, feed_item(103, "Old One", 1950, "2013-05-05", 3))
        self.read(*self.known[1:], feed_item(104, "New One", 2025, "2025-01-04", 3), now="2025-01-04T12:00:00+00:00")
        self.assertIn(103, [e.id for e in self.library().entries])

    def test_too_many_films_at_once(self):
        self.read(*[feed_item(200 + i, f"Film {i}", 2020, "2025-01-05", 3) for i in range(10)])
        self.assertTrue(self.state.get("feed_gap"))

    def test_newer_zip_wins(self):
        self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5))
        newer = make_zip(self.folder / "letterboxd-someone-2025-01-05-10-00-utc.zip", [(100, 1, "2024-12-28", 2, False), (102, 3, "2025-01-01", 3, False)])
        export_zip.load(self.state, newer, "someone")
        library = self.library()
        self.assertEqual([e.id for e in library.entries], [100, 102])  # 101 and 103 were deleted before the new zip was made
        self.assertEqual(library.entries[0].rating, 2.0)

    def newer_zip(self, *more, **films):
        """An export that also has the film with number 103."""
        return make_zip(self.folder / "letterboxd-someone-2025-01-05-10-00-utc.zip", [(100, 1, "2024-12-28", 4, False), (101, 2, "2024-12-30", 3.5, False), (102, 3, "2025-01-01", 3, False), (103, 6, "2025-01-03", 4.5, False), *more],
                        films={**FILMS, 6: ("Delta", 2025), **{int(k[1:]): v for k, v in films.items()}})

    def delta(self):
        return [f for f in self.library().films.values() if f.name == "Delta"]

    def test_a_correction_survives_the_next_export(self):
        self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5, slug="delta-2025"))
        [film] = self.delta()
        self.assertEqual((film.key, film.tmdb, bool(film.doubt)), ("slug:delta-2025", None, True))
        with self.state.db as db:
            db.execute("INSERT INTO fix VALUES(?,?,?,?)", (film.key, "movie", 4242, "now"))
        for step in ("before the export", "after the export", "and after the feed was read again"):
            with self.subTest(step):
                [film] = self.delta()
                self.assertEqual((film.tmdb, film.slug, film.how, film.doubt), (4242, "delta-2025", "fixed by you", ""))
            if step.startswith("before"):
                export_zip.load(self.state, self.newer_zip(), "someone")
            else:
                self.read(feed_item(103, "Delta", 2025, "2025-01-03", 4.5, slug="delta-2025"), now="2025-01-06T12:00:00+00:00")
        self.assertEqual(film.key, "6")

    def test_it_is_fine_survives_the_next_export(self):
        self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5, slug="delta-2025"))
        with self.state.db as db:
            db.execute("INSERT INTO accepted VALUES('slug:delta-2025', 'now')")
        export_zip.load(self.state, self.newer_zip(), "someone")
        self.assertEqual([f.doubt for f in self.delta()], [""])

    def test_a_correction_stays_when_only_the_diary_entry_is_deleted(self):
        self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5, slug="delta-2025"))
        with self.state.db as db:
            db.execute("INSERT INTO fix VALUES('slug:delta-2025', 'movie', 4242, 'now')")
        export_zip.load(self.state, self.newer_zip(), "someone")
        self.read(*self.known, now="2025-01-06T12:00:00+00:00")
        self.assertEqual(([f.tmdb for f in self.delta()], [e.id for e in self.library().entries]), ([4242], [100, 101, 102]))

    def test_a_correction_does_not_reach_another_film_with_the_same_name(self):
        self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5, slug="delta-2025"))
        with self.state.db as db:
            db.execute("INSERT INTO fix VALUES('slug:delta-2025', 'movie', 4242, 'now')")
        export_zip.load(self.state, self.newer_zip(f7=("Delta", 1990)), "someone")
        self.assertEqual({f.year: f.tmdb for f in self.delta()}, {2025: 4242, 1990: None})

    def test_the_film_named_by_the_feed_is_still_known_after_the_next_export(self):
        self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5, slug="delta-2025", tmdb=77))
        export_zip.load(self.state, self.newer_zip(), "someone")
        [film] = self.delta()
        self.assertEqual((film.key, film.tmdb, film.slug, film.doubt), ("6", 77, "delta-2025", ""))

    def test_a_film_found_by_searching_stays_found(self):
        self.read(*self.known, feed_item(103, "Delta", 2025, "2025-01-03", 4.5, slug="delta-2025"))
        asked = []
        for _ in range(2):
            library = self.library()
            library.tmdb.search = lambda name, year: asked.append(name) or (("movie", 9) if name == "Delta" else None)
            library.search_missing()
            self.assertEqual([(f.tmdb, f.doubt) for f in library.films.values() if f.name == "Delta"], [(9, "")])
        self.assertEqual(asked.count("Delta"), 1)

    def test_dangerous_xml_is_refused(self):
        with self.assertRaises(Problem):
            feed.parse(b'<!DOCTYPE x [<!ENTITY a "b">]><rss><channel/></rss>')
        with self.assertRaises(Problem):
            feed.parse(b"<rss><channel>")


class Numbers(Base):
    def stats(self, entries, **more):
        make_zip(self.zip, entries, **more)
        export_zip.load(self.state, self.zip, "someone")
        return Stats(self.library(), self.settings)

    def test_streak_and_double_days(self):
        stats = self.stats([(1, 1, "2024-12-29", 3, False), (2, 2, "2024-12-30", 3, False), (3, 3, "2025-01-05", 3, False), (4, 1, "2025-01-06", 3, True), (5, 2, "2025-01-06", 3, True), (6, 1, "2025-02-01", 3, True)])
        # Sunday 29 December, the week of the 30th and the week of 6 January: three weeks in a row
        self.assertEqual(stats.longest_streak(), 3)
        self.assertEqual(dict((n[0], n[1]) for n in stats.main_numbers())["2+ film days"], "1")

    def test_most_watched(self):
        entries = [(1, 1, "2025-01-01", 3, True), (2, 2, "2025-01-02", 3, False), (3, 2, "2025-01-03", 3, True), (4, 3, "2025-01-04", 3, False)]
        stats = self.stats(entries)
        self.assertEqual([(f.name, t) for f, t in stats.most_watched(stats.entries, 36, count_marked=True)], [("Alpha", "Twice"), ("Beta", "Twice")])
        self.assertEqual([(f.name, t) for f, t in stats.most_watched(stats.entries, 8)], [("Beta", "Twice")])

    def test_dates_are_never_moved(self):
        stats = self.stats([(1, 1, "2025-01-01", 3, False), (2, 2, "2025-12-31", 3, False)])
        weeks = stats.weeks(2025, stats.by_year[2025])
        self.assertEqual((weeks["films"][0][1], weeks["films"][52][1], weeks["days"]), (1, 1, [0, 0, 2, 0, 0, 0, 0]))

    def test_background_lines(self):
        stats = self.stats([(d, 1, f"2025-01-{d:02d}", 3, False) for d in (1, 2, *range(8, 25), 30)])
        self.assertEqual(stats.background(), [[(1, 2, 0), (8, 10, 0), (11, 20, 1), (21, 24, 2), (30, 30, 2)]])


class Lists(Base):
    def test_incomplete_files_are_refused(self):
        good = {"name": "A", "link": "https://letterboxd.com/x/list/a/", "total": 1, "films": [{"title": "Alpha", "year": 1999, "slug": "alpha", "tmdb_id": 5}]}
        self.assertEqual(parse(json.dumps(good), "a.json").items[0].tmdb, 5)
        for bad in ({**good, "total": 2}, {**good, "films": "x"}, {"name": "A"}, []):
            self.assertIsNone(parse(json.dumps(bad), "a.json"))
        self.assertIsNone(parse("{half a fi", "a.json"))

    def test_a_broken_file_does_not_replace_the_last_good_one(self):
        folder = self.settings.lists / "data"
        folder.mkdir(parents=True)
        good = json.dumps({"name": "A", "total": 1, "films": [{"title": "Alpha", "year": 1999, "slug": "alpha"}]})
        (folder / "a.json").write_text(good)
        self.assertEqual(len(ListFiles(self.settings).rings["a.json"].items), 1)
        (folder / "a.json").write_text(good[:40])
        self.assertEqual(len(ListFiles(self.settings).rings["a.json"].items), 1)

    def test_descriptions_become_one_plain_line(self):
        self.assertEqual(plain('<b>Done &#x2705;: 5/5</b>\r\nEnd date: \r\n\r\n\u2705\u2705\u2705\r\n<a href="https://boxd.it/x">Original list</a>'), "Done \u2705: 5/5")
        self.assertNotIn("<", plain("<script>alert(1)</script> hello <i>you"))

    def test_watchlist_counting(self):
        look = lambda *slugs: FilmList("w", "", "", [Item(s, 2000, s, None, None) for s in slugs])
        watchlist_changes(self.state, look("a", "b", "c"), {}, "2025-01-01")
        watchlist_changes(self.state, look("c", "d"), {"a": "2025-01-10"}, "2025-01-11")
        self.assertEqual(watchlist_year(self.state, 2025), (1, 1))  # a was watched, b only removed, d added
        self.assertIsNone(watchlist_year(self.state, 2024))


class Datasets(Base):
    def test_other_names_for_the_columns(self):
        self.assertEqual(dataset.columns(["Link", "Name", "Release_Year", "average_rating", "x"]), {"slug": "Link", "title": "Name", "year": "Release_Year", "avg": "average_rating"})
        self.assertEqual(dataset.columns(["mean_rating", "letterboxd_rating"])["avg"], "letterboxd_rating")

    def test_values_in_many_ways(self):
        self.assertEqual([dataset._slug(v) for v in ("https://letterboxd.com/film/heat-1995/", "film:123", "heat-1995", "a b", None)], ["heat-1995", "film:123", "heat-1995", None, None])
        self.assertEqual([dataset._number(v) for v in ("1999", 1999.0, "", None, float("nan"), -1)], [1999, 1999, None, None, None, None])
        self.assertEqual([dataset._words(v) for v in (["A", " B "], "A, B", '["A","B"]', "['A', 'B']", None)], [["A", "B"]] * 4 + [[]])
        self.assertEqual(list(dataset._persons([{"name": "A", "slug": "a"}, {"name": "B", "slug": "contributor:b"}, "C"])), [("A", "a"), ("B", None), ("C", None)])

    def test_license(self):
        self.assertEqual([dataset._license(v) for v in ("cc-by-nc-4.0", "mit", None)], ["CC BY-NC 4.0", "mit", "license not stated"])

    def test_only_averages_that_fit_are_taken(self):
        def make(name, shift, count):
            file = self.folder / name
            db = sqlite3.connect(file)
            db.executescript(dataset.SCHEMA)
            db.executemany("INSERT INTO film(slug, key, avg, votes) VALUES(?,?,?,9)", [(f"f{i}", film_key(f"Film {i}", 2000), 3 + shift) for i in range(count)])
            db.commit()
            db.close()
            made = Dataset(file)
            self.addCleanup(made.close)
            return made

        films, old = [(f"Film {i}", 2000) for i in range(20)], make("old.db", 0, 20)
        self.assertEqual(dataset.compare(old, make("good.db", .05, 19), films), 19)
        for bad in (make("few.db", 0, 10), make("apart.db", 1, 20)):
            with self.assertRaises(Problem):
                dataset.compare(old, bad, films)


CRON = """# my own
MAILTO=me
0 6 * * * flock -w 7200 '/x/.lock' '/usr/bin/node' '/x/fetch-lists.mjs' >> '{log}' 2>&1 # letterboxd-lists

# Sherboxd: start
10 */2 * * * /usr/bin/python3 /x/sherboxd/sherboxd.py feed --quiet
* * * * * /usr/bin/python3 /x/sherboxd/sherboxd.py inbox --quiet
# Sherboxd: end
"""


class Schedule(Base):
    def setUp(self):
        super().setUp()
        clock = patch.dict(os.environ, {"TZ": "UTC"})  # cron goes by the clock of the server
        clock.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(clock.stop)

    def first(self, when, now, count=1):
        times = schedule.runs(when, dt.datetime.fromisoformat(now + "+00:00"))
        return [f"{at:%Y-%m-%d %H:%M}" for _, at in zip(range(count), times)]

    def test_next_runs(self):
        for when, now, wanted in (
            ("10 */2 * * *", "2026-12-31T22:10:00", ["2027-01-01 00:10", "2027-01-01 02:10"]),
            ("30 7,19 * * *", "2026-12-31T07:29:59", ["2026-12-31 07:30", "2026-12-31 19:30"]),
            ("* * * * *", "2026-12-31T23:59:30", ["2027-01-01 00:00", "2027-01-01 00:01"]),
            ("0 0 29 2 *", "2026-12-31T00:00:00", ["2028-02-29 00:00"]),
            ("5 4 * * sun", "2026-12-31T00:00:00", ["2027-01-03 04:05", "2027-01-10 04:05"]),
            ("0 0 1 * 7", "2026-12-31T00:00:00", ["2027-01-01 00:00", "2027-01-03 00:00"]),  # with both given, one is enough
            ("0 9-17/4 * jan-mar 1-5", "2026-12-31T00:00:00", ["2027-01-01 09:00", "2027-01-01 13:00"]),
            ("@daily", "2026-12-31T12:00:00", ["2027-01-01 00:00"]),
            ("@reboot", "2026-12-31T12:00:00", []), ("99 * * * *", "2026-12-31T12:00:00", []),
        ):
            with self.subTest(when):
                self.assertEqual(self.first(when, now, max(len(wanted), 1)), wanted)

    def test_plain_words(self):
        now, zone = dt.datetime(2026, 12, 31, 11, 40, tzinfo=dt.timezone.utc), dt.timezone(dt.timedelta(hours=5))
        for when, wanted in (("10 */2 * * *", "every 2 hours"), ("* * * * *", "every minute"), ("*/5 * * * *", "every 5 minutes"), ("0 * * * *", "every hour"), ("30 7,19 * * *", "daily at 00:30 and 12:30"),
                             ("0 6 * * *", "daily at 11:00"), ("0 0 * * 1", "0 0 * * 1"), ("@reboot", "@reboot")):
            self.assertEqual(schedule.words(when, now, zone), wanted)

    def test_overview(self):
        log = self.folder / "fetch.log"
        log.write_text("x")
        os.utime(log, (1798700000, 1798700000))
        self.state.set("runs", {"feed": {"at": "2026-12-31T15:10:01+05:00", "ok": True, "note": "Nothing new.", "seconds": 2}})
        with patch.object(schedule, "crontab", lambda: CRON.format(log=log)):
            seen = schedule.overview(self.settings, self.state, dt.datetime(2026, 12, 31, 11, 40, tzinfo=dt.timezone.utc))
        jobs = {j["name"]: j for j in seen["jobs"]}
        self.assertEqual(list(jobs), ["New films", "Full update", "20 ring lists"])
        self.assertEqual((jobs["New films"]["next"][:16], jobs["New films"]["last"][:16]), ("2026-12-31T17:10", "2026-12-31T15:10"))
        self.assertEqual((jobs["Full update"]["when"], jobs["Full update"]["next"]), ("not in cron", None))
        mine = jobs["20 ring lists"]
        self.assertIn("List Progress", mine["about"])
        self.assertEqual((mine["button"], mine["id"], mine["since"]), (True, "other-fetch-lists-mjs", None))
        self.assertEqual((True, mine["next"][:16], dt.datetime.fromisoformat(mine["last"]).timestamp()), (True, "2027-01-01T11:00", 1798700000))

    def test_without_cron_the_page_still_works(self):
        def none():
            raise Problem("no cron")
        with patch.object(schedule, "crontab", none):
            self.assertEqual({j["when"] for j in schedule.overview(self.settings, self.state)["jobs"]}, {"not in cron"})


class Runs(Base):
    def setUp(self):
        super().setUp()
        quiet = patch.object(schedule, "crontab", lambda: "")
        quiet.start()
        self.addCleanup(quiet.stop)
        self.job = Job(self.settings, quiet=True)
        self.addCleanup(self.job.state.db.close)
        self.addCleanup(self.job.lock.close)
        self.inbox = self.settings.private / "inbox"

    def shown(self):
        seen = json.loads((self.settings.private / "jobs.json").read_text())
        return seen["running"], {j["id"]: j for j in seen["jobs"]}

    def test_good_and_bad_runs_are_told(self):
        def good():
            self.assertEqual(self.shown()[0]["job"], "feed")  # the page can see that it is working
            self.job.note = "Nothing new."
        self.assertTrue(self.job.run(good, "feed"))
        running, jobs = self.shown()
        self.assertEqual((running, jobs["feed"]["ok"], jobs["feed"]["note"]), (None, True, "Nothing new."))

        def bad():
            raise Problem("No key.")
        self.assertFalse(self.job.run(bad, "refresh"))
        self.assertEqual((self.shown()[0], self.shown()[1]["refresh"]["ok"], self.shown()[1]["refresh"]["note"]), (None, False, "No key."))

    def test_a_killed_run_does_not_count_as_working_for_ever(self):
        self.job.working("refresh")
        self.job.run(self.job.inbox_job, "inbox")
        running, jobs = self.shown()
        self.assertEqual((running, jobs["refresh"]["ok"], self.job.state.get("runs")["inbox"]["ok"]), (None, False, True))

    def test_buttons(self):
        did = []
        self.job.feed_job, self.job.refresh_job = lambda: did.append("feed"), lambda: did.append("refresh")
        self.job.run(self.job.inbox_job, "inbox")
        self.assertEqual(did, [])
        (self.inbox / "run-feed.json").write_text("{}")
        self.job.run(self.job.inbox_job, "inbox")
        for name in ("feed", "refresh", "password", "../x"):  # a full update reads the feed too, and nothing else can be started
            (self.inbox / f"run-{name.replace('/', '')}.json").write_text("{}")
        self.job.run(self.job.inbox_job, "inbox")
        self.job.run(self.job.inbox_job, "inbox")
        self.assertEqual(did, ["feed", "refresh"])
        self.assertTrue(self.shown()[1]["feed"]["ok"] and self.shown()[1]["refresh"]["ok"])


class OtherJobs(Base):
    """The jobs that make the list files. The button starts the line that is in cron, nothing else."""

    def setUp(self):
        super().setUp()
        self.settings.raw["other_jobs"] = {"make-a": ["A", "a"], "make-b": ["B", "b"]}
        self.go, self.log = self.folder / "go", self.folder / "a.log"
        self.cron = (f"0 6 * * * echo make-a >> '{self.log}' 2>&1; while [ ! -e '{self.go}' ]; do sleep 0.02; done # mine\n"
                     f"0 6 * * * echo make-b; exit 2 # mine\n0 6 * * * touch '{self.folder}/not-described'\n0 6 * * * echo make-b % x # percent\n")
        cron = patch.object(schedule, "crontab", lambda: self.cron)
        cron.start()
        self.addCleanup(cron.stop)
        self.addCleanup(self.go.touch)
        self.job = Job(self.settings, quiet=True)
        self.addCleanup(self.job.state.db.close)
        self.addCleanup(self.job.lock.close)
        self.did = []
        self.job.refresh_job, self.job.feed_job = lambda: self.did.append("refresh"), lambda: self.did.append("feed")
        self.job.write_jobs()  # makes the folders

    def press(self, *names):
        for name in names:
            (self.settings.private / "inbox" / f"run-{name}.json").write_text("{}")
        self.job.run(self.job.inbox_job, "inbox")
        self.shown = json.loads((self.settings.private / "jobs.json").read_text())["jobs"]
        return {j["name"]: j for j in reversed(self.shown)}

    def until_done(self, name):
        for _ in range(300):
            if not schedule.working(self.settings, name):
                return
            time.sleep(0.02)
        self.fail("still working")

    def test_from_the_button_to_the_pages(self):
        jobs = self.press("other-make-a")
        self.assertTrue(jobs["A"]["since"])
        self.assertFalse(self.press("feed", "other-make-a")["B"]["since"])  # the rest goes on, and it does not start twice
        self.assertEqual((self.did, self.log.read_text()), (["feed"], "make-a\n"))
        self.go.touch()
        self.until_done("other-make-a")
        jobs = self.press()
        self.assertEqual((jobs["A"]["since"], jobs["A"]["ok"], jobs["A"]["note"], self.did), (None, True, "Done.", ["feed", "refresh"]))
        self.press()
        self.assertEqual(self.did, ["feed", "refresh"])  # only once

    def test_a_bad_end_is_told(self):
        self.press("other-make-b")
        self.until_done("other-make-b")
        jobs = self.press()
        self.assertEqual((jobs["B"]["ok"], jobs["B"]["note"]), (False, "Not everything worked."))

    def test_only_described_jobs_can_be_started(self):
        self.press("other-touch", "other-not-described", "other-", "other-make-a;touch x")
        self.assertEqual([p.name for p in (self.settings.private / "inbox").iterdir()], [])
        self.assertFalse((self.folder / "not-described").exists() or self.log.exists())
        self.assertEqual([j["button"] for j in self.shown], [True, True, True, True, False, False])  # ours, A, B, not described, with a %


class Keeping(Base):
    """Nothing from TMDB is kept for more than six months."""

    def test_pictures_are_fetched_again_in_time(self):
        self.settings.web.mkdir(parents=True)
        site, asked = Site(self.settings), []

        def picture(name, days, works=True, **more):
            (site.store / name).write_bytes(b"old")
            os.utime(site.store / name, (time.time() - days * DAY,) * 2)

            def download(address, kept):
                asked.append(name)
                return bool(works and kept.write_bytes(b"new"))
            with patch.object(site, "_download", download):
                found = site.picture("x", name, **more)
            return found and (self.settings.web / found).read_bytes()

        self.assertEqual(picture("a.jpg", 100, renew=True), b"old")
        self.assertEqual(picture("own.jpg", 400), b"old")  # his own picture stays
        self.assertEqual(asked, [])
        self.assertEqual(picture("b.jpg", 151, renew=True), b"new")
        self.assertEqual(picture("c.jpg", 160, works=False, renew=True), b"old")  # TMDB is down: later again
        self.assertEqual(picture("d.jpg", 160, renew=True), b"old")  # and not more tries in this run
        self.assertEqual(asked, ["b.jpg", "c.jpg"])
        self.assertIsNone(picture("e.jpg", 176, renew=True))  # too old to keep
        picture("f.jpg", 151)
        site.tidy({"img/b.jpg"}, [])
        self.assertEqual({p.name for p in site.store.iterdir()}, {"a.jpg", "b.jpg"})

    def test_old_details_that_nobody_uses_go(self):
        tmdb = Tmdb(self.settings, "key")
        self.addCleanup(tmdb.db.close)
        for name in ("movie/1", "movie/2", "movie/3"):
            tmdb._save(name, {"x": 1}, 999 * DAY)
        for name, days in (("movie/1", 160), ("movie/2", 160), ("movie/3", 20)):
            tmdb.dates[name] = (time.time() - days * DAY, *tmdb.dates[name][1:])
        tmdb.fetch(["movie/1"], 0)
        self.assertEqual(tmdb.forget(), 1)
        self.assertEqual([r[0] for r in tmdb.db.execute("SELECT id FROM item ORDER BY id")], ["movie/1", "movie/3"])


class Checker(HTMLParser):
    """Finds tags that are closed in the wrong order, and ids that are used twice."""

    ALONE = {"meta", "link", "img", "br", "input", "circle", "rect", "path", "use"}

    def __init__(self, page):
        super().__init__()
        self.open, self.wrong, self.ids, self.tags = [], [], [], set()
        self.feed(page)

    def handle_starttag(self, tag, attributes):
        self.tags.add(tag)
        self.ids += [v for k, v in attributes if k == "id"]
        self.wrong += [f"{tag} {k}" for k, _ in attributes if k.startswith("on")]
        if tag not in self.ALONE:
            self.open.append(tag)

    def handle_startendtag(self, tag, attributes):
        self.ids += [v for k, v in attributes if k == "id"]

    def handle_endtag(self, tag):
        if tag not in self.ALONE and (not self.open or self.open.pop() != tag):
            self.wrong.append(tag)


class Rendering(Base):
    def pages(self, entries, **more):
        make_zip(self.zip, entries, **more)
        export_zip.load(self.state, self.zip, "someone")
        stats = Stats(self.library(), self.settings)
        pages = Pages(self.settings, stats, {})
        return pages.main(stats.main()), [pages.year(stats.year(y)) for y in stats.years()]

    def look(self, page):
        found = Checker(page)
        self.assertEqual((found.wrong, found.open), ([], []))
        self.assertEqual(len(found.ids), len(set(found.ids)))
        self.assertTrue(page.rstrip().endswith("</html>"))
        return found

    def test_almost_no_data(self):
        main, years = self.pages([(1, 1, "2025-01-01", "", False)], films={1: FILMS[1]}, ratings={})
        self.look(main)
        self.assertEqual(years, [])  # one film is not enough for a page of its own

    def test_a_small_year(self):
        main, years = self.pages([(n, n % 5 + 1, f"2025-{n:02d}-01", 3, n > 5) for n in range(1, 13)])
        self.assertEqual(len(years), 1)
        for page in (main, *years):
            self.look(page)
        self.assertIn("2025…", main)

    def test_nasty_names_stay_text(self):
        folder = self.settings.lists / "my-lists"
        folder.mkdir(parents=True)
        nasty = '"><script>alert(1)</script><img src=x onerror=alert(2)>'
        films = {k: (f"{nasty}{k}", 2000 + k) for k in range(1, 4)}
        items = [{"title": n, "year": y, "slug": f"film-{k}"} for k, (n, y) in films.items()]
        (folder / "a.json").write_text(json.dumps({"name": nasty, "link": "javascript:alert(3)", "tags": ["topstats", "allstats", "liststats"], "total": 3, "films": items, "created": "2025-01-01"}))
        main, years = self.pages([(n, n % 3 + 1, f"2025-01-{n:02d}", 3, False) for n in range(1, 13)], films=films)
        for page in (main, *years):
            found = self.look(page)
            self.assertNotIn("javascript:", page)
            self.assertEqual(len(re.findall(r"<script", page)), 1 + page.count('type="application/json"'))
            self.assertNotIn("<img src=x", page)
            self.assertIn("&lt;script&gt;", page)
            self.assertLessEqual(found.tags & {"iframe", "object", "embed"}, set())


if __name__ == "__main__":
    unittest.main()
