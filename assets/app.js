// Sherboxd: menus, tabs, small labels and the world map. The pages also work without it, showing the first tab.
(() => {
  'use strict';
  const all = (query, from = document) => [...from.querySelectorAll(query)];

  // ---- menus: the years next to the title, and the extra lists in Top Films
  const menus = all('[aria-expanded]').map((button) => ({ button, menu: document.getElementById(button.getAttribute('aria-controls')) })).filter((m) => m.menu);
  const close = (except) => menus.forEach((m) => {
    if (m === except) return;
    m.menu.hidden = true;
    m.button.setAttribute('aria-expanded', 'false');
  });
  menus.forEach((m) => m.button.addEventListener('click', (event) => {
    event.stopPropagation();
    close(m);
    m.menu.hidden = !m.menu.hidden;
    m.button.setAttribute('aria-expanded', String(!m.menu.hidden));
    if (!m.menu.hidden && event.detail === 0) m.menu.querySelector('a,button')?.focus();
  }));
  document.addEventListener('click', () => close());
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    const open = menus.find((m) => !m.menu.hidden);
    close();
    open?.button.focus();
    hide();
  });

  // ---- tabs
  all('[role=tablist]').forEach((list) => {
    const tabs = all('[role=tab]', list);
    const extra = list.querySelector('.more-tabs');
    const label = extra && document.createElement('button');
    if (label) {
      // a list chosen from the arrow menu shows its name on the line
      label.type = 'button';
      label.hidden = true;
      label.setAttribute('aria-hidden', 'true');
      label.tabIndex = -1;
      label.className = 'chosen';
      extra.before(label);
    }
    const choose = (tab, focus) => {
      tabs.forEach((other) => {
        const on = other === tab;
        other.setAttribute('aria-selected', String(on));
        other.tabIndex = on ? 0 : -1;
        const panel = document.getElementById(other.getAttribute('aria-controls'));
        if (panel) panel.hidden = !on;
      });
      if (label) {
        label.hidden = !extra.contains(tab);
        label.textContent = tab.textContent;
        label.setAttribute('aria-selected', 'true');
      }
      if (focus) tab.focus();
    };
    tabs.forEach((tab, i) => {
      tab.addEventListener('click', () => { choose(tab); close(); });
      tab.addEventListener('keydown', (event) => {
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
        if (!step) return;
        event.preventDefault();
        const next = tabs[(i + step + tabs.length) % tabs.length];
        if (next.offsetParent) choose(next, true);
      });
    });
  });

  // ---- show more
  all('[data-open]').forEach((button) => button.addEventListener('click', () => {
    const fold = button.closest('.fold');
    const first = fold.querySelector('.x');
    fold.classList.add('open');
    (first?.matches('a') ? first : first?.querySelector('a'))?.focus({ preventScroll: true });
  }));

  // ---- copy link
  const copy = document.getElementById('copy');
  copy?.addEventListener('click', async () => {
    const text = copy.lastElementChild;
    try {
      await navigator.clipboard.writeText(copy.dataset.link);
      text.textContent = 'LINK COPIED';
    } catch {
      text.textContent = copy.dataset.link;
    }
    setTimeout(() => { text.textContent = 'COPY LINK'; }, 2200);
  });

  // ---- a picture that does not load leaves the title of the film
  document.addEventListener('error', (event) => {
    const image = event.target;
    if (image.tagName !== 'IMG') return;
    const poster = image.closest('.p');
    if (poster && image.alt) {
      const name = document.createElement('span');
      name.textContent = image.alt;
      image.replaceWith(name);
    } else if (!image.closest('.foot')) {
      image.style.visibility = 'hidden';
    }
  }, true);

  // ---- small label above bars, posters, days and countries
  const tip = document.createElement('div');
  tip.id = 'tip';
  tip.hidden = true;
  tip.setAttribute('role', 'presentation');
  document.body.append(tip);
  let shown = null;
  const hide = () => { tip.hidden = true; shown = null; };
  const show = (target, x, y) => {
    if (!target.dataset.t && !target.dataset.s) return;
    shown = target;
    tip.replaceChildren(document.createTextNode(target.dataset.t || ''));
    if (target.dataset.s) {
      const small = document.createElement('small');
      small.textContent = target.dataset.s;
      tip.append(small);
    }
    tip.hidden = false;
    const box = target.getBoundingClientRect();
    const half = tip.offsetWidth / 2 + 6;
    const left = (x ?? box.left + box.width / 2) + scrollX;
    tip.style.left = `${Math.min(Math.max(left, half), document.documentElement.scrollWidth - half)}px`;
    tip.style.top = `${(y ?? box.top) + scrollY - 9}px`;
  };
  document.addEventListener('mouseover', (event) => {
    const target = event.target.closest?.('[data-t],[data-s]');
    if (target === shown) return;
    if (target && !target.closest('.map')) show(target);
    else if (!target) hide();
  });
  document.addEventListener('focusin', (event) => {
    if (event.target.matches?.('[data-t]:focus-visible')) show(event.target);
  });
  document.addEventListener('focusout', hide);

  // ---- world map: loaded when it comes near
  const map = document.querySelector('.map');
  const draw = async () => {
    const films = JSON.parse(map.querySelector('script').textContent);
    const land = await (await fetch(map.dataset.land)).json();
    const NS = 'http://www.w3.org/2000/svg';
    const make = (name, values) => {
      const node = document.createElementNS(NS, name);
      Object.entries(values).forEach(([key, value]) => node.setAttribute(key, value));
      return node;
    };
    const svg = make('svg', { class: 'land', viewBox: `0 0 ${land.w} ${land.h}`, role: 'group', 'aria-label': 'World map of the countries his films come from' });
    const most = Math.max(...Object.values(films).map((f) => f[1]), 2);
    const shade = (n) => {
      const part = Math.log(n) / Math.log(most);
      const mix = (from, to) => Math.round(from + (to - from) * part);
      return `rgb(${mix(16, 0)},${mix(88, 217)},${mix(50, 90)})`;
    };
    const plain = document.createDocumentFragment();
    const seen = document.createDocumentFragment();
    Object.entries(land.c).forEach(([code, d]) => {
      const film = films[code];
      const path = make('path', { d });
      if (!film) return plain.append(path);
      path.style.fill = shade(film[1]);
      const link = make('a', { href: film[2], target: '_blank', rel: 'noopener', 'aria-label': `${film[0]}: ${film[1]}` });
      link.dataset.t = film[0];
      link.dataset.s = `${film[1].toLocaleString('en')} ${film[1] === 1 ? 'film' : 'films'}`;
      link.append(path);
      seen.append(link);
    });
    svg.append(plain, seen);
    map.querySelector('.box').replaceChildren(svg);

    const view = { x: 0, y: 0, size: 1 };
    const place = () => {
      const w = land.w / view.size;
      const h = land.h / view.size;
      view.x = Math.min(Math.max(view.x, 0), land.w - w);
      view.y = Math.min(Math.max(view.y, 0), land.h - h);
      svg.setAttribute('viewBox', `${view.x} ${view.y} ${w} ${h}`);
    };
    const zoom = (factor, cx = 0.5, cy = 0.5) => {
      const size = Math.min(Math.max(view.size * factor, 1), 12);
      view.x += land.w * cx * (1 / view.size - 1 / size);
      view.y += land.h * cy * (1 / view.size - 1 / size);
      view.size = size;
      place();
    };
    all('[data-zoom]', map).forEach((button) => button.addEventListener('click', () => zoom(button.dataset.zoom === '1' ? 1.7 : 1 / 1.7)));
    svg.addEventListener('dblclick', (event) => {
      event.preventDefault();
      const box = svg.getBoundingClientRect();
      zoom(1.7, (event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height);
    });
    let drag = null;
    svg.addEventListener('pointerdown', (event) => { drag = { x: event.clientX, y: event.clientY, moved: false }; });
    addEventListener('pointermove', (event) => {
      if (!drag) return;
      const box = svg.getBoundingClientRect();
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 4) return;
      drag = { x: event.clientX, y: event.clientY, moved: true };
      svg.classList.add('drag');
      view.x -= (dx / box.width) * (land.w / view.size);
      view.y -= (dy / box.height) * (land.h / view.size);
      place();
    });
    let moved = false;
    addEventListener('pointerup', () => { moved = !!drag?.moved; drag = null; svg.classList.remove('drag'); });
    svg.addEventListener('click', (event) => { if (moved) event.preventDefault(); moved = false; }, true);
    svg.addEventListener('dragstart', (event) => event.preventDefault());
    svg.addEventListener('mousemove', (event) => {
      const link = event.target.closest('a');
      if (link && !drag?.moved) show(link, event.clientX, event.clientY - 4);
      else hide();
    });
    svg.addEventListener('mouseleave', hide);
  };
  if (map) {
    const start = () => draw().catch(() => { map.querySelector('.box').textContent = ''; });
    if ('IntersectionObserver' in window) {
      const watch = new IntersectionObserver((entries) => {
        if (entries.some((entry) => entry.isIntersecting)) { watch.disconnect(); start(); }
      }, { rootMargin: '900px' });
      watch.observe(map);
    } else start();
  }
})();
