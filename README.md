# Sherboxd

A personal film stats site: one page for all your time on Letterboxd, and one page for every year. It is made from your own export and your public diary feed, and keeps itself up to date.

Live: [boxd.sherz.dev](https://boxd.sherz.dev)

It is a hobby project for one person and is not connected to Letterboxd.

## What you get

- **All time:** top films per decade and year, films by release year, best decades, genres, countries, languages, themes, list progress, collections, most watched, cast, directors, crew, studios, a world map, and how complete you are with each director
- **Every year:** the same, plus weeks and weekdays, a viewing heatmap, milestones, highs and lows, and films you have yet to see
- **A private page:** see if anything is wrong, when every job ran and runs next, start a job, upload a new export, correct a film, change to another dataset

The pages are plain files. There is no database behind them and no tracking.

## What you need

- A small Linux server with Python 3.11 or newer and cron. No other packages are needed
- A web server that serves one folder. PHP 8.1 or newer is needed for the private page only
- A free [TMDB API key](https://www.themoviedb.org/settings/api)
- Your Letterboxd export (on Letterboxd: Settings, Data, Export your data)
- Only for the scripts that make your list files: Node 18 or newer

## Set up

1. Put this code on the server and change `config.json`: your username, name, address, time zone and folders. Settings that should not go to GitHub can go into `config.local.json`, which has the same layout.
2. Save your key in the file named under `folders.key`, as one line: `TMDB_API_KEY=...`
3. Put your export zip into the data folder. Keep its name, the date in it is used.
4. Run `python3 install.py`

The setup checks everything first, asks for a password for the private page, fills the pages and adds three lines to cron. You can run it again at any time.

## How it stays up to date

| When | What |
|---|---|
| Every 2 hours | Reads your public diary feed (the ten newest entries) and updates the pages when something is new |
| Twice a day | Also reads your list files, refreshes film details, looks for new averages, makes a backup |
| Every minute | Looks for an upload or a pressed button on the private page |

The feed cannot tell everything. Upload a new export now and then if you mark films as watched without logging them, or change old entries. An export is always the truth for everything before its date.

New versions of the dataset with the averages are found automatically. If it is ever continued on another page or by another author, paste the address of the new Hugging Face dataset on the private page. It needs one parquet file with at least the name, year, Letterboxd address and average of each film. Sherboxd compares it with your films before it uses it, and keeps the old one so you can go back.

The private page shows the last and the next run of the first two jobs, each with a button that starts it once more. Other jobs in your cron, like the ones that make your list files, are shown too. Describe them under `other_jobs` in `config.json` (a part of the command, then a name and a short text), and they get a button as well. It starts exactly the line that is in cron. When such a job is done, a full update follows.

If something fails, the old pages stay online and the private page says what is wrong. It also says so when nothing has run for 15 minutes, because then cron itself has stopped.

## Your lists (optional)

Top Films, Featured Lists and List Progress need files with your lists. The scripts in [`lists/`](lists/README.md) make them on their own schedule, but you can also make them in another way. The site itself only reads the files.

**Before you use the scripts:** they read public Letterboxd pages, and [Letterboxd's terms](https://letterboxd.com/terms) do not allow programs to do that without permission. Whether you use them is your own decision. Without list files everything else works, only these sections stay empty.

The files are JSON, in the folder named under `folders.lists`:

```json
{
  "name": "Best Watches of 2025",
  "link": "https://letterboxd.com/you/list/best-watches-of-2025/",
  "tags": ["top2025"],
  "ranked": true,
  "created": "2025-12-30",
  "total": 1,
  "films": [{"position": 1, "title": "Harakiri", "year": 1962, "slug": "harakiri", "tmdb_id": 14537}]
}
```

- `my-lists/*.json`: your own lists. Their tags decide where they show up
- `data/*.json`: lists for the rings in List Progress, named in `config.json` under `rings`
- `profile/watchlist.json`: your watchlist, newest first

| Tag | Where the list shows up |
|---|---|
| `topstats` | Top Films, All time |
| `top1990s`, `top2025` | Top Films, a decade or a year |
| `allstats` | Featured Lists on the main page |
| `yir2025` | Featured Lists on the page of that year |
| `liststats` | List Progress, Nominated |

A file is ignored when `total` is not the number of films in it. The last good copy stays in use.

## Commands

```
python3 sherboxd.py status      how things are
python3 sherboxd.py refresh     update everything now
python3 sherboxd.py zip FILE    use this export
python3 sherboxd.py password    change the password of the private page
python3 sherboxd.py schedule    put the jobs into cron again, other lines stay
python3 install.py --remove     take the schedule out of cron
```

What happened is in `log.txt` in the data folder.

## How long things are kept

TMDB allows keeping its data and pictures for six months. Sherboxd fetches them again after five, and throws away old ones that no page uses.

## What stays private

Your key, the export and the backups are kept outside this folder and outside the website. The code for the password is in a folder that visitors cannot open. Comments, bio, e-mail address, review texts and deleted entries in the export are never read into Sherboxd. To put a picture of yourself on the pages, save it as `avatar.jpg` or `avatar.png` in the data folder.

Search engines are asked to stay away. Change `show_in_search_engines` if you want to be found.

## Tests

```
python3 -m unittest discover -s tests
```

## Thanks

Film details and pictures come from [TMDB](https://www.themoviedb.org). This product uses the TMDB API but is not endorsed or certified by TMDB. Averages, themes and nanogenres come from [Letterboxd 140M Movies Ratings 2026](https://huggingface.co/datasets/titouann/letterboxd-140M-movies-ratings-2026) by Titouan Mokrani (CC BY-NC 4.0, so for non-commercial use only). Neither is part of this repository. Fonts, icons and the map: see [CREDITS.md](CREDITS.md).

Sherboxd itself is under the [MIT license](LICENSE).
