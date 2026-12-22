/* MODULUS · Excel mantığında liste girişi.
   Kullanım: <div class="sheet" data-kind="students" data-field="rows" data-columns='[["number","Öğrenci numarası",true],...]'
             data-rows='[...]'> bir <form> içinde. Hücreler Excel'den kopyalanıp tabloya yapıştırılır (Ctrl+V / ⌘+V),
   .xlsx/.csv yüklenir ya da tek tek yazılır. Başlık ve sütun tahmini, ad+soyad birleştirme sunucuda yapılır
   (/tablo/cozumle); kayıt formla gönderilir. Hatalı satırlar kaybolmaz, işaretlenir. */
(function () {
  "use strict";
  const csrf = () => (document.querySelector('input[name=csrf]') || {}).value || "";
  const el = (tag, attrs, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
    }
    kids.flat().forEach(c => c != null && e.append(c));
    return e;
  };
  const NUM = /^[\p{L}\p{N}_-]{1,32}$/u, MAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/, STAFF = /^[A-Za-z0-9._-]{2,32}$/, USER = /^[a-z0-9][a-z0-9._-]{1,60}$/;
  const STATUS = {yeni: "ok", kayitli: "info", tamam: "ok", uyari: "warn", hata: "err", cikar: "info"};
  let dirtyAny = false;
  window.addEventListener("beforeunload", e => { if (dirtyAny) { e.preventDefault(); e.returnValue = ""; } });

  async function post(url, data) {
    const fd = data instanceof FormData ? data : new FormData();
    if (!(data instanceof FormData)) for (const [k, v] of Object.entries(data)) fd.append(k, v);
    if (!fd.has("csrf")) fd.append("csrf", csrf());
    const r = await fetch(url, {method: "POST", body: fd, credentials: "same-origin", headers: {"X-Requested-With": "fetch", "X-CSRFToken": csrf()}});  // CSRF başlığı Django içindir; Flask yok sayar
    let j = {};
    try { j = await r.json(); } catch (e) { j = {error: r.status === 413 ? "Dosya ya da liste çok büyük." : "Sunucu yanıtı okunamadı (" + r.status + ")."}; }
    if (!r.ok && !j.error) j.error = "İşlem tamamlanamadı (" + r.status + ").";
    return j;
  }

  class Sheet {
    constructor(root) {
      this.root = root;
      this.kind = root.dataset.kind;
      this.field = root.dataset.field || "rows";
      this.cols = JSON.parse(root.dataset.columns);
      this.fields = this.cols.map(c => c[0]);
      this.people = root.dataset.people ? JSON.parse(root.dataset.people) : null;
      this.atomic = root.hasAttribute("data-atomic");
      this.minRows = +(root.dataset.minRows || 3);
      this.rows = [];
      this.imp = null; // son yapıştırmanın ham tablosu: sütun eşleştirmesi değişirse yeniden uygulanır
      this.form = root.closest("form");
      this.build();
      const init = root.dataset.rows ? JSON.parse(root.dataset.rows) : [];
      init.forEach(r => this.rows.push(this.makeRow(r)));
      this.pad();
      this.render();
      this.dirty = false;
    }
    makeRow(r) {
      const v = {};
      this.fields.forEach(f => v[f] = r[f] == null ? "" : String(r[f]));
      return {id: r.id || null, locked: !!r.locked, remove: !!r.remove, v, res: r._res || null};
    }
    blank(row) { return !row.id && this.fields.every(f => !row.v[f].trim()); }
    pad() {
      while (this.rows.filter(r => !r.id).length < this.minRows || !this.rows.length || !this.blank(this.rows[this.rows.length - 1]))
        this.rows.push(this.makeRow({}));
    }
    groups() {
      const sel = this.root.dataset.groupsFrom;
      if (!sel) return null;
      const other = document.querySelector(sel);
      return other && other._sheet ? [...new Set(other._sheet.rows.map(r => (r.v.group || "").trim()).filter(Boolean))] : null;
    }
    build() {
      const r = this.root;
      r._sheet = this;
      r.classList.add("sheet-ready");
      this.file = el("input", {type: "file", accept: ".xlsx,.xlsm,.csv", hidden: true, onchange: () => this.upload()});
      this.msg = el("div", {class: "sheet-msg small", role: "status", "aria-live": "polite"});
      const tools = el("div", {class: "sheet-tools row"},
        el("span", {class: "small sheet-hint", text: "Excel'de hücreleri seçip kopyalayın, tabloya tıklayıp Ctrl+V (Mac: ⌘+V) ile yapıştırın."}),
        el("button", {type: "button", class: "ghost small", text: "Excel dosyası yükle", onclick: () => this.file.click()}), this.file,
        el("button", {type: "button", class: "ghost small", text: "Satır ekle", onclick: () => { this.rows.push(this.makeRow({})); this.render(); this.focus(this.rows.length - 1, 0); }}),
        this.root.dataset.checkUrl !== "" ? el("button", {type: "button", class: "ghost small", text: "Kontrol et", onclick: () => this.check()}) : null);
      this.map = el("div", {class: "sheet-map", hidden: true});
      this.tbody = el("tbody");
      const head = el("tr", {}, el("th", {class: "num", text: "#"}), this.cols.map(c => el("th", {text: c[1] + (c[2] ? " *" : "")})), el("th", {text: "Durum"}), el("th", {"aria-label": "Satır işlemi"}));
      this.table = el("table", {class: "sheet-table"}, el("thead", {}, head), this.tbody);
      this.sum = el("div", {class: "sheet-sum small"});
      if (this.people) {
        this.dl = el("datalist", {id: "dl" + Math.random().toString(36).slice(2)},
          this.people.map(p => el("option", {value: p.name + " · " + (p.email || p.username)})));
      }
      r.append(tools, this.map, el("div", {class: "tablebox sheet-box", tabindex: "-1"}, this.table), this.sum, this.msg, this.dl || "");
      r.addEventListener("paste", e => this.onPaste(e));
      if (this.form) this.form.addEventListener("submit", e => this.onSubmit(e));
    }
    focus(i, j) {
      const tr = this.tbody.children[i];
      const inp = tr && tr.querySelectorAll("input")[j];
      if (inp) inp.focus();
    }
    // ---- doğrulama (sunucudakiyle aynı temel kurallar; kayıtlı kayıtlarla ilgili denetimi "Kontrol et" yapar)
    validate() {
      const errs = this.rows.map(() => ({}));
      const seen = {};
      const gs = this.groups();
      this.rows.forEach((row, i) => {
        if (row.remove || this.blank(row)) return;
        const e = errs[i];
        this.cols.forEach(([f, label, req]) => { if (req && !row.v[f].trim()) e[f] = label + " boş"; });
        const v = row.v;
        if (v.number && !NUM.test(v.number.trim())) e.number = "Numara yalnızca harf, rakam ve tire içerebilir";
        if (v.email && !MAIL.test(v.email.trim()) && !(this.people && USER.test(v.email.trim().toLowerCase())))
          e.email = this.people ? "E-posta geçersiz (ya da kayıtlı bir kullanıcı adı yazın)" : "E-posta geçersiz";
        if (v.staff_no && !STAFF.test(v.staff_no.trim())) e.staff_no = "Personel no geçersiz";
        if (gs && v.group && v.group.trim() && !gs.some(g => g.toLocaleLowerCase("tr") === v.group.trim().toLocaleLowerCase("tr")))
          e.group = "'" + v.group.trim() + "' adlı grup yukarıdaki tabloda yok";
        ["number", "email", "staff_no"].forEach(f => {
          const k = (v[f] || "").trim().toLocaleLowerCase("tr");
          if (!k) return;
          const key = f + ":" + k;
          if (key in seen) { e[f] = e[f] || "Listede iki kez var"; errs[seen[key]][f] = errs[seen[key]][f] || "Listede iki kez var"; }
          else seen[key] = i;
        });
      });
      return errs;
    }
    render() {
      const errs = this.validate();
      this.tbody.textContent = "";
      let nNew = 0, nErr = 0, nOld = 0, nRem = 0, n = 0;
      this.rows.forEach((row, i) => {
        const e = Object.assign({}, row.res && row.res.status === "hata" ? row.res.errors : {}, errs[i]);
        const empty = this.blank(row);
        const tr = el("tr", {class: (row.remove ? "removed " : "") + (row.id ? "existing" : "")});
        tr.append(el("td", {class: "num small", text: empty ? "" : String(++n)}));
        this.fields.forEach((f, j) => {
          const ro = row.id && f === "number";
          const inp = el("input", {type: "text", value: row.v[f], readonly: ro, spellcheck: "false",
            "aria-label": this.cols[j][1] + " " + (i + 1), autocomplete: "off", inputmode: f === "email" ? "email" : null,
            list: f === "name" && this.dl ? this.dl.id : null});
          inp.addEventListener("input", () => this.edit(i, f, inp));
          inp.addEventListener("change", () => this.pick(i, f, inp));
          inp.addEventListener("keydown", ev => this.key(ev, i, j));
          const td = el("td", {class: e[f] ? "err" : "", title: e[f] || (ro ? "Kayıtlı numara değiştirilemez" : "")}, inp);
          tr.append(td);
        });
        const msgs = Object.values(errs[i]);
        let st = "", cls = "";
        if (row.remove) { st = row.id ? "Silinecek" : ""; cls = "info"; nRem++; }
        else if (msgs.length) { st = msgs.join("; "); cls = "err"; nErr++; }
        else if (row.res) { st = row.res.msg; cls = STATUS[row.res.status] || ""; if (row.res.status === "hata") nErr++; }
        else if (row.id) { st = "Kayıtlı"; cls = "info"; nOld++; }
        else if (!empty) { st = "Yeni"; cls = "ok"; nNew++; }
        tr.append(el("td", {class: "sheet-status " + cls, text: st}));
        const del = row.id
          ? el("button", {type: "button", class: "ghost small", disabled: row.locked && !row.remove, title: row.locked ? "Notu ya da dosyası olan öğrenci çıkarılamaz; devamsız işaretleyin." : "",
              text: row.remove ? "Geri al" : "Sil", onclick: () => { row.remove = !row.remove; row.res = null; this.changed(); }})
          : el("button", {type: "button", class: "ghost small", text: "Sil", "aria-label": "Satırı sil",
              onclick: () => { this.rows.splice(i, 1); this.pad(); this.changed(); }});
        tr.append(el("td", {}, empty && !row.id ? "" : del));
        this.tbody.append(tr);
      });
      const parts = [];
      if (nOld) parts.push(nOld + " kayıtlı");
      if (nNew) parts.push(nNew + " yeni");
      if (nRem) parts.push(nRem + " silinecek");
      if (nErr) parts.push(nErr + " satırda düzeltilecek hücre (kırmızı)");
      this.sum.textContent = parts.join(" · ");
      this.errCount = nErr;
    }
    changed() { this.dirty = true; dirtyAny = true; this.render(); }
    edit(i, f, inp) {
      const row = this.rows[i];
      row.v[f] = inp.value; row.res = null; this.dirty = dirtyAny = true;
      const wasLast = i === this.rows.length - 1;
      // Hücre içeriği değişince yalnızca işaretleri güncelle (yazarken odak kaybolmasın)
      const errs = this.validate();
      [...this.tbody.children].forEach((tr, k) => {
        const tds = tr.querySelectorAll("td");
        this.fields.forEach((ff, j) => { const msg = (errs[k] || {})[ff]; tds[j + 1].className = msg ? "err" : ""; tds[j + 1].title = msg || ""; });
        const msgs = Object.values(errs[k] || {}), r = this.rows[k], st = tds[tds.length - 2];
        if (!r || r.remove) return;
        st.className = "sheet-status " + (msgs.length ? "err" : r.res ? (STATUS[r.res.status] || "") : r.id ? "info" : this.blank(r) ? "" : "ok");
        st.textContent = msgs.length ? msgs.join("; ") : r.res ? r.res.msg : r.id ? "Kayıtlı" : this.blank(r) ? "" : "Yeni";
      });
      if (wasLast && !this.blank(row)) { this.rows.push(this.makeRow({})); this.render(); this.focus(i, this.fields.indexOf(f)); const inp2 = this.tbody.children[i].querySelectorAll("input")[this.fields.indexOf(f)]; inp2.setSelectionRange(inp2.value.length, inp2.value.length); }
    }
    pick(i, f, inp) {
      // Hoca listesinden seçim: "Ad Soyad · e-posta" → ad ve e-posta hücreleri dolar (hesap yeniden açılmaz)
      if (f !== "name" || !this.people) return;
      const p = this.people.find(p => p.name + " · " + (p.email || p.username) === inp.value);
      if (p) { this.rows[i].v.name = p.name; if ("email" in this.rows[i].v) this.rows[i].v.email = p.email || p.username; this.changed(); this.focus(i + 1 < this.rows.length ? i + 1 : i, 0); }
      else this.render();
    }
    key(ev, i, j) {
      if (ev.key === "Enter" || (ev.key === "ArrowDown" && !ev.altKey)) {
        ev.preventDefault();
        if (i + 1 >= this.rows.length) { this.rows.push(this.makeRow({})); this.render(); }
        this.focus(i + 1, j);
      } else if (ev.key === "ArrowUp" && i > 0) { ev.preventDefault(); this.focus(i - 1, j); }
    }
    // ---- yapıştırma ve dosya
    onPaste(e) {
      const text = (e.clipboardData || window.clipboardData).getData("text/plain") || "";
      const t = text.replace(/\r?\n$/, "");
      if (!t.includes("\t") && !t.includes("\n")) return; // tek hücre: olağan yapıştırma
      e.preventDefault();
      this.importFrom({text: text});
    }
    upload() {
      const f = this.file.files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      this.importFrom(fd);
      this.file.value = "";
    }
    async importFrom(data, keepRange) {
      this.say("Okunuyor…");
      const fd = data instanceof FormData ? data : (() => { const x = new FormData(); for (const [k, v] of Object.entries(data)) x.append(k, v); return x; })();
      fd.append("kind", this.kind);
      const gs = this.groups();
      if (gs) fd.append("groups", JSON.stringify(gs));
      const j = await post("/tablo/cozumle", fd);
      if (j.error) { this.say(j.error, true); return; }
      if (!j.rows.length) { this.say("Yapıştırılan alanda veri bulunamadı.", true); return; }
      let start;
      if (keepRange && this.imp) {
        this.rows.splice(this.imp.start, this.imp.count);
        start = this.imp.start;
      } else {
        this.rows = this.rows.filter(r => !this.blank(r));
        start = this.rows.length;
      }
      const fresh = j.rows.map(r => this.makeRow(r));
      this.rows.splice(start, 0, ...fresh);
      this.imp = {grid: j.grid, roles: j.roles, header: j.header, start, count: fresh.length, labels: j.role_labels};
      this.pad();
      this.changed();
      this.showMap();
      this.say(fresh.length + " satır aktarıldı" + (j.header ? " (ilk satır başlık olarak algılandı)" : "") + ". Kontrol edip kaydedin.");
    }
    showMap() {
      const m = this.imp;
      this.map.textContent = "";
      if (!m || !m.grid.length) { this.map.hidden = true; return; }
      const allowed = ["skip", ...this.fields.filter(f => f !== "name"), ...(this.fields.includes("name") ? ["name", "first", "last"] : [])];
      const sel = m.roles.map((role, k) => el("select", {"aria-label": (k + 1) + ". sütun", onchange: () => this.remap()},
        allowed.map(a => el("option", {value: a, selected: a === role}, m.labels[a]))));
      this.mapSel = sel;
      this.mapHead = el("input", {type: "checkbox", checked: m.header, onchange: () => this.remap()});
      const sample = m.grid.slice(0, 3);
      const t = el("table", {class: "sheet-sample"},
        el("thead", {}, el("tr", {}, sel.map(s => el("th", {}, s)))),
        el("tbody", {}, sample.map((r, k) => el("tr", {class: k === 0 && m.header ? "hdr" : ""}, r.map(c => el("td", {text: c}))))));
      this.map.append(
        el("p", {class: "small", text: "Sütunlar şöyle eşleştirildi. Yanlışsa sütunun üstündeki seçimi değiştirin; tablo hemen güncellenir. Ayrı “Ad” ve “Soyad” sütunları birleştirilir."}),
        el("div", {class: "tablebox"}, t),
        el("label", {class: "small row", style: "gap:6px;margin-top:6px"}, this.mapHead, "İlk satır sütun başlığı"),
        el("button", {type: "button", class: "ghost small", text: "Eşleştirmeyi gizle", onclick: () => { this.map.hidden = true; }}));
      this.map.hidden = false;
    }
    remap() {
      const roles = this.mapSel.map(s => s.value);
      this.importFrom({grid: JSON.stringify(this.imp.grid), roles: JSON.stringify(roles), header: this.mapHead.checked ? "1" : "0"}, true);
    }
    say(text, bad) { this.msg.textContent = text; this.msg.className = "sheet-msg small" + (bad ? " bad-msg" : ""); }
    // ---- kontrol ve kayıt
    payload() {
      return this.rows.filter(r => r.id || !this.blank(r)).map(r => Object.assign({}, r.v, r.id ? {id: r.id} : {}, r.remove ? {remove: 1} : {}));
    }
    async check() {
      const url = this.root.dataset.checkUrl || (this.form && this.form.action);
      if (!url) return;
      const fd = new FormData(this.form);
      fd.set(this.field, JSON.stringify(this.payload()));
      fd.set("dry", "1");
      if (this.root.dataset.act) fd.set("act", this.root.dataset.act);
      this.say("Kontrol ediliyor…");
      const j = await post(url, fd);
      if (j.error) { this.say(j.error, true); return; }
      const sent = this.rows.filter(r => r.id || !this.blank(r));
      sent.forEach((r, k) => { r.res = j.results[k] || null; });
      this.render();
      const bad = j.results.filter(x => x.status === "hata").length;
      this.say(bad ? bad + " satır kaydedilemeyecek (kırmızı). Düzeltin ya da yine de kaydedin: hatasız satırlar kaydedilir, hatalılar tabloda kalır."
                   : "Kontrol tamam. Kaydedebilirsiniz; henüz hiçbir şey kaydedilmedi.");
    }
    onSubmit(e) {
      if (e.submitter && e.submitter.form !== this.form) return;
      const errs = this.validate().filter((x, i) => Object.keys(x).length && !this.rows[i].remove).length;
      if (errs && this.atomic) {
        e.preventDefault(); this.render();
        this.say(errs + " satırda kırmızı işaretli hücre var. Düzeltmeden kaydedilemez; girdikleriniz korunuyor.", true);
        return;
      }
      if (errs && !confirm(errs + " satırda hatalı hücre var. Hatasız satırlar kaydedilecek, hatalılar tabloda kalacak. Devam edilsin mi?")) { e.preventDefault(); return; }
      let h = this.form.querySelector('input[type=hidden][name="' + this.field + '"]');
      if (!h) { h = el("input", {type: "hidden", name: this.field}); this.form.append(h); }
      h.value = JSON.stringify(this.payload());
      dirtyAny = false;
    }
  }

  // Açılır listede arama: <select data-search> üstüne bir arama kutusu ekler.
  function searchable(sel) {
    const box = el("input", {type: "search", class: "select-search", placeholder: "Ara: ad ya da e-posta…", "aria-label": "Listede ara"});
    const opts = [...sel.options];
    box.addEventListener("input", () => {
      const q = box.value.toLocaleLowerCase("tr").trim();
      let first = null;
      opts.forEach(o => { const ok = !q || o.text.toLocaleLowerCase("tr").includes(q) || !o.value; o.hidden = !ok; if (ok && o.value && !first) first = o; });
      if (first && sel.selectedOptions[0] && sel.selectedOptions[0].hidden) first.selected = true;
    });
    sel.before(box);
  }

  function init() {
    document.querySelectorAll(".sheet:not(.sheet-ready)").forEach(s => new Sheet(s));
    document.querySelectorAll("select[data-search]:not([data-ready])").forEach(s => { s.dataset.ready = "1"; searchable(s); });
  }
  window.ModulusSheet = {init, Sheet};
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
