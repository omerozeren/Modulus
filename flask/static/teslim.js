// MODULUS v0.8 · öğrenci PDF yüklemesi (ilerleme yüzdesi) ve puanlama ekranında PDF'i formun yanında açma.
(() => {
  // ---------------------------------------------------------------- yükleme
  document.querySelectorAll('form[data-upload]').forEach(form => {
    const input = form.querySelector('input[type=file]');
    const box = form.querySelector('.progress'), bar = form.querySelector('.bar'), pct = form.querySelector('.pct');
    const msg = form.querySelector('.upmsg');
    const max = Number(form.dataset.max || 100) * 1024 * 1024;
    const say = (t, bad) => { msg.textContent = t; msg.classList.toggle('bad-msg', !!bad); };
    input.addEventListener('change', () => {
      const f = input.files[0];
      if (!f) return;
      if (!/\.pdf$/i.test(f.name) && f.type !== 'application/pdf') { say('Yalnızca PDF dosyası yükleyebilirsiniz.', true); input.value = ''; return; }
      if (f.size > max) { say(`Dosya ${form.dataset.max} MB sınırını aşıyor. PDF'i küçültüp tekrar deneyin.`, true); input.value = ''; return; }
      const xhr = new XMLHttpRequest();
      xhr.open('POST', form.action);
      xhr.setRequestHeader('X-Requested-With', 'fetch');
      box.hidden = false; say('Yükleniyor… Sayfayı kapatmayın. Önceki dosyanız yükleme bitene kadar korunur.');
      form.querySelector('.filepick').classList.add('busy');
      xhr.upload.onprogress = e => {
        if (!e.lengthComputable) return;
        const p = Math.min(99, Math.floor(e.loaded / e.total * 100));
        bar.style.width = p + '%'; pct.textContent = p + '%';
      };
      const fail = t => { box.hidden = true; form.querySelector('.filepick').classList.remove('busy'); input.value = ''; say(t, true); };
      xhr.onload = () => {
        let r = {};
        try { r = JSON.parse(xhr.responseText); } catch (_) { r = {}; }
        if (xhr.status === 200 && r.ok) {
          bar.style.width = '100%'; pct.textContent = '100%'; say(r.msg + ' ✓');
          setTimeout(() => location.reload(), 900);
        } else fail(r.msg || (xhr.status === 413 ? 'Dosya çok büyük.' : 'Yükleme tamamlanamadı; teslim kaydedilmedi. Tekrar deneyin.'));
      };
      xhr.onerror = () => fail('Bağlantı kesildi; teslim kaydedilmedi. Önceki dosyanız (varsa) korunuyor. Tekrar deneyin.');
      xhr.send(new FormData(form));
    });
  });

  // ---------------------------------------------------------------- PDF'i formun yanında aç
  const bars = [...document.querySelectorAll('[data-filebar]')];
  if (!bars.length) return;
  const key = 'modulus_split';
  let pane = null;
  const open = url => {
    if (!url) return;
    if (!pane) {
      pane = document.createElement('aside');
      pane.className = 'pdfpane';
      pane.innerHTML = '<div class="pdfpane-top"><span class="small">PDF · girilen puanlar korunur</span><button type="button" class="ghost small">Kapat</button></div><iframe title="Proje dosyası"></iframe>';
      pane.querySelector('button').addEventListener('click', () => toggle(false));
      document.body.appendChild(pane);
    }
    pane.querySelector('iframe').src = url;
  };
  const toggle = (on, bar) => {
    document.body.classList.toggle('split', on);
    localStorage.setItem(key, on ? '1' : '0');
    bars.forEach(b => { const x = b.querySelector('[data-split]'); if (x) x.textContent = on ? 'Yan yana görünümü kapat' : 'Yan yana göster'; });
    if (on) open((bar || bars[0]).dataset.primary || (bar || bars[0]).querySelector('a[data-pdf]')?.href);
    else if (pane) { pane.remove(); pane = null; }
  };
  bars.forEach(bar => {
    bar.querySelector('[data-split]')?.addEventListener('click', () => {
      const on = document.body.classList.contains('split');
      if (on && pane && bars.length > 1) { open(bar.dataset.primary); return; }  // başka projenin dosyasına geç
      toggle(!on, bar);
    });
    // Yan yana görünüm açıkken dosya düğmeleri yeni sekme yerine paneldeki dosyayı değiştirir.
    bar.querySelectorAll('a[data-pdf]').forEach(a => a.addEventListener('click', e => {
      if (document.body.classList.contains('split') && !e.ctrlKey && !e.metaKey) { e.preventDefault(); open(a.href); }
    }));
  });
  if (localStorage.getItem(key) === '1' && window.matchMedia('(min-width: 1100px)').matches && bars[0].dataset.primary) toggle(true, bars[0]);
})();
