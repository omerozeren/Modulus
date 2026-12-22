// MODULUS v0.9 · Final PDF'inden sergi/bülten önizleme görselleri (yalnızca yetkili hocanın tarayıcısında).
// pdf.js (Mozilla, Apache-2.0) sayfaları çizer; oran korunur, pafta kırpılmaz. Her sayfa için büyük görüntüleme
// (uzun kenar 2400 px) ve galeri (uzun kenar 800 px) JPEG'i üretilir ve sunucuya bir kez yüklenir.
import * as pdfjsLib from './pdfjs/pdf.min.mjs';

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL('./pdfjs/pdf.worker.min.mjs', import.meta.url).href;

export const LARGE = 2400, SMALL = 800;

function toBlob(canvas, quality) {
  return new Promise((ok, fail) => canvas.toBlob(b => b ? ok(b) : fail(new Error('Görsel oluşturulamadı')),
                                                 'image/jpeg', quality));
}

// Türkçe büyük/küçük harf ve aksan farkı olmadan karşılaştırma için.
export function normalize(s) {
  return (s || '').toLocaleLowerCase('tr').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/ı/g, 'i').replace(/[^a-z0-9]+/g, ' ').trim();
}

// data: ArrayBuffer. onPage({page, big, thumb, width, height, text}) her sayfada çağrılır (await edilir).
export async function renderPdf(data, {maxPages = 24, large = LARGE, small = SMALL, onPage} = {}) {
  const pdf = await pdfjsLib.getDocument({data, isEvalSupported: false}).promise;
  const pages = Math.min(pdf.numPages, maxPages);
  try {
    for (let i = 1; i <= pages; i++) {
      const page = await pdf.getPage(i);
      const base = page.getViewport({scale: 1});
      const viewport = page.getViewport({scale: large / Math.max(base.width, base.height)});
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(viewport.width));
      canvas.height = Math.max(1, Math.round(viewport.height));
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff';                       // şeffaf alan JPEG'de siyah olmasın
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      await page.render({canvasContext: ctx, viewport, background: '#ffffff'}).promise;
      const big = await toBlob(canvas, 0.86);
      const k = small / Math.max(canvas.width, canvas.height);
      const t = document.createElement('canvas');
      t.width = Math.max(1, Math.round(canvas.width * k));
      t.height = Math.max(1, Math.round(canvas.height * k));
      const tctx = t.getContext('2d');
      tctx.imageSmoothingEnabled = true;
      tctx.imageSmoothingQuality = 'high';
      tctx.drawImage(canvas, 0, 0, t.width, t.height);
      const thumb = await toBlob(t, 0.82);
      let text = '';
      try { text = (await page.getTextContent()).items.map(x => x.str).join(' '); } catch (e) { /* metin yok */ }
      await onPage({page: i, big, thumb, width: canvas.width, height: canvas.height,
                    thumbWidth: t.width, thumbHeight: t.height, text});
      page.cleanup();
      canvas.width = canvas.height = 0;
      t.width = t.height = 0;
    }
    return {pages, total: pdf.numPages};
  } finally {
    await pdf.destroy();
  }
}

// Kişisel bilgi uyarısı: PDF metninde öğrenci numarası ya da adı soyadı geçiyor mu?
export function identityWarning(texts, number, name) {
  const hits = [];
  const no = (number || '').trim();
  const nm = normalize(name);
  texts.forEach((t, i) => {
    const n = normalize(t);
    const found = [];
    const flat = n.replace(/ /g, '');
    if (no.length >= 4 && ((' ' + n + ' ').includes(' ' + no + ' ') || (no.length >= 6 && flat.includes(no)))) {
      found.push('öğrenci numarası');
    }
    if (nm && nm.includes(' ') && (' ' + n + ' ').includes(' ' + nm + ' ')) found.push('adı soyadı');
    if (found.length) hits.push(`${i + 1}. sayfada ${found.join(' ve ')}`);
  });
  return hits.length ? 'PDF metninde kişisel bilgi olabilir: ' + hits.join('; ') + '. Yayından önce kontrol edin.' : '';
}

// Sunucuyla konuşan tam akış: durum → PDF indir → çiz → yükle → bitti.
export async function buildPreviews(statusUrl, csrf, onProgress = () => {}) {
  const st = await (await fetch(statusUrl, {headers: {'X-Requested-With': 'fetch'}})).json();
  if (st.state !== 'gerekli' && st.state !== 'hata') return st;
  const base = statusUrl.replace(/\/durum$/, '');
  const post = async (path, fields, file) => {
    const fd = new FormData();
    fd.append('csrf', csrf);
    for (const [k, v] of Object.entries(fields)) fd.append(k, v);
    if (file) fd.append('file', file, 'sayfa.jpg');
    const r = await fetch(base + path, {method: 'POST', body: fd, headers: {'X-Requested-With': 'fetch', 'X-CSRFToken': csrf}});
    const j = await r.json().catch(() => ({ok: false, msg: 'Sunucu yanıtı okunamadı'}));
    if (!r.ok || !j.ok) throw new Error(j.msg || 'Yükleme başarısız');
    return j;
  };
  try {
    onProgress('PDF indiriliyor…');
    const resp = await fetch(st.pdf);
    if (!resp.ok) throw new Error('Final PDF açılamadı');
    const data = await resp.arrayBuffer();
    const texts = [];
    const res = await renderPdf(data, {maxPages: st.max_pages, onPage: async p => {
      onProgress(`Önizleme hazırlanıyor… ${p.page}. sayfa`);
      texts.push(p.text);
      await post('/sayfa', {sha: st.sha, page: p.page, size: 'b'}, p.big);
      await post('/sayfa', {sha: st.sha, page: p.page, size: 'k'}, p.thumb);
    }});
    let warning = identityWarning(texts, st.number, st.name);
    if (res.total > res.pages) warning = (warning ? warning + ' ' : '') + `PDF ${res.total} sayfa; ilk ${res.pages} sayfa kullanıldı.`;
    return await post('/bitti', {sha: st.sha, pages: res.pages, warning});
  } catch (e) {
    try { await post('/bitti', {sha: st.sha, pages: 0, error: String(e && e.message || e).slice(0, 200)}); } catch (_) {}
    throw e;
  }
}
