// Keeps a copy of one member's public watchlist (profile/watchlist.json) and that
// member's own public lists (my-lists/). Needs Node 18+.
//
//   node fetch-profile.mjs                 watchlist, lists and missing TMDB ids
//   node fetch-profile.mjs --lookups 2000  same, but open up to 2000 film pages (normally 250)
//   node fetch-profile.mjs --test          open one page of each kind, save nothing
//
// Only pages that Letterboxd serves to a plain request are used. When it refuses one
// kind of page, that part is skipped and the old file stays.
// Exit codes: 0 all good, 1 something failed, 2 Letterboxd refused a page.

import { mkdir, readdir, rm } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { Refused, IDS, attr, beforeSidebar, daysSince, decode, getPage, hasId, loadTmdbMap, parseFilm, parsePage, readJson, today, writeJson } from './fetch-lists.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.join(HERE, 'profile');
const WATCHLIST = path.join(OUT, 'watchlist.json');
const LISTS = path.join(HERE, 'my-lists');
const STATE = path.join(HERE, 'profile-state.json');
const SITE = 'https://letterboxd.com';
const MAX_LOOKUPS = 250; // film pages per run
const RECHECK_DAYS = 30; // films that had no TMDB id
const FULL_WATCHLIST_DAYS = 7;

const ogUrl = (html) => attr(html.match(/<meta property="og:url"[^>]*>/)?.[0] ?? '', 'content');

// The feed is only used to notice new lists, and films that left the watchlist because
// they were logged. The page with all lists is blocked for scripts.
export function parseFeed(xml) {
  if (!xml.includes('<rss')) throw new Error('this is not the feed');
  const links = [...xml.matchAll(/<link>([^<]+)<\/link>/g)].map((m) => decode(m[1]).trim());
  return {
    lists: [...new Set(links.filter((l) => /^https:\/\/letterboxd\.com\/[^/]+\/list\/[^/]+\/$/.test(l)))],
    films: [...new Set(links.map((l) => l.match(/\/film\/([^/]+)\//)?.[1]).filter(Boolean))],
  };
}

export function parseList(html, user) {
  const short = html.match(/data-list-boxdit-url="(https:\/\/boxd\.it\/\w+)"/)?.[1];
  const link = ogUrl(html);
  if (!short || !link?.startsWith(`${SITE}/${user}/list/`)) throw new Error('not one of your list pages, or the page layout may have changed');
  const time = (cls) => html.match(new RegExp(`<span class="${cls}[^"]*">\\s*\\w+\\s*<time datetime="([^"]+)"`))?.[1] ?? null;
  const tags = [...html.matchAll(new RegExp(`<a href="/${user}/tag/[^"]+/lists/"[^>]*>([^<]*)</a>`, 'g'))].map((m) => decode(m[1]).trim());
  return {
    short,
    name: attr(html.match(/<meta property="og:title"[^>]*>/)?.[0] ?? '', 'content'),
    link,
    tags: [...new Set(tags)],
    ranked: beforeSidebar(html).includes('class="list-number"'),
    created: time('published'),
    updated: time('updated') ?? time('published'),
  };
}

class Profile {
  problems = 0;
  refused = false;
  feed = { lists: [], films: [] };
  tmdb = {};

  async load() {
    const config = await readJson(path.join(HERE, 'lists.json'));
    this.user = config.username;
    this.delay = config.delaySeconds;
    if (!this.user) throw new Error('"username" is missing in lists.json');
    await mkdir(OUT, { recursive: true });
    await mkdir(LISTS, { recursive: true });
    this.state = { lists: {}, newLists: [], watchlistFull: null, ...(await readJson(STATE)) };
    this.ids = Object.assign(Object.create(null), await readJson(IDS));
    this.watchlist = (await readJson(WATCHLIST))?.films ?? [];
    return this;
  }

  page(url) {
    return getPage(url, this.delay);
  }

  // One part of the job. A problem here must not stop the other parts.
  async part(name, work) {
    try {
      await work();
    } catch (e) {
      if (e instanceof Refused) this.refused = true;
      else if (!e.status && e.name !== 'Error') throw e; // a bug, not a page problem
      this.problems++;
      console.error(`${e instanceof Refused ? 'STOP' : 'FAIL'}  ${name}: ${e.message}. What we had is kept.`);
    }
  }

  // tmdb_id, plus tmdb_tv_id for the few TV entries. ids.json always wins.
  withIds({ slug, title, year, tmdb_id, tmdb_tv_id }) {
    const hit = Object.hasOwn(this.tmdb, slug) ? this.tmdb[slug] : null;
    const source = [this.ids[slug], hit && { tmdb_id: hit.id, tmdb_tv_id: hit.tmdb_tv_id }, { tmdb_id, tmdb_tv_id }].find((x) => x && hasId(x));
    const film = { slug, title, year, tmdb_id: source?.tmdb_id || null };
    if (!film.tmdb_id && source?.tmdb_tv_id) film.tmdb_tv_id = source.tmdb_tv_id;
    return film;
  }

  async readFeed() {
    this.feed = parseFeed(await this.page(`${SITE}/${this.user}/rss/`));
    this.state.newLists = [...new Set([...this.state.newLists, ...this.feed.lists])];
  }

  async readWatchlist() {
    const first = await this.page(`${SITE}/${this.user}/watchlist/`);
    const count = first.match(/js-watchlist-count[^>]*>\s*([\d,]+)/)?.[1];
    if (!count) throw new Error('no film count on the page, the page layout may have changed');
    const total = Number(count.replaceAll(',', ''));
    const old = new Map(this.watchlist.map((f) => [f.slug, f]));

    const read = async (everything) => {
      const found = new Map();
      let html = first;
      for (let page = 1; ; page++) {
        const { films, next } = parsePage(html);
        if (!films.length && total) throw new Error(`no films on page ${page}`);
        for (const f of films) found.set(f.slug, f);
        if (!next || (!everything && films.every((f) => old.has(f.slug)))) return found;
        if (page >= 500 || !next.startsWith(`/${this.user}/watchlist/`)) throw new Error(`unexpected next page ${next}`);
        html = await this.page(SITE + next);
      }
    };

    // Newest films come first, so usually a page or two is enough. Films that were just
    // logged have left the watchlist. The count shows whether that adds up.
    let how = 'quick';
    let rows = null;
    if (old.size && this.state.watchlistFull && daysSince(this.state.watchlistFull) < FULL_WATCHLIST_DAYS) {
      const recent = await read(false);
      rows = new Map([...recent, ...[...old].filter(([slug]) => !recent.has(slug))]);
      if (rows.size !== total) for (const slug of this.feed.films) if (!recent.has(slug)) rows.delete(slug);
    }
    if (rows?.size !== total) {
      how = 'full';
      rows = await read(true);
      if (rows.size !== total) throw new Error(`got ${rows.size} films but the page says ${total}`);
      this.state.watchlistFull = today();
    }
    const added = [...rows.keys()].filter((slug) => !old.has(slug)).length;
    const removed = [...old.keys()].filter((slug) => !rows.has(slug)).length;
    this.watchlist = [...rows.values()].map((f) => ({ ...old.get(f.slug), ...f }));
    await this.saveWatchlist();
    console.log(`ok    watchlist: ${total} films (${how} check, ${added} new, ${removed} gone)`);
  }

  async saveWatchlist() {
    this.watchlist = this.watchlist.map((f) => this.withIds(f));
    await writeJson(WATCHLIST, { total: this.watchlist.length, date: today(), films: this.watchlist });
  }

  async readLists() {
    const known = new Set(Object.values(this.state.lists).map((l) => l.link).filter(Boolean));
    const todo = [...Object.keys(this.state.lists), ...this.state.newLists.filter((link) => !known.has(link))];
    const again = [];
    let changed = 0;
    let gone = 0;
    let failed = 0;
    for (const link of todo) {
      const was = this.state.lists[link];
      try {
        const html = await this.page(link);
        const { short, ...info } = parseList(html, this.user);
        const file = `${info.link.split('/').filter(Boolean).at(-1)}.json`;
        const old = was?.file ? await readJson(path.join(LISTS, was.file)) : null;
        let { films, next, total } = parsePage(html);
        if (old && old.updated === info.updated && old.total === (total ?? films.length)) {
          films = old.films;
        } else {
          for (let page = 2; next; page++) {
            if (page > 100 || !next.startsWith(new URL(info.link).pathname)) throw new Error(`unexpected next page ${next}`);
            const more = parsePage(await this.page(SITE + next));
            if (!more.films.length) throw new Error(`no films on page ${page}`);
            films.push(...more.films);
            next = more.next;
          }
          if (total !== null && films.length !== total) throw new Error(`got ${films.length} films but the page says ${total}`);
          changed++;
        }
        await writeJson(path.join(LISTS, file), {
          ...info,
          total: films.length,
          date: today(),
          films: films.map((f, i) => ({ position: i + 1, ...this.withIds(f) })),
        });
        if (was?.file && was.file !== file) await rm(path.join(LISTS, was.file), { force: true });
        this.state.lists[short] = { link: info.link, file };
      } catch (e) {
        if (e instanceof Refused || (!e.status && e.name !== 'Error')) throw e;
        if (e.status === 404) {
          // Deleted, or private.
          gone++;
          if (was?.file) await rm(path.join(LISTS, was.file), { force: true });
          if (was) this.state.lists[link] = { link: was.link ?? null, file: null };
          continue;
        }
        failed++;
        if (!was) again.push(link);
        console.error(`FAIL  list ${was?.link ?? link}: ${e.message}. Old copy kept.`);
      }
    }
    this.state.newLists = again; // tried again next time
    this.problems += failed;
    console.log(`ok    lists: ${Object.values(this.state.lists).filter((l) => l.file).length} public, ${changed} new or changed, ${gone} private or deleted, ${failed} failed`);
  }

  // Open the film pages of watchlist and list films that have no TMDB id yet.
  async lookUp(max) {
    const films = [...this.watchlist];
    for (const file of (await readdir(LISTS)).filter((f) => f.endsWith('.json'))) films.push(...(await readJson(path.join(LISTS, file))).films);
    const missing = new Set(films.map((f) => this.withIds(f)).filter((f) => !hasId(f)).map((f) => f.slug));
    const queue = [...missing].filter((slug) => !this.ids[slug] || daysSince(this.ids[slug].checked) >= RECHECK_DAYS);
    const now = queue.slice(0, max);
    if (now.length) console.log(`Opening ${now.length} film pages for TMDB ids, ${queue.length - now.length} left for the next run`);
    let done = 0;
    let inARow = 0;
    for (const slug of now) {
      try {
        this.ids[slug] = { ...parseFilm(await this.page(`${SITE}/film/${slug}/`)), checked: today() };
        inARow = 0;
        if (++done % 25 === 0) await writeJson(IDS, this.ids);
      } catch (e) {
        if (e instanceof Refused || (!e.status && e.name !== 'Error')) throw e;
        this.problems++;
        console.error(`FAIL  film ${slug}: ${e.message}`);
        if (++inARow === 5) throw new Error('5 film pages in a row failed, the rest waits for the next run');
      }
    }
    if (now.length) console.log(`ok    films: ${done} pages read`);
  }

  async applyIds() {
    await writeJson(IDS, this.ids);
    if (this.watchlist.length) await this.saveWatchlist();
    for (const { file } of Object.values(this.state.lists)) {
      const list = file && (await readJson(path.join(LISTS, file)));
      if (!list) continue;
      const films = list.films.map((f) => ({ position: f.position, ...this.withIds(f) }));
      if (JSON.stringify(films) !== JSON.stringify(list.films)) await writeJson(path.join(LISTS, file), { ...list, films });
    }
  }

  async run(max) {
    console.log(`--- ${new Date().toISOString()} watchlist and lists`);
    this.tmdb = await loadTmdbMap();
    await this.part('feed', () => this.readFeed());
    await this.part('watchlist', () => this.readWatchlist());
    await this.part('lists', () => this.readLists());
    await writeJson(STATE, this.state);
    await this.part('film pages', () => this.lookUp(max));
    await this.applyIds();
  }

  async test() {
    let list = null;
    const tries = [
      ['feed', async () => { list = parseFeed(await this.page(`${SITE}/${this.user}/rss/`)).lists[0]; return 'yes'; }],
      ['watchlist', async () => `${parsePage(await this.page(`${SITE}/${this.user}/watchlist/`)).films.length} films on the first page`],
      ['one of your lists', async () => {
        list ??= Object.values(this.state.lists).find((l) => l.file)?.link;
        return list ? parseList(await this.page(list), this.user).name : 'none known yet';
      }],
    ];
    for (const [name, work] of tries) {
      try {
        console.log(`open     ${name}: ${await work()}`);
      } catch (e) {
        if (e instanceof Refused) this.refused = true;
        else this.problems++;
        console.log(`${e instanceof Refused ? 'BLOCKED' : 'FAILED '}  ${name}: ${e.message}`);
      }
    }
  }
}

async function main() {
  const args = process.argv.slice(2);
  const unknown = args.find((a) => a.startsWith('--') && !['--test', '--lookups'].includes(a));
  if (unknown) throw new Error(`${unknown} is not an option here`);
  const max = args.includes('--lookups') ? Number(args[args.indexOf('--lookups') + 1]) : MAX_LOOKUPS;
  if (!(max >= 0)) throw new Error('--lookups needs a number');
  const me = await new Profile().load();
  await (args.includes('--test') ? me.test() : me.run(max));
  if (me.refused) process.exitCode = 2;
  else if (me.problems) process.exitCode = 1;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await main();
