// Follows the jobs that are working, sends the export zip in small parts and shows how it went.
(() => {
  'use strict';
  const wait = (ms) => new Promise((done) => { setTimeout(done, ms); });

  // A job is waiting or working: renew the upper part of the page until it is done. The forms below stay as they are.
  const followJobs = async () => {
    while (document.getElementById('live')?.dataset.busy) {
      await wait(1000 * Number(document.getElementById('live').dataset.busy));
      if (document.hidden) continue;
      try {
        const page = new DOMParser().parseFromString(await (await fetch('./')).text(), 'text/html');
        const now = page.getElementById('live');
        if (!now) { location.assign('./'); return; } // signed out
        document.getElementById('live').replaceWith(document.adoptNode(now));
      } catch { /* try again */ }
    }
  };
  followJobs();

  // Another dataset was chosen: reload when it has been checked.
  const chosen = document.getElementById('dataset');
  if (chosen) {
    const look = setInterval(async () => {
      try {
        const now = await (await fetch('?do=status')).json();
        if (now.dataset !== Number(chosen.dataset.was)) { clearInterval(look); location.assign('./'); }
      } catch { /* try again */ }
    }, 10000);
  }

  const form = document.getElementById('upload');
  if (!form) return;
  const drop = document.getElementById('drop');
  const input = document.getElementById('file');
  const text = document.getElementById('text');
  const line = document.getElementById('line');
  const result = document.getElementById('result');
  const PART = 512 * 1024;
  let busy = false;

  const say = (message, kind = '') => {
    const span = document.createElement('span');
    span.className = kind;
    span.textContent = message;
    result.replaceChildren(span);
  };

  const follow = async (before) => {
    for (let i = 0; i < 80; i++) {
      await wait(8000);
      try {
        const now = await (await fetch('?do=status', { headers: { Accept: 'application/json' } })).json();
        if (!now.waiting && now.upload && now.upload.id !== before) {
          say(now.upload.text, now.upload.ok ? 'good' : 'bad');
          if (now.upload.ok) setTimeout(() => location.assign('./'), 60000);
          return;
        }
      } catch { /* try again */ }
    }
    say('This takes longer than usual. Reload the page in a few minutes.', 'bad');
  };

  const send = async (file) => {
    if (busy || !file) return;
    if (!/\.zip$/i.test(file.name)) { say('This is not a zip file.', 'bad'); return; }
    busy = true;
    text.textContent = file.name;
    line.hidden = false;
    say('Uploading...');
    try {
      const old = await (await fetch('?do=status')).json().catch(() => ({}));
      const before = old.upload ? old.upload.id : 0;
      for (let offset = 0; offset < file.size; offset += PART) {
        const answer = await fetch('?do=part', {
          method: 'POST',
          headers: { 'X-Token': form.dataset.token, 'X-Name': encodeURIComponent(file.name), 'X-Offset': String(offset), 'X-Total': String(file.size), 'Content-Type': 'application/octet-stream' },
          body: file.slice(offset, offset + PART),
        });
        const data = await answer.json().catch(() => ({ error: `The server answered with error ${answer.status}.` }));
        if (!answer.ok) throw new Error(data.error);
        line.firstElementChild.style.width = `${Math.min(100, ((offset + PART) / file.size) * 100)}%`;
      }
      say('Uploaded. Sherboxd takes it over within a minute, the result shows here.');
      await follow(before);
    } catch (error) {
      say(error.message || 'The upload did not work. Please try again.', 'bad');
    }
    busy = false;
    input.value = '';
    line.hidden = true;
    line.firstElementChild.style.width = '0';
    text.textContent = 'Choose the zip, or drop it here';
  };

  input.addEventListener('change', () => send(input.files[0]));
  ['dragenter', 'dragover'].forEach((name) => drop.addEventListener(name, (event) => { event.preventDefault(); drop.classList.add('on'); }));
  ['dragleave', 'drop'].forEach((name) => drop.addEventListener(name, (event) => { event.preventDefault(); drop.classList.remove('on'); }));
  drop.addEventListener('drop', (event) => send(event.dataTransfer.files[0]));
})();
