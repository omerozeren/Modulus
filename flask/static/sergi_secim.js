// MODULUS v0.9 · Sergiye/bültene gönder (tek tık, ikinci tık geri alır), kapak sayfası seçimi ve önizleme kuyruğu.
// Betik çalışmazsa formlar sayfa yenilemesiyle aynı işi yapar.
import {buildPreviews} from './onizleme.js';

const csrf = () => (document.querySelector('input[name=csrf],input[name=csrfmiddlewaretoken]') || {}).value || '';
const queue = [];
let busy = false;

async function pump() {
  if (busy) return;
  busy = true;
  while (queue.length) {
    const box = queue.shift();
    const msg = box.querySelector('.sc-wait') || box;
    try {
      const res = await buildPreviews(box.dataset.statusUrl, csrf(), t => { msg.textContent = t; });
      msg.textContent = res && res.state === 'hazir' ? `Önizleme hazır · ${res.pages} sayfa. Sayfa yenileniyor…` : '';
      box.dataset.state = 'hazir';
      box.dataset.reload = '1';
    } catch (e) {
      msg.textContent = 'Önizleme oluşturulamadı: ' + (e && e.message || e) + '. Diğer işlemler etkilenmez.';
      box.dataset.state = 'hata';
    }
  }
  busy = false;
  if (document.querySelector('.sc-preview[data-reload="1"]')) setTimeout(() => location.reload(), 900);
}

function enqueue(box) {
  if (!box || queue.includes(box)) return;
  queue.push(box);
  pump();
}

document.addEventListener('submit', async ev => {
  const form = ev.target;
  if (!form.classList.contains('sc-form')) return;
  ev.preventDefault();
  const btn = form.querySelector('.sc-btn');
  btn.disabled = true;
  try {
    const r = await fetch(form.action, {method: 'POST', body: new FormData(form), headers: {'X-Requested-With': 'fetch'}});
    const j = await r.json();
    if (!r.ok || !j.ok) throw new Error(j.msg || 'İşlem yapılamadı');
    btn.textContent = j.label;
    btn.classList.toggle('on', j.on);
    btn.classList.toggle('ghost', !j.on);
    btn.setAttribute('aria-pressed', j.on ? 'true' : 'false');
    const cell = form.closest('.sc');
    const box = cell.querySelector('.sc-preview');
    const any = [...cell.querySelectorAll('.sc-btn')].some(b => b.classList.contains('on'));
    box.hidden = !any;
    if (any && (j.preview === 'gerekli')) {
      box.innerHTML = '<span class="sc-wait">Önizleme hazırlanıyor…</span>';
      enqueue(box);
    } else if (any && j.preview === 'yok') {
      box.textContent = 'Final PDF yüklenmemiş; görsel oluşturulamaz.';
    }
  } catch (e) {
    form.submit();   // betik yolunda sorun olursa normal gönderim
  } finally {
    btn.disabled = false;
  }
});

document.addEventListener('change', async ev => {
  const sel = ev.target;
  if (!sel.classList.contains('sc-page')) return;
  const form = sel.form;
  const r = await fetch(form.action, {method: 'POST', body: new FormData(form), headers: {'X-Requested-With': 'fetch'}});
  if (r.ok) {
    const img = form.querySelector('.sc-thumb');
    if (img) img.src = img.src.replace(/\/\d+-k\.jpg/, `/${sel.value}-k.jpg`);
  } else {
    form.submit();
  }
});

document.addEventListener('click', ev => {
  if (ev.target.classList.contains('sc-retry')) {
    const box = ev.target.closest('.sc-preview');
    box.innerHTML = '<span class="sc-wait">Yeniden deneniyor…</span>';
    enqueue(box);
  }
});

// Seçilmiş ama önizlemesi olmayan projeler bu sayfa açıkken sırayla hazırlanır (bir kez üretilir, saklanır).
document.querySelectorAll('.sc-preview[data-state="gerekli"]').forEach(enqueue);

// Sergi bağlantısını panoya kopyala.
document.addEventListener('click', async ev => {
  const b = ev.target.closest('[data-copy]');
  if (!b) return;
  try { await navigator.clipboard.writeText(b.dataset.copy); }
  catch (e) { const i = b.previousElementSibling; if (i && i.select) { i.select(); document.execCommand('copy'); } }
  const old = b.textContent;
  b.textContent = 'Kopyalandı ✓';
  setTimeout(() => { b.textContent = old; }, 1600);
});
