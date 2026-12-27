/* MODULUS · puanlama formu (Konuk jüri, Final, Bağımsız görevlerim).
   - Canlı puan: Σ(ağırlık × düzey)/4. Varsa yürütücü payı ve konukların ortalaması kullanılır.
     Pay bildirmeyen eski formlarda eşit ağırlık korunur. Gösterim tek ondalık, yarım yukarı.
   - Otomatik kayıt: her seçim önce bu cihazda (kullanıcı + stüdyo + görüş + konuk anahtarıyla) saklanır,
     sonra sunucuya kişisel taslak olarak gönderilir. Sunucu doğrulayınca "Kaydedildi", bağlantı yoksa
     "Cihazda bekliyor". Taslak yalnızca o kullanıcınındır; aynı cihazda başka hesap göremez.
   - Kayıt kilitlendiyse ya da başka yürütücü değiştirdiyse sunucu taslağı reddeder; eski taslak üzerine yazılmaz. */
(function () {
  "use strict";
  const r1 = x => Math.floor(x * 10 + 0.5 + 1e-9) / 10;
  const fmt = v => String(r1(v)).replace(".", ",");
  const hhmm = () => new Date().toLocaleTimeString("tr-TR", {hour: "2-digit", minute: "2-digit"});
  // v0.5 öncesi anahtarlar kullanıcıya göre ayrılmıyordu: aynı cihazdaki başka hesaba taslak sızabiliyordu. Silinir.
  try {
    Object.keys(localStorage).filter(k => k.startsWith("modulus:") && !k.startsWith("modulus:v2:")).forEach(k => localStorage.removeItem(k));
  } catch (e) { /* localStorage kapalı olabilir */ }

  function init(form) {
    const uid = form.dataset.uid, cid = form.dataset.cid, rid = form.dataset.rid, kind = form.dataset.kind;
    const locked = form.dataset.locked === "1";
    const csrf = form.querySelector("input[name=csrf]").value;
    const radios = [...form.querySelectorAll("input[type=radio][data-member]")];
    const members = [...new Set([...form.querySelectorAll("[data-member]")].map(x => x.dataset.member))];
    const nCrit = new Set(radios.filter(r => r.dataset.member === members[0]).map(r => r.dataset.i)).size;
    const allMsg = form.querySelector(".savestate-all");
    const gidOf = m => m === "" ? "0" : m.replace(/^g/, "").replace(/_$/, "");
    const keyOf = m => `modulus:v2:u${uid}:c${cid}:r${rid}:g${gidOf(m)}:db${document.body.dataset.instance}`;
    const baseOf = m => { const b = form.querySelector(`[data-base="${m}"]`); return b ? b.value : ""; };
    const stateEl = m => form.querySelector(`.savestate[data-state="${m}"]`);
    const setState = (m, text, cls) => { const s = stateEl(m); if (s) { s.textContent = text; s.className = "savestate small " + (cls || ""); } };
    const say = (text, bad) => { if (allMsg) { allMsg.textContent = text; allMsg.style.color = bad ? "var(--clay-ink)" : ""; } };

    const collect = m => {
      const d = {k: {}, note: "", st: ""};
      radios.filter(r => r.dataset.member === m && r.checked).forEach(r => d.k[r.dataset.i] = r.value);
      const n = form.querySelector(`[data-note][data-member="${m}"]`); if (n) d.note = n.value.trim();
      const st = form.querySelector(`[data-st][data-member="${m}"]`); if (st && st.checked) d.st = "katilmadi";
      return d;
    };
    const apply = (m, d) => {
      radios.filter(r => r.dataset.member === m).forEach(r => r.checked = d.k && d.k[r.dataset.i] === r.value);
      const n = form.querySelector(`[data-note][data-member="${m}"]`); if (n) n.value = d.note || "";
      const st = form.querySelector(`[data-st][data-member="${m}"]`); if (st) st.checked = d.st === "katilmadi";
    };
    const scoreOf = m => {
      const ch = radios.filter(r => r.dataset.member === m && r.checked);
      if (ch.length !== nCrit) return null;
      return ch.reduce((a, r) => a + (+r.dataset.w) * (+r.value), 0) / 4;
    };

    function update() {
      members.forEach(m => {
        const d = collect(m), off = d.st === "katilmadi";
        form.querySelectorAll(`[data-col="${m}"]`).forEach(td => td.classList.toggle("col-off", off));
        const cell = form.querySelector(`[data-score="${m}"]`);
        const s = scoreOf(m), n = Object.keys(d.k).length;
        if (cell) cell.textContent = off ? "Katılmadı" : s !== null ? fmt(s) : (n ? "eksik ölçüt" : "–");
        const note = form.querySelector(`[data-note][data-member="${m}"]`);
        if (note) {
          const need = !off && radios.some(r => r.dataset.member === m && r.checked && r.dataset.crit === "1" && +r.value < 2);
          note.placeholder = need ? "Gerekçe gerekli" : ""; note.classList.toggle("need", need && !note.value.trim());
        }
      });
      const total = form.querySelector("[data-total]");
      if (total) {
        const own = scoreOf("");
        const fixed = [...form.querySelectorAll("[data-fixed-score]")].map(x => +x.dataset.fixedScore);
        const share = form.dataset.teacherWeight === undefined ? 1 / (1 + fixed.length) : Number(form.dataset.teacherWeight) / 100;
        const guests = fixed.length ? fixed.reduce((a, b) => a + b, 0) / fixed.length : 0;
        total.textContent = own === null ? "–" : fmt(fixed.length ? own * share + guests * (1 - share) : own);
      }
    }

    // ---- otomatik kayıt
    const timers = {};
    function store(m) {
      const rec = {data: collect(m), ts: Date.now(), base: baseOf(m)};
      try { localStorage.setItem(keyOf(m), JSON.stringify(rec)); } catch (e) {}
      setState(m, "Cihazda bekliyor", "pending");
      clearTimeout(timers[m]); timers[m] = setTimeout(() => sync(m), 500);
    }
    async function sync(m) {
      let rec; try { rec = JSON.parse(localStorage.getItem(keyOf(m)) || "null"); } catch (e) { rec = null; }
      if (!rec) return;
      const fd = new FormData();
      fd.append("csrf", csrf); fd.append("rid", rid); fd.append("gid", gidOf(m));
      fd.append("data", JSON.stringify(rec.data)); fd.append("base", rec.base || "");
      let res;
      try { res = await fetch(form.dataset.draftUrl, {method: "POST", body: fd, credentials: "same-origin", headers: {"X-CSRFToken": csrf}}); }  // başlık Django içindir; Flask yok sayar
      catch (e) { setState(m, "Cihazda bekliyor (bağlantı yok)", "pending"); return; }
      let j = {}; try { j = await res.json(); } catch (e) {}
      const now = JSON.parse(localStorage.getItem(keyOf(m)) || "null");
      if (res.ok && j.ok) {
        if (now && now.ts === rec.ts) localStorage.removeItem(keyOf(m));  // arada yeni seçim yoksa
        setState(m, "Kaydedildi " + hhmm(), "ok");
      } else if (res.status === 409) {
        localStorage.removeItem(keyOf(m));  // eski taslak güncel kaydın üzerine yazılmaz
        setState(m, "Uygulanmadı", "err");
        say((j.msg || "Kayıt değişti.") + " ", true);
        if (allMsg && !allMsg.querySelector("a")) { const a = document.createElement("a"); a.href = location.href; a.textContent = "Güncel kaydı yükle"; allMsg.append(a); }
      } else if (res.status === 302 || res.redirected || res.status === 401 || res.status === 403) {
        setState(m, "Cihazda bekliyor (oturum kapalı)", "pending");
      } else {
        setState(m, "Cihazda bekliyor", "pending");
      }
    }
    const flush = () => members.forEach(m => { if (localStorage.getItem(keyOf(m))) sync(m); });

    if (!locked) {
      // Sayfa kapanıp açıldıysa: bu kullanıcının bu cihazda bekleyen, sunucudakinden yeni taslağı geri gelir.
      const posted = document.querySelector(".flash") && form.querySelector(".colbad");
      members.forEach(m => {
        let rec; try { rec = JSON.parse(localStorage.getItem(keyOf(m)) || "null"); } catch (e) { rec = null; }
        if (!rec) return;
        const s = stateEl(m), sts = s && s.dataset.ts ? Date.parse(s.dataset.ts.replace(" ", "T") + "Z") : 0;
        if ((rec.base || "") !== baseOf(m) || (sts && rec.ts <= sts)) { localStorage.removeItem(keyOf(m)); return; }
        if (!posted) apply(m, rec.data);
        setState(m, "Cihazda bekliyor", "pending");
      });
      form.addEventListener("change", e => { const m = e.target.dataset.member; if (m !== undefined) { update(); store(m); } });
      form.addEventListener("input", e => { if (e.target.matches("[data-note]")) { update(); store(e.target.dataset.member); } });
      window.addEventListener("online", flush);
      setInterval(() => { if (navigator.onLine) flush(); }, 15000);
      flush();
    }

    form.addEventListener("submit", e => {
      const b = e.submitter;
      const act = b ? b.value : "";
      if (!navigator.onLine && act !== "draft") {
        e.preventDefault();
        say("Bağlantı yok: onay gönderilemedi. Seçimleriniz bu cihazda bekliyor; bağlantı gelince yeniden deneyin.", true);
        return;
      }
      if (act === "confirm" && (kind === "final" || kind === "ext")) {
        update();
        const own = scoreOf(""), fixed = form.querySelectorAll("[data-fixed-score]").length;
        let msg;
        if (kind === "final") {
          const w = form.dataset.waiting;
          msg = `${form.dataset.student} (No ${form.dataset.number})\n` +
                `Hesaba katılan üye: ${1 + fixed} (yürütücü${fixed ? " + " + fixed + " konuk" : ""})\n` +
                `Ekip puanı: ${form.querySelector("[data-total]").textContent}\n` +
                (w ? `\nKonuk kaydı bekleniyor: ${w}. Kilitlenemez.\n` : "") +
                "\nYürütücü ve konuk puanları birlikte kilitlenecek ve değiştirilemeyecek. Onaylıyor musunuz?";
        } else {
          msg = `${form.dataset.student}${form.dataset.number ? ` (No ${form.dataset.number})` : ""}\nGörüşünüz: ${own === null ? "eksik" : fmt(own)} puan\n\n` +
                "Görüş kilitlenecek ve değiştirilemeyecek. Onaylıyor musunuz?";
        }
        if (!confirm(msg)) { e.preventDefault(); return; }
      }
      members.forEach(m => { clearTimeout(timers[m]); if (act !== "draft") try { localStorage.removeItem(keyOf(m)); } catch (x) {} });
    });
    update();
  }
  document.querySelectorAll("form[data-score]").forEach(init);
})();
