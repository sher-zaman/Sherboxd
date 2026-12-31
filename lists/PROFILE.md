# Watchlist and your own lists

Every 12 hours (06:30 and 18:30 server time), `fetch-profile.mjs` updates:

| File | Holds |
|---|---|
| `profile/watchlist.json` | total, date, and `films`, newest first: slug, title, year, tmdb_id |
| `my-lists/<list>.json` | name, link, tags, ranked, created, updated, total, date, and `films`: position, slug, title, year, tmdb_id |

The username is set in `lists.json`. Diary entries, ratings, likes and reviews are not collected here, Sherboxd reads those from the RSS feed and your export.

Good to know:

- Each run opens the feed once, only to notice new lists and films that left the watchlist because you logged them. Nothing else from it is saved.
- Only public lists are here. A list you delete or make private loses its file.
- `tmdb_id: null` with a `tmdb_tv_id` means TMDB files it under TV. That is a different number series.
- Missing TMDB ids are looked up on film pages, at most 250 per run.
- `profile-state.json` and `ids.json` are the script's memory. Do not delete them.

## By hand

```
node lists/fetch-profile.mjs --test    # which pages are open from this server
node lists/fetch-profile.mjs           # update now
tail -30 lists/profile.log             # what the last runs did
```

## Messages

The old file always stays when something goes wrong.

| Message | Meaning |
|---|---|
| `STOP ... refused` | Letterboxd blocks that kind of page from this server. That part is skipped |
| `FAIL ... got X films but the page says Y` | Incomplete, tried again on the next run |
| `FAIL ... layout may have changed` | Letterboxd changed its pages, the script needs an update |
