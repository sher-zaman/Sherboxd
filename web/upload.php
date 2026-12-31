<?php
// Sherboxd: the private page. See how things are, start a job, upload a new Letterboxd export, correct a film.
// This file holds no secrets. The password code, the status and the inbox are in a folder outside the website.
declare(strict_types=1);

const PRIVATE_FOLDER = __DIR__ . '/__PRIVATE__';
const MAX_ZIP = 60 * 1024 * 1024;
const MAX_PART = 900 * 1024;
const TRIES = 10;
const TRIES_TIME = 900;

ini_set('display_errors', '0');
header('Cache-Control: no-store');
header('X-Robots-Tag: noindex, nofollow');
header('X-Content-Type-Options: nosniff');
header('X-Frame-Options: DENY');
header('Referrer-Policy: same-origin');
header("Content-Security-Policy: default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'");

function e(mixed $text): string { return htmlspecialchars((string) $text, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8'); }

/** One plain text value from a form or an address. Anything else counts as empty. */
function given(array $from, string $key): string { return is_string($from[$key] ?? null) ? $from[$key] : ''; }

function read_json(string $name): array
{
    $text = @file_get_contents(PRIVATE_FOLDER . '/' . $name);
    $data = $text === false ? null : json_decode($text, true);
    return is_array($data) ? $data : [];
}

function write_file(string $name, string $body): bool
{
    $target = PRIVATE_FOLDER . '/' . $name;
    $part = $target . '.' . bin2hex(random_bytes(4)) . '.new';
    if (@file_put_contents($part, $body) !== strlen($body)) { @unlink($part); return false; }
    @chmod($part, 0660);
    return @rename($part, $target);
}

function answer(int $code, array $data): never
{
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
    exit;
}

function day(?string $time): string
{
    $found = $time ? date_create_immutable($time) : false;
    return $found ? $found->format('j F Y, H:i') : 'not yet';
}

/** The same, but shorter when it is close: today, 15:10. */
function moment(?string $time): string
{
    $found = $time ? date_create_immutable($time) : false;
    if (!$found) { return ''; }
    $now = (new DateTimeImmutable())->setTimezone($found->getTimezone());
    $near = [$now->modify('-1 day')->format('Y-m-d') => 'yesterday', $now->format('Y-m-d') => 'today', $now->modify('+1 day')->format('Y-m-d') => 'tomorrow'];
    return ($near[$found->format('Y-m-d')] ?? $found->format('j F')) . ', ' . $found->format('H:i');
}

/** The jobs that can be started here. */
function buttons(array $jobs): array
{
    return array_column(array_filter($jobs['jobs'] ?? [], fn ($j) => !empty($j['button'])), 'id');
}

function took(int $seconds): string { return $seconds === 1 ? '1 second' : ($seconds < 100 ? "$seconds seconds" : round($seconds / 60) . ' minutes'); }

$ready = is_dir(PRIVATE_FOLDER) && is_writable(PRIVATE_FOLDER . '/inbox');
$login = read_json('login.json');
$sessions = PRIVATE_FOLDER . '/sessions';
if ($ready && !is_dir($sessions)) { @mkdir($sessions, 0700); }
if (is_dir($sessions) && is_writable($sessions)) { session_save_path($sessions); }
ini_set('session.gc_maxlifetime', '7200');
ini_set('session.use_strict_mode', '1');
ini_set('session.gc_probability', '1');
ini_set('session.gc_divisor', '20');
session_name('sherboxd');
session_set_cookie_params(['lifetime' => 0, 'path' => '__PATH__', 'secure' => __SECURE__, 'httponly' => true, 'samesite' => 'Lax']);
session_start();
$_SESSION['token'] ??= bin2hex(random_bytes(24));
$token = $_SESSION['token'];
// A new password ends all old sessions.
$inside = isset($_SESSION['login'], $login['code']) && hash_equals((string) $login['code'], (string) $_SESSION['login']);
$do = given($_GET, 'do');
$message = '';

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $sent = given($_SERVER, 'HTTP_X_TOKEN') ?: given($_POST, 'token');
    if (!hash_equals($token, $sent)) {
        if ($do === 'part') { answer(403, ['error' => 'This page was open for too long. Reload it and try again.']); }
        $message = 'This page was open for too long. Please try again.';
    } elseif ($do === 'login' && isset($login['code'], $login['salt'], $login['rounds'])) {
        // One try at a time, so nobody can get around the limit with many requests at once.
        $lock = @fopen(PRIVATE_FOLDER . '/tries.lock', 'c');
        if ($lock) { flock($lock, LOCK_EX); }
        $tries = array_values(array_filter(read_json('tries.json'), fn ($t) => is_int($t) && $t > time() - TRIES_TIME));
        $good = false;
        if (count($tries) >= TRIES) {
            $message = 'Too many wrong tries. Wait 15 minutes.';
        } else {
            $code = hash_pbkdf2('sha256', given($_POST, 'password'), (string) hex2bin((string) $login['salt']), (int) $login['rounds'], 64);
            $good = hash_equals((string) $login['code'], $code);
            $message = $good ? '' : 'That password is not right.';
            write_file('tries.json', (string) json_encode($good ? [] : [...$tries, time()]));
        }
        if ($lock) { flock($lock, LOCK_UN); fclose($lock); }
        if ($good) {
            session_regenerate_id(true);
            $_SESSION['login'] = $login['code'];
            header('Location: ./', true, 303);
            exit;
        }
        sleep(1);
    } elseif (!$inside) {
        if ($do === 'part') { answer(403, ['error' => 'You are signed out. Reload the page.']); }
        $message = 'Please sign in first.';
    } elseif ($do === 'logout') {
        $_SESSION = [];
        session_destroy();
        header('Location: ./', true, 303);
        exit;
    } elseif ($do === 'part') {
        // The zip comes in small parts, so no size limit of the web server gets in the way.
        $total = (int) ($_SERVER['HTTP_X_TOTAL'] ?? 0);
        $offset = (int) ($_SERVER['HTTP_X_OFFSET'] ?? -1);
        $name = preg_replace('/[^A-Za-z0-9._ -]/', '', basename(rawurldecode(given($_SERVER, 'HTTP_X_NAME'))));
        $body = (string) file_get_contents('php://input', false, null, 0, MAX_PART + 1);
        $size = strlen($body);
        if ($total < 100 || $total > MAX_ZIP || $size < 1 || $size > MAX_PART || $offset < 0 || $offset + $size > $total) {
            answer(400, ['error' => 'This file is too big or empty.']);
        }
        if ($offset === 0 && !str_starts_with($body, "PK\x03\x04")) { answer(400, ['error' => 'This is not a zip file.']); }
        $_SESSION['part'] ??= bin2hex(random_bytes(8));
        $part = PRIVATE_FOLDER . '/inbox/' . $_SESSION['part'] . '.part';
        if ($offset === 0) { @unlink($part); }
        clearstatcache();
        if ((is_file($part) ? filesize($part) : 0) !== $offset) { answer(409, ['error' => 'The upload was interrupted. Please start again.']); }
        if (@file_put_contents($part, $body, FILE_APPEND | LOCK_EX) !== $size) { answer(500, ['error' => 'The server could not save the file.']); }
        if ($offset + $size < $total) { answer(200, ['next' => $offset + $size]); }
        @chmod($part, 0660);
        @unlink(PRIVATE_FOLDER . '/inbox/export.json');
        if (!@rename($part, PRIVATE_FOLDER . '/inbox/export.zip') || !write_file('inbox/export.json', (string) json_encode(['name' => $name]))) {
            answer(500, ['error' => 'The server could not save the file.']);
        }
        unset($_SESSION['part']);
        answer(200, ['done' => true]);
    } elseif ($do === 'fix') {
        $film = given($_POST, 'film');
        $wish = ['film' => $film];
        $address = trim(given($_POST, 'address'));
        if (isset($_POST['ok'])) {
            $wish['ok'] = true;
        } elseif (preg_match('~^(?:https?://)?(?:www\.)?themoviedb\.org/(movie|tv)/(\d{1,9})~', $address, $found)) {
            $wish += ['kind' => $found[1], 'tmdb' => (int) $found[2]];
        } else {
            $wish = null;
            $message = 'That is not a TMDB address. It should look like https://www.themoviedb.org/movie/238';
        }
        if ($wish !== null) {
            $lock = @fopen(PRIVATE_FOLDER . '/inbox/fixes.lock', 'c');
            if ($lock) { flock($lock, LOCK_EX); }
            $all = array_values(array_filter(read_json('inbox/fixes.json'), fn ($w) => ($w['film'] ?? '') !== $film));
            $all[] = $wish;
            $saved = write_file('inbox/fixes.json', (string) json_encode($all, JSON_UNESCAPED_UNICODE));
            if ($lock) { flock($lock, LOCK_UN); fclose($lock); }
            $message = $saved ? 'Saved. The pages change within a few minutes.' : 'The server could not save this.';
        }
    } elseif ($do === 'run') {
        // The web app cannot start anything on the server itself. It leaves a note, the job of every minute does the rest.
        // It only leaves the name of a job that has a button. The command itself is never taken from here.
        $job = given($_POST, 'job');
        if (preg_match('/^[a-z0-9-]{1,80}$/', $job) && in_array($job, buttons(read_json('jobs.json')), true) && write_file("inbox/run-$job.json", '{}')) {
            header('Location: ./', true, 303);
            exit;
        }
        $message = 'The server could not save this.';
    } elseif ($do === 'dataset') {
        $address = trim(given($_POST, 'address'));
        $wish = null;
        if (isset($_POST['back'])) {
            $wish = ['back' => true];
        } elseif (preg_match('~^(?:https?://)?(?:www\.)?huggingface\.co/datasets/([A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95})/?(?:[/?#].*)?$~D', $address, $found)) {
            $wish = ['repo' => $found[1]];
        } else {
            $message = 'That is not a dataset address. It should look like https://huggingface.co/datasets/author/name';
        }
        if ($wish !== null && !write_file('inbox/dataset.json', (string) json_encode($wish))) { $message = 'The server could not save this.'; }
    }
}

$status = $inside ? read_json('status.json') : [];
if ($inside && $do === 'status') {
    $waiting = is_file(PRIVATE_FOLDER . '/inbox/export.zip') || is_file(PRIVATE_FOLDER . '/inbox/export.json');
    answer(200, ['waiting' => $waiting, 'upload' => $status['upload'] ?? null, 'dataset' => $status['dataset']['result']['id'] ?? 0, 'built' => $status['built'] ?? null]);
}
$waiting_fixes = $inside ? array_column(read_json('inbox/fixes.json'), 'film') : [];
$data = $status['dataset'] ?? [];
$data_waiting = $inside && (is_file(PRIVATE_FOLDER . '/inbox/dataset.json') || (int) @filemtime(PRIVATE_FOLDER . '/inbox/dataset.taking.json') > time() - 3600);
$problems = $status['problems'] ?? [];
$jobs = $inside ? read_json('jobs.json') : [];
$running = $jobs['running']['job'] ?? '';
$asked = $inside ? array_values(array_filter(buttons($jobs), fn ($j) => is_file(PRIVATE_FOLDER . "/inbox/run-$j.json"))) : [];
// Something writes this file every minute, or says that it is working. When it gets old, nothing runs any more.
$stopped = isset($jobs['now']) && time() - (int) strtotime($jobs['now']) > ($running !== '' ? 7200 : 900);
$taken = $running !== '' || array_intersect($asked, ['feed', 'refresh']);  // these two never run at the same time
$busy = $stopped ? 0 : ($running !== '' || $asked ? 4 : (array_filter(array_column($jobs['jobs'] ?? [], 'since')) ? 15 : 0));  // seconds between looks
$doubtful = $status['doubtful'] ?? [];
?>
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Private page · Sherboxd</title>
<link rel="icon" href="__BASE__/assets/__ICON__" type="image/svg+xml">
<link rel="stylesheet" href="__BASE__/assets/__STYLE__">
<style>
body{min-width:0}
.wrap{width:auto;max-width:760px;padding:0 20px}
.box{margin-top:34px}
.box h2{font-size:13px;font-weight:400;letter-spacing:.95px;text-transform:uppercase;color:var(--bright);padding-bottom:12px;border-bottom:1px solid var(--line);margin-bottom:18px}
.box p+p{margin-top:10px}
.facts{display:grid;grid-template-columns:170px 1fr;row-gap:7px}
.facts dd{color:var(--bright)}
input[type=password],input[type=url]{width:100%;height:40px;padding:0 12px;border:1px solid var(--edge);border-radius:4px;background:#1b2128;color:#fff;font:inherit}
.go{height:40px;padding:0 20px;border-radius:4px;background:#12331f;border:1px solid #1f6f3d;color:#3ee27f;font-weight:600}
.go:hover{background:#17452a}.go:disabled{opacity:.5;cursor:default}
.row{display:flex;gap:10px;margin-top:12px}
.row input{flex:1;min-width:0}
.drop{display:block;padding:34px 20px;border:2px dashed var(--edge);border-radius:6px;text-align:center;cursor:pointer}
.drop:hover,.drop.on{border-color:var(--green);color:var(--bright)}
.drop input{position:absolute;opacity:0;width:1px;height:1px}
.drop:focus-within{border-color:var(--blue)}
.line{height:7px;margin-top:16px;border-radius:4px;background:var(--panel);overflow:hidden}
.line i{display:block;height:100%;width:0;background:var(--green);transition:width .2s}
.good{color:#3ee27f}.bad{color:#ff9d7a}
.note{margin-top:24px;padding:12px 16px;border-radius:4px;background:var(--panel);color:#fff}
.film{padding:16px 0;border-bottom:1px solid var(--line)}
.film strong{color:#fff;font-weight:600}
.film a,.link{color:var(--blue)}
.small{font-size:13px}
.job{display:grid;grid-template-columns:1fr 128px;column-gap:20px;align-items:center;padding:15px 0;border-bottom:1px solid var(--line)}
.job:last-child{border-bottom:0}
.job strong{color:#fff;font-weight:600}
.job dl{display:grid;grid-template-columns:44px 1fr;row-gap:2px;margin-top:8px}
.job dd{color:var(--bright)}
.job form,.job .now{justify-self:end}
.job .go{height:36px;padding:0 16px}
.job .now{text-align:right}
</style>
</head>
<body>
<header class="bar"><div class="wrap"><a class="logo" href="__BASE__/"><svg width="27" height="27" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="12" width="5" height="10" rx="2.5" fill="#ff8000"/><rect x="9.5" y="2" width="5" height="20" rx="2.5" fill="#00d95a"/><rect x="17" y="7" width="5" height="15" rx="2.5" fill="#40bcf4"/></svg>SHERBOXD</a>
<?php if ($inside): ?><form method="post" action="?do=logout"><input type="hidden" name="token" value="<?= e($token) ?>"><button class="btn">Sign out</button></form><?php endif ?>
</div></header>
<main class="wrap" style="padding-bottom:70px">
<?php if ($message !== ''): ?><p class="note" role="status"><?= e($message) ?></p><?php endif ?>
<?php if (!$ready): ?>
<section class="box"><h2>Not ready yet</h2><p>The web app cannot use the private folder. On the server, run this again and look at what it says:</p><p><b>python3 __CODE__/install.py</b></p></section>
<?php elseif (!isset($login['code'])): ?>
<section class="box"><h2>Not ready yet</h2><p>There is no password yet. On the server, run:</p><p><b>python3 __CODE__/sherboxd.py password</b></p></section>
<?php elseif (!$inside): ?>
<section class="box" style="max-width:380px;margin:90px auto 0"><h2>Private page</h2>
<form method="post" action="?do=login"><input type="hidden" name="token" value="<?= e($token) ?>"><input type="text" name="username" value="sherboxd" autocomplete="username" hidden>
<label for="password">Password</label><div class="row" style="margin-top:6px"><input type="password" id="password" name="password" autocomplete="current-password" required autofocus><button class="go">Sign in</button></div></form></section>
<?php else: ?>
<div id="live"<?= $busy ? " data-busy=\"$busy\"" : '' ?>>
<section class="box"><h2>How things are</h2>
<?php if ($stopped): ?><p class="bad">Nothing has run since <?= e(day($jobs['now'])) ?>, so the pages are not updated any more. Cron on the server has probably stopped, for example after a restart. Start it again there as root:</p><p><b>service cron start</b></p><?php endif ?>
<?php if (!$status): ?><p>Sherboxd has not run yet.</p><?php else: ?>
<?php if (!$problems && !$stopped): ?><p class="good">Everything works.</p><?php endif ?>
<?php foreach ($problems as $p): ?><p class="bad"><?= e($p['text'] ?? '') ?> <span class="small">(since <?= e(day($p['since'] ?? null)) ?>)</span></p><?php endforeach ?>
<dl class="facts" style="margin-top:16px">
<dt>Films</dt><dd><?= e(number_format((int) ($status['counts']['films'] ?? 0))) ?></dd>
<dt>Diary entries</dt><dd><?= e(number_format((int) ($status['counts']['entries'] ?? 0))) ?></dd>
<dt>Pages made</dt><dd><?= e(day($status['built'] ?? null)) ?></dd>
<dt>Diary feed read</dt><dd><?= e(day($status['feed'] ?? null)) ?></dd>
<dt>Export in use</dt><dd><?= isset($status['zip']['made']) ? e((new DateTimeImmutable($status['zip']['made']))->format('j F Y')) : 'none' ?></dd>
</dl><?php endif ?></section>

<?php if (!empty($jobs['jobs'])): ?><section class="box" id="schedule"><h2>Schedule</h2>
<p class="small">All times are local time in <?= e(str_replace('_', ' ', basename($jobs['zone'] ?? ''))) ?>. A button does not change the schedule, it only starts the job once more.<?= preg_grep('/^other-/', buttons($jobs)) ? ' After a list job, a full update follows by itself.' : '' ?></p>
<?php if ($running === 'inbox' && !$stopped): ?><p class="good small" role="status" style="margin-top:8px">Working on what you sent, since <?= e(substr(moment($jobs['running']['since'] ?? null), -5)) ?>.</p><?php endif ?>
<?php foreach ($jobs['jobs'] as $j): $id = (string) ($j['id'] ?? ''); ?>
<div class="job"><div><p><strong><?= e($j['name'] ?? '') ?></strong> · <?= e($j['when'] ?? '') ?></p>
<p class="small" style="margin-top:3px"><?= e($j['about'] ?? '') ?></p>
<dl class="small"><dt>Last</dt><dd><?= e(moment($j['last'] ?? null) ?: ($id === '' ? 'not known' : 'no run noted yet')) ?><?php if (!empty($j['note'])): ?> · <span class="<?= empty($j['ok']) ? 'bad' : '' ?>"><?= e($j['note']) ?></span><?php endif ?><?php if (!empty($j['ok']) && !empty($j['button']) && ($j['seconds'] ?? 0) > 0): ?> Took <?= e(took($j['seconds'])) ?>.<?php endif ?></dd>
<dt>Next</dt><dd<?= $stopped ? ' class="bad"' : '' ?>><?= $stopped ? 'when cron works again' : e(moment($j['next'] ?? null) ?: 'not planned') ?></dd></dl></div>
<?php if ($id !== '' && $running === $id && !$stopped): ?><p class="now good small" role="status">Working since <?= e(substr(moment($jobs['running']['since'] ?? null), -5)) ?></p>
<?php elseif (!empty($j['since'])): ?><p class="now good small" role="status">Working since <?= e(substr(moment($j['since']), -5)) ?></p>
<?php elseif (in_array($id, $asked, true) && !$stopped): ?><p class="now good small" role="status">Starts within a minute</p>
<?php elseif (!empty($j['button'])): ?><form method="post" action="?do=run"><input type="hidden" name="token" value="<?= e($token) ?>"><button class="go" name="job" value="<?= e($id) ?>" aria-label="Run now: <?= e($j['name'] ?? '') ?>"<?= $stopped || ($taken && !str_starts_with($id, 'other-')) ? ' disabled' : '' ?>>Run now</button></form><?php endif ?></div>
<?php endforeach ?></section><?php endif ?>
</div>

<section class="box"><h2>Upload a new export</h2>
<p>Only needed for things the feed cannot tell: films marked as watched without a diary entry, and changes to older entries. Get the zip on Letterboxd under Settings, Data, Export your data.</p>
<form id="upload" data-token="<?= e($token) ?>" style="margin-top:16px"><label class="drop" id="drop"><input type="file" id="file" accept=".zip,application/zip"><span id="text">Choose the zip, or drop it here</span></label>
<div class="line" id="line" hidden><i></i></div></form>
<p id="result" role="status" style="margin-top:14px"><?php if ($up = $status['upload'] ?? null): ?><span class="<?= !empty($up['ok']) ? 'good' : 'bad' ?>"><?= e($up['text'] ?? '') ?></span> <span class="small">(<?= e(day($up['at'] ?? null)) ?>)</span><?php endif ?></p>
</section>

<section class="box"><h2>Averages and themes</h2>
<?php if (isset($data['repo'])): ?><p>In use: <a class="link" href="https://huggingface.co/datasets/<?= e($data['repo']) ?>" target="_blank" rel="noopener"><?= e($data['name'] ?? '') ?></a> by <?= e($data['author'] ?? '') ?>, <?= e(number_format((int) ($data['films'] ?? 0))) ?> films. New versions of it are found automatically.</p><?php endif ?>
<p>If there is a newer one on another page, or by someone else, paste its address here. It is checked with your films first. If it does not fit, nothing changes.</p>
<?php if ($data_waiting): ?><p id="dataset" data-was="<?= (int) ($data['result']['id'] ?? 0) ?>" class="good" role="status" style="margin-top:14px">Saved. It is downloaded and checked within a few minutes, the result shows here.</p><?php else: ?>
<form method="post" action="?do=dataset" class="row"><input type="hidden" name="token" value="<?= e($token) ?>"><input type="url" name="address" placeholder="https://huggingface.co/datasets/author/name" aria-label="Address of the dataset"><button class="go">Use it</button></form>
<?php if (!empty($data['before'])): ?><form method="post" action="?do=dataset" style="margin-top:12px"><input type="hidden" name="token" value="<?= e($token) ?>"><button class="btn" name="back" value="1">Go back to <?= e($data['before']) ?></button></form><?php endif ?>
<?php if ($r = $data['result'] ?? null): ?><p style="margin-top:14px"><span class="<?= !empty($r['ok']) ? 'good' : 'bad' ?>"><?= e($r['text'] ?? '') ?></span> <span class="small">(<?= e(day($r['at'] ?? null)) ?>)</span></p><?php endif ?>
<?php endif ?></section>

<section class="box"><h2>Films to check (<?= count($doubtful) ?>)</h2>
<?php if (!$doubtful): ?><p>Every film was matched.</p><?php else: ?><p>These films may show the wrong poster or none. Find the right page on themoviedb.org, paste its address and save. If it is fine as it is, say so.</p><?php endif ?>
<?php foreach ($doubtful as $f): ?>
<div class="film"><p><strong><?= e($f['name'] ?? '') ?></strong> <?= e($f['year'] ?? '') ?><?php if (str_starts_with((string) ($f['link'] ?? ''), 'https://letterboxd.com/')): ?> · <a href="<?= e($f['link']) ?>" target="_blank" rel="noopener">Letterboxd</a><?php endif ?><?php if (str_starts_with((string) ($f['tmdb'] ?? ''), 'https://www.themoviedb.org/')): ?> · <a href="<?= e($f['tmdb']) ?>" target="_blank" rel="noopener">TMDB now</a><?php endif ?></p>
<p class="small"><?= e($f['why'] ?? '') ?></p>
<?php if (in_array($f['key'] ?? '', $waiting_fixes, true)): ?><p class="good small">Saved, waiting for the next run.</p><?php else: ?>
<form method="post" action="?do=fix" class="row"><input type="hidden" name="token" value="<?= e($token) ?>"><input type="hidden" name="film" value="<?= e($f['key'] ?? '') ?>"><input type="url" name="address" placeholder="https://www.themoviedb.org/movie/..." aria-label="TMDB address of <?= e($f['name'] ?? '') ?>"><button class="go">Save</button><button class="btn" name="ok" value="1">It is fine</button></form><?php endif ?></div>
<?php endforeach ?></section>
<?php endif ?>
</main>
<script src="page.js?__STAMP__" defer></script>
</body>
</html>
