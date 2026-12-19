// MODULUS v0.9 · Kamuya açık dijital sergi: stüdyo filtresi ve görüntüleyici (yakınlaştırma, tam ekran,
// sayfa gezinme, önceki/sonraki proje, künye). Dış kaynak ve satır içi betik yok.
(function () {
  'use strict';
  const el = document.getElementById('sergi-data');
  if (!el) return;
  const projects = JSON.parse(el.textContent || '[]');
  const grid = document.getElementById('sx-grid');
  const lb = document.getElementById('sx-lb');
  const big = document.getElementById('sx-big');
  const stage = document.getElementById('sx-stage');
  const info = document.getElementById('sx-info');
  const thumbs = document.getElementById('sx-thumbs');
  const count = document.getElementById('sx-count');
  let visible = projects.map((_, i) => i);
  let cur = 0, page = 0, zoom = false, lastFocus = null;

  // ---- stüdyo filtresi
  document.querySelectorAll('.sx-filter button').forEach(b => b.addEventListener('click', () => {
    const s = b.dataset.studio;
    document.querySelectorAll('.sx-filter button').forEach(x => x.classList.toggle('on', x === b));
    visible = [];
    grid.querySelectorAll('.sx-card').forEach(c => {
      const show = !s || c.dataset.studio === s;
      c.hidden = !show;
      if (show) visible.push(+c.dataset.index);
    });
  }));

  const text = (tag, cls, t) => { const n = document.createElement(tag); if (cls) n.className = cls; n.textContent = t; return n; };

  function render() {
    const p = projects[cur];
    big.src = p.large[page];
    big.alt = `${p.topic || 'Proje'} – ${p.name}, ${page + 1}. sayfa`;
    count.textContent = `${visible.indexOf(cur) + 1} / ${visible.length} · sayfa ${page + 1} / ${p.pages}`;
    info.replaceChildren(
      text('p', 'sx-topic', p.topic || 'Stüdyo projesi'), text('p', 'sx-name', p.name),
      text('dl', '', ''));
    const dl = info.querySelector('dl');
    [['Akademik yıl ve dönem', p.term], ['Stüdyo', `${p.studio_name}`], ['Grup', p.group],
     ['Proje konusu', p.topic || '—'], ['Yürütücüler', p.teachers.join(', ') || '—'], ['Pafta', `${p.pages} sayfa`]]
      .forEach(([k, v]) => { dl.append(text('dt', '', k), text('dd', '', v)); });
    thumbs.replaceChildren(...p.small.map((src, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = i === page ? 'on' : '';
      b.setAttribute('aria-label', `${i + 1}. sayfa`);
      const im = document.createElement('img');
      im.src = src; im.alt = ''; im.loading = 'lazy';
      b.append(im);
      b.addEventListener('click', () => { page = i; setZoom(false); render(); });
      return b;
    }));
    thumbs.hidden = p.pages < 2;
    lb.querySelector('[data-act=prev-page]').disabled = page === 0;
    lb.querySelector('[data-act=next-page]').disabled = page >= p.pages - 1;
    // Komşu projenin kapağını önceden yükle
    const n = visible[(visible.indexOf(cur) + 1) % visible.length];
    if (n !== undefined) { const pre = new Image(); pre.src = projects[n].large[projects[n].cover - 1]; }
  }

  function setZoom(on) {
    zoom = on;
    stage.classList.toggle('zoom', on);
    lb.querySelector('[data-act=zoom]').textContent = on ? 'Sığdır' : 'Yakınlaştır';
  }

  function open(i) {
    lastFocus = document.activeElement;
    cur = i; page = projects[i].cover - 1; setZoom(false);
    lb.hidden = false;
    document.body.classList.add('sx-lock');
    render();
    lb.querySelector('[data-act=close]').focus();
  }

  function close() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    lb.hidden = true;
    document.body.classList.remove('sx-lock');
    big.removeAttribute('src');
    if (lastFocus) lastFocus.focus();
  }

  function step(d) {
    const k = visible.indexOf(cur);
    cur = visible[(k + d + visible.length) % visible.length];
    page = projects[cur].cover - 1; setZoom(false); render();
  }

  function turn(d) {
    const p = projects[cur];
    const np = page + d;
    if (np >= 0 && np < p.pages) { page = np; setZoom(false); render(); }
  }

  grid && grid.addEventListener('click', ev => {
    const a = ev.target.closest('.sx-img');
    if (!a) return;
    ev.preventDefault();
    open(+a.dataset.index);
  });

  lb.addEventListener('click', ev => {
    const b = ev.target.closest('[data-act]');
    if (!b) { if (ev.target === lb) close(); return; }
    const act = b.dataset.act;
    if (act === 'close') close();
    else if (act === 'prev') step(-1);
    else if (act === 'next') step(1);
    else if (act === 'prev-page') turn(-1);
    else if (act === 'next-page') turn(1);
    else if (act === 'zoom') setZoom(!zoom);
    else if (act === 'info') lb.classList.toggle('show-info');
    else if (act === 'full') {
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      else if (lb.requestFullscreen) lb.requestFullscreen().catch(() => {});
    }
  });

  // Görsele tıklama: yakınlaştır / sığdır; yakınken tıklanan nokta görünür alana gelir
  big.addEventListener('click', ev => {
    const rx = ev.offsetX / big.clientWidth, ry = ev.offsetY / big.clientHeight;
    setZoom(!zoom);
    if (zoom) requestAnimationFrame(() => {
      stage.scrollLeft = rx * stage.scrollWidth - stage.clientWidth / 2;
      stage.scrollTop = ry * stage.scrollHeight - stage.clientHeight / 2;
    });
  });

  document.addEventListener('keydown', ev => {
    if (lb.hidden) return;
    if (ev.key === 'Escape') close();
    else if (ev.key === 'ArrowRight') ev.shiftKey ? step(1) : (page < projects[cur].pages - 1 ? turn(1) : step(1));
    else if (ev.key === 'ArrowLeft') ev.shiftKey ? step(-1) : (page > 0 ? turn(-1) : step(-1));
    else if (ev.key === '+' || ev.key === '=') setZoom(true);
    else if (ev.key === '-') setZoom(false);
  });

  // Dokunmatik: yatay kaydırma ile sayfa/proje değiştir (yakınken kaydırma görseli gezdirir)
  let tx = null;
  stage.addEventListener('touchstart', ev => { tx = ev.touches.length === 1 ? ev.touches[0].clientX : null; }, {passive: true});
  stage.addEventListener('touchend', ev => {
    if (tx === null || zoom) return;
    const dx = ev.changedTouches[0].clientX - tx;
    if (Math.abs(dx) > 60) (dx < 0 ? (page < projects[cur].pages - 1 ? turn(1) : step(1)) : (page > 0 ? turn(-1) : step(-1)));
    tx = null;
  });
})();
