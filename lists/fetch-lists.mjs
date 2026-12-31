// Reads public Letterboxd lists into data/<list name>.json. Needs Node 18+, no packages.
//
//   node fetch-lists.mjs                 fetch the lists that are due
//   node fetch-lists.mjs --only bfi      only lists whose name or path contains "bfi"
//   node fetch-lists.mjs --force         fetch even if not due
//   node fetch-lists.mjs --test          read one page, save nothing
//
// The lists are in lists.json. "everyDays" is a number of days, or "once" to fetch
// a list only when it has no saved file. Put "on": false on one to skip it.
//
// Films without a TMDB id are looked up on their own Letterboxd page after the lists.
// What was found is kept in ids.json, so each film is looked up only once.
//
// Exit codes: 0 all good, 1 something failed, 2 Letterboxd refused us (run stopped).

import { readFile, writeFile, rename, mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DATA = path.join(HERE, 'data');
const TMDB_MAP = 'https://raw.githubusercontent.com/Sternpaul/letterboxd-lists/master/src/scraper/movie_cache.json';
const HEADERS = { 'User-Agent': 'personal-list-reader/0.1', Accept: 'text/html' };
const MAX_PAGES = 60;
export const IDS = path.join(HERE, 'ids.json');
const MAX_LOOKUPS = 250; // film pages per run, the rest waits for the next run
const RECHECK_DAYS = 30; // when a film page had no TMDB id, look again after this

export class Refused extends Error {}
// "Top 100 Western" -> "top-100-western.json"
export const fileName = (name) =>
  `${name.toLowerCase().replace(/[',.$]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}.json`;

// Plain YYYY-MM-DD in Pakistan time.
export const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Karachi', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());

const sleep = (s) => new Promise((r) => setTimeout(r, s * 1000));

export async function readJson(file) {
  try {
    return JSON.parse(await readFile(file, 'utf8'));
  } catch (e) {
    if (e.code === 'ENOENT') return null;
    throw e;
  }
}

// Write to a temp file first, so a crash never leaves half a list behind.
export async function writeJson(file, value) {
  await writeFile(`${file}.tmp`, JSON.stringify(value, null, 2));
  await rename(`${file}.tmp`, file);
}

let lastRequest = 0;
export async function getPage(url, delay) {
  for (let attempt = 1; ; attempt++) {
    await sleep(Math.max(0, delay - (Date.now() - lastRequest) / 1000));
    lastRequest = Date.now();
    let problem;
    let wait = 30 * attempt;
    try {
      const res = await fetch(url, { headers: HEADERS, signal: AbortSignal.timeout(30_000) });
      // A refusal is an answer. Stop, do not try to get around it.
      if (res.status === 403 || res.headers.get('cf-mitigated')) throw new Refused(`refused (HTTP ${res.status}) at ${url}`);
      if (res.ok) return await res.text();
      problem = `HTTP ${res.status}`;
      if (res.status !== 429 && res.status < 500) throw Object.assign(new Error(`${problem} at ${url}`), { final: true, status: res.status });
      wait = Math.max(wait, Number(res.headers.get('retry-after')) || 0);
    } catch (e) {
      if (e instanceof Refused || e.final) throw e;
      problem ??= e.message;
    }
    if (attempt === 3 || wait > 600) throw new Error(`${problem} at ${url}, gave up after ${attempt} tries`);
    await sleep(wait);
  }
}

const NAMED = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
export const decode = (s) =>
  s.replace(/&(?:#x([0-9a-f]+)|#(\d+)|(\w+));/gi, (all, hex, dec, name) =>
    hex ? String.fromCodePoint(parseInt(hex, 16)) : dec ? String.fromCodePoint(Number(dec)) : NAMED[name] ?? all);
export const attr = (tag, name) => {
  const m = tag.match(new RegExp(`\\s${name}="([^"]*)"`));
  return m ? decode(m[1]) : null;
};

// The sidebar of a cloned list shows five posters of the original list. Leave those out.
export const beforeSidebar = (html) => html.split(/<aside\b[^>]*class="sidebar/)[0];

export function parsePage(html) {
  const films = [];
  const main = beforeSidebar(html);
  for (const [tag] of main.matchAll(/<div\b[^>]*\sdata-item-slug="[^>]*>/g)) {
    const full = attr(tag, 'data-item-name') ?? '';
    const m = full.match(/^(.*) \((\d{4})\)$/);
    films.push({ slug: attr(tag, 'data-item-slug'), title: m ? m[1] : full, year: m ? Number(m[2]) : null });
  }
  const next = html.match(/<a class="next" href="([^"]+)"/);
  const total = html.match(/<meta name="description" content="A list of ([\d,]+) films?/);
  return { films, next: next ? decode(next[1]) : null, total: total ? Number(total[1].replaceAll(',', '')) : null };
}

// Letterboxd puts the TMDB id on the <body> tag of a film page. For TV entries that
// is often empty, and only the TMDB link on the page has it.
export function parseFilm(html) {
  const body = html.match(/<body\b[^>]*>/)?.[0] ?? '';
  if (attr(body, 'data-type') !== 'film') throw new Error('not a film page, the page layout may have changed');
  const link = html.match(/themoviedb\.org\/(movie|tv)\/([1-9]\d*)/);
  const id = Number(attr(body, 'data-tmdb-id')) || Number(link?.[2]);
  if (!id) return {};
  const type = Number(attr(body, 'data-tmdb-id')) ? attr(body, 'data-tmdb-type') : link[1];
  return type === 'tv' ? { tmdb_tv_id: id } : { tmdb_id: id };
}

export const daysSince = (date) => (Date.parse(today()) - Date.parse(date)) / 86_400_000;
export const hasId = (film) => Boolean(film.tmdb_id || film.tmdb_tv_id);

// Look up films that still have no id, then put every id we know into the saved lists.
// Returns true if a lookup failed. Throws Refused if Letterboxd refuses.
async function fillIds(files, ids, delay) {
  const saved = [];
  for (const file of new Set(files)) {
    const list = await readJson(file);
    if (list) saved.push({ file, list });
  }
  const missing = new Set(saved.flatMap(({ list }) => list.films.filter((f) => !hasId(f)).map((f) => f.slug)));
  const todo = [...missing].filter((slug) => !ids[slug] || (!hasId(ids[slug]) && daysSince(ids[slug].checked) >= RECHECK_DAYS));
  const now = todo.slice(0, MAX_LOOKUPS);
  if (now.length) console.log(`Looking up ${now.length} films without a TMDB id`);

  let found = 0;
  let none = 0;
  let failed = 0;
  let inARow = 0;
  try {
    for (const [i, slug] of now.entries()) {
      try {
        ids[slug] = { ...parseFilm(await getPage(`https://letterboxd.com/film/${slug}/`, delay)), checked: today() };
        if (hasId(ids[slug])) found++;
        else none++;
        inARow = 0;
      } catch (e) {
        if (e instanceof Refused) throw e;
        failed++;
        console.error(`FAIL  id of ${slug}: ${e.message}`);
        if (++inARow === 5) {
          console.error('FAIL  5 id lookups in a row failed, leaving the rest for the next run');
          break;
        }
      }
      if (i % 20 === 19) await writeJson(IDS, ids);
    }
  } finally {
    // Also when refused halfway: keep what we have.
    if (now.length) await writeJson(IDS, ids);
    for (const { file, list } of saved) {
      let changed = false;
      for (const film of list.films) {
        const known = ids[film.slug];
        if (hasId(film) || !known || !hasId(known)) continue;
        if (known.tmdb_id) film.tmdb_id = known.tmdb_id;
        else film.tmdb_tv_id = known.tmdb_tv_id;
        changed = true;
      }
      if (changed) await writeJson(file, list);
    }
  }
  if (now.length) console.log(`ids   ${found} found, ${none} have none on Letterboxd, ${failed} failed, ${todo.length - found - none} left for the next run`);
  return failed > 0;
}

async function fetchList(list, delay) {
  const films = new Map();
  let total = null;
  let next = list.link;
  for (let page = 1; next; page++) {
    if (page > MAX_PAGES) throw new Error(`more than ${MAX_PAGES} pages`);
    const url = new URL(next, list.link);
    if (!url.href.startsWith(list.link)) throw new Error(`unexpected next page: ${url}`);
    const result = parsePage(await getPage(url.href, delay));
    if (!result.films.length) throw new Error(`no films on page ${page}, the page layout may have changed`);
    total ??= result.total;
    for (const film of result.films) films.set(film.slug, film);
    next = result.next;
  }
  return { films: [...films.values()], total };
}

// Say no to a list that looks incomplete, so the last good copy stays in place.
function check({ films, total }, old) {
  if (total !== null && films.length !== total) throw new Error(`got ${films.length} films but the page says ${total}`);
  if (old && films.length < old.films.length * 0.9) throw new Error(`shrank from ${old.films.length} to ${films.length} films`);
}

function isDue(list, old) {
  if (list.everyDays !== 'once' && !(list.everyDays >= 1)) throw new Error(`${list.name}: everyDays must be a number of days or "once"`);
  if (!old) return true;
  if (list.everyDays === 'once') return false;
  return daysSince(old.date) >= list.everyDays;
}

export async function loadTmdbMap() {
  try {
    const res = await fetch(TMDB_MAP, { signal: AbortSignal.timeout(60_000) });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    console.warn(`TMDB id map not available (${e.message}), keeping the ids we already have`);
    return {};
  }
}

async function main() {
  const args = process.argv.slice(2);
  const force = args.includes('--force');
  const onlyAt = args.indexOf('--only');
  const only = onlyAt < 0 ? null : args[onlyAt + 1]?.toLowerCase();
  if (onlyAt >= 0 && !only) throw new Error('--only needs a word to look for');

  const { delaySeconds, lists } = await readJson(path.join(HERE, 'lists.json'));

  if (args.includes('--test')) {
    const list = lists.find((l) => l.on !== false);
    if (!list) throw new Error('every list is off in lists.json');
    try {
      const { films } = parsePage(await getPage(list.link, delaySeconds));
      if (!films.length) throw new Error('page opened but no films found on it');
      console.log(`Test ok: ${films.length} films on the first page of ${list.name}`);
    } catch (e) {
      console.error(`Test failed: ${e.message}`);
      process.exitCode = e instanceof Refused ? 2 : 1;
    }
    return;
  }
  await mkdir(DATA, { recursive: true });

  const due = [];
  const files = [];
  for (const list of lists) {
    if (list.on === false) continue;
    if (only && !`${list.name} ${list.link}`.toLowerCase().includes(only)) continue;
    const file = path.join(DATA, fileName(list.name));
    files.push(file);
    const old = await readJson(file);
    if (isDue(list, old) || force) due.push({ list, file, old });
  }
  console.log(`--- ${new Date().toISOString()} ${due.length ? `${due.length} lists to fetch` : 'Nothing is due today.'}`);
  const ids = Object.assign(Object.create(null), await readJson(IDS));
  const tmdb = due.length ? await loadTmdbMap() : {};
  let failed = 0;
  for (const { list, file, old } of due) {
    try {
      const result = await fetchList(list, delaySeconds);
      check(result, old);
      const known = new Map(old?.films.map((f) => [f.slug, f]));
      const films = result.films.map((film, i) => {
        const hit = Object.hasOwn(tmdb, film.slug) ? tmdb[film.slug] : null;
        // ids.json first, so a correction made there always wins.
        const source = [ids[film.slug], hit && { tmdb_id: hit.id, tmdb_tv_id: hit.tmdb_tv_id }, known.get(film.slug)].find((x) => x && hasId(x));
        const out = { position: i + 1, title: film.title, year: film.year, slug: film.slug, tmdb_id: source?.tmdb_id || null };
        // TMDB files a few entries under TV, which is a separate number series.
        if (!out.tmdb_id && source?.tmdb_tv_id) out.tmdb_tv_id = source.tmdb_tv_id;
        return out;
      });
      await writeJson(file, { name: list.name, link: list.link, total: films.length, date: today(), films });
      console.log(`ok    ${list.name}: ${films.length} films`);
    } catch (e) {
      if (e instanceof Refused) {
        console.error(`STOP  ${list.name}: ${e.message}. Old copies kept.`);
        process.exitCode = 2;
        return;
      }
      failed++;
      console.error(`FAIL  ${list.name}: ${e.message}. ${old ? 'Old copy kept.' : 'No old copy.'}`);
    }
  }
  try {
    if (await fillIds(files, ids, delaySeconds)) failed++;
  } catch (e) {
    if (!(e instanceof Refused)) throw e;
    console.error(`STOP  ${e.message}. Ids found so far are saved.`);
    process.exitCode = 2;
    return;
  }
  if (failed) process.exitCode = 1;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await main();
