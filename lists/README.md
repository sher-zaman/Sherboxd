# The list scripts

They make the list files for Sherboxd: 20 public Letterboxd lists for the rings in List Progress, and your own watchlist and lists. Each one is saved as a JSON file.

**Please read first:** the scripts read public Letterboxd pages, and [Letterboxd's terms](https://letterboxd.com/terms) do not allow programs to do that without permission. Whether you use them is your own decision. Sherboxd also works without them.

| How often | Lists |
|---|---|
| Every day (10) | Letterboxd Top 500, IMDb Top 250, $1 Billion Club, Top 250 Women-Directed, Black-Directed, Most Fans, Documentaries, Animation and Horror, Top 100 Western |
| Every 30 days (7) | Oscar Best Picture Winners, Cannes Palme d'Or Winners, Sight and Sound, 1,001 Movies 2026, both They Shoot Pictures lists, Edgar Wright's 1,000 Favorites |
| Once (3) | AFI 100 Years 100 Movies, BFI 100 Essential Thrillers, Roger Ebert's Great Movies |

| File | What it does |
|---|---|
| `fetch-lists.mjs` | Downloads the lists |
| `lists.json` | The 20 lists, how often each is fetched, and the wait between pages |
| `ids.json` | TMDB ids found on film pages, so each film is looked up only once |
| `fetch-profile.mjs` | Your own watchlist and lists, see `PROFILE.md` |
| `setup-cron.sh` | Adds the cron jobs on Debian |
| `data/` | The 20 lists, one JSON file each |
| `my-lists/` | Your own lists, one JSON file each |
| `profile/` | Your watchlist |

The last three folders, `ids.json` and the logs are made by the scripts and never go to GitHub.

## Set up on Debian

1. Install what is needed (as root): `apt update && apt install -y nodejs cron`
2. Put your username into `lists.json`, and choose your lists there. The rings are named after the files in `data/`, see `rings` in Sherboxd's `config.json`
3. Put the place of this folder into `config.json`, under `folders.lists`
4. In the Sherboxd folder, run: `bash lists/setup-cron.sh`

If the scripts already run from another folder on this server, leave them there and skip step 4. Running it here would move the jobs to this folder, which has no files yet.

The script first opens a few pages to see if Letterboxd answers from that server, then adds two cron jobs. Your other cron jobs are left alone, and it is safe to run again.

| Job | When (server time) | Log |
|---|---|---|
| The 20 lists, only those that are due | Every day at 06:00 | `fetch.log` |
| Your watchlist and lists | 06:30 and 18:30 | `profile.log` |

They never run at the same time, one waits for the other. For other times, for example:

```
PROFILE_SCHEDULE="0 3,15 * * *" bash lists/setup-cron.sh
```

The other one is called `LISTS_SCHEDULE`.

If you move the folder, run the script again. To remove the jobs: `bash lists/setup-cron.sh --remove`

In a container, cron may not start again after a restart. If lists stop updating, run `service cron start` as root.

## Check on it

```
crontab -l                 # are the jobs there
tail -25 lists/fetch.log   # what the last run did
```

## Run it by hand

```
node lists/fetch-lists.mjs                          # lists that are due
node lists/fetch-lists.mjs --only horror --force    # matching lists, even if not due
node lists/fetch-lists.mjs --test                   # read one page, save nothing
```

## Change the lists (`lists.json`)

```json
{ "on": true, "everyDays": 1, "name": "Top 100 Western", "link": "https://letterboxd.com/official/list/top-100-western-films/" }
```

`everyDays` is a number of days, or `"once"`. A "once" list is fetched only when it has no file in `data/`. To refresh one, use `--force` or delete its file.

To add a list, add a line. To pause one, set `"on": false`. The link must end with a slash. The file is named after `name`, here `data/top-100-western.json`.

## File format

```json
{
  "name": "Top 100 Western",
  "link": "https://letterboxd.com/official/list/top-100-western-films/",
  "total": 100,
  "date": "2026-12-30",
  "films": [
    {
      "position": 1,
      "title": "The Good, the Bad and the Ugly",
      "year": 1966,
      "slug": "the-good-the-bad-and-the-ugly",
      "tmdb_id": 429
    }
  ]
}
```

- `date` is the day in Pakistan time.
- `total` was checked against the number Letterboxd shows on the page.
- `slug` is always there. `tmdb_id` is there for nearly all films.
- Entries that TMDB files under TV have `tmdb_id: null` and a `tmdb_tv_id` instead. It is a different number series, so never compare it with a film id.

## TMDB ids

1. Most ids come from a file in https://github.com/Sternpaul/letterboxd-lists.
2. Films it does not know are looked up on their own Letterboxd page, right after the lists. This happens by itself, also for new films.
3. What was found is kept in `ids.json`. A film without any id on Letterboxd is checked again after 30 days.

At most 250 films are looked up per run, the rest waits for the next day. To correct a wrong id, put the right one in `ids.json` and fetch that list again with `--force`. What is in `ids.json` always wins, so your corrections stay:

```json
"suspense-1913": { "tmdb_id": 105408, "checked": "2026-12-30" }
```

Do not delete `ids.json`, or the films are looked up again.

## When something goes wrong

The last good copy always stays in place, and the list is tried again the next day, also the 30 day ones.

| Message | Meaning | What to do |
|---|---|---|
| `FAIL ... the page says` | Some films were missing | Nothing |
| `FAIL ... shrank` | More than 10% fewer films than before | If the list really got shorter, delete its data file and run again |
| `FAIL ... layout may have changed` | Letterboxd changed its HTML | `parsePage` in `fetch-lists.mjs` needs an update |
| `FAIL ... HTTP 404` | The list moved or was deleted | Fix `link` in `lists.json` |
| `FAIL ... id of <film>` | That film page did not open | Nothing, it tries again on the next run |
| `STOP ... refused` or `Test failed: refused` | Letterboxd blocks that server | Run it on your PC and upload `data/` to the server |
