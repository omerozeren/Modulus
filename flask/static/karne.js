(() => {
  const all = (s,root=document) => [...root.querySelectorAll(s)];
  const norm = s => s.toLocaleLowerCase("tr").trim();
  const kind = document.querySelector("#k-kind");
  if(kind) kind.onchange=()=>all("[data-example]").forEach(x=>x.hidden=x.dataset.example!==kind.value);
  all("[data-table]").forEach(input=>{
    const status = document.querySelector("[data-status]");
    const filter=()=>all("#"+input.dataset.table+" tbody tr").forEach(tr=>{
      tr.hidden=!norm(tr.dataset.searchtext||"").includes(norm(input.value)) ||
        !!(status?.value && !tr.dataset.keys?.split(" ").includes(status.value));
    });
    input.oninput=filter;
    if(status) status.onchange=filter;
  });
  all("[data-show-empty]").forEach(b=>b.onclick=()=>{
    all(".k-empty").forEach(tr=>tr.hidden=false);
    b.closest("tr").remove();
  });
  document.addEventListener("click",e=>all(".k-download[open]").forEach(d=>{if(!d.contains(e.target))d.open=false;}));
  all("[data-href]").forEach(tr=>tr.onclick=e=>{
    if(!e.target.closest("input,a,button")) location.href=tr.dataset.href;
  });
  all("[data-find]").forEach(inp=>inp.oninput=()=>{
    all("label",inp.parentNode).forEach(l=>l.hidden=!norm(l.textContent).includes(norm(inp.value)));
  });
  function sync(){
    const jobs=new Map();
    all(".k-staff").forEach(box=>{
      let chosen=all("input:checked",box);
      const names=chosen.map(c=>c.parentNode.childNodes[1].textContent.split(" · ")[0].trim());
      box.querySelector("summary").textContent=names.join(", ")||"Yürütücü seç";
      const tr=box.closest("[data-group]");
      if(!tr)return;
      const n=Math.max(1,names.length);
      for(const [i,input] of all("input[type=number]",tr).entries()){
        input.placeholder=n*Number(document.querySelector(i?"[name=high]":"[name=target]").value);
      }
      chosen.forEach((c,i)=>{
        if(!jobs.has(c.value))jobs.set(c.value,{name:names[i],groups:[]});
        jobs.get(c.value).groups.push(tr.dataset.group);
      });
    });
    all(".k-section").forEach(el=>el.querySelector("[data-count]").textContent=" · "+all("input:checked",el).length+" yürütücü");
    const display=document.querySelector("#k-jobs");
    if(display)display.textContent=[...jobs.values()].filter(x=>x.groups.length>1).map(x=>x.name+" · "+x.groups.join(" / ")).join("  |  ");
  }
  all(".k-staff input[type=checkbox],#planning [name=target],#planning [name=high]").forEach(inp=>inp.onchange=sync);
  sync();
})();

(() => {
  for (const button of document.querySelectorAll("[data-open]")) {
    const dialog = button.form.querySelector("dialog");
    button.onclick = () => dialog.showModal();
    dialog.querySelector("[data-cancel]").onclick = () => dialog.close();
  }
  const plan = document.querySelector("#planning");
  if (!plan) return;
  const message = document.querySelector("#draft-status");
  const saved = JSON.parse(document.querySelector("#saved-plan").textContent);
  const undo = plan.querySelector("[value=discard]");
  const fields = [...plan.querySelectorAll("input[name]:not([type=hidden])")];
  const show = text => {
    message.textContent = text;
    undo.hidden = false;
  };
  if (saved) {
    if (saved.base === plan.dataset.draft) {
      for (const input of fields) {
        const data = saved.fields[input.name] || [];
        if (input.type === "checkbox") input.checked = data.includes(input.value);
        else if (data.length) input.value = data[0];
      }
      plan.querySelector(".k-staff input[type=checkbox]")?.dispatchEvent(new Event("change"));
      show("Taslak geri yüklendi. Uygulamak için planı kaydedin.");
    } else {
      show("Plan değişti. Eski taslağı uygulamadan önce seçimleri kontrol edin.");
    }
  }
  let dirty = false, sending, leaving = false, timer;
  async function flush() {
    clearTimeout(timer);
    if (sending) await sending;
    if (!dirty) return true;
    const payload = new URLSearchParams(new FormData(plan));
    payload.set("act", "draft");
    dirty = false;
    let conflict = false;
    sending = fetch(location.href, {method:"POST",body:payload,keepalive:true})
      .then(r => { conflict = r.status === 409; return r.status === 204; }).catch(() => false);
    const ok = await sending;
    sending = null;
    if (!ok) {
      dirty = true;
      show(conflict ? "Stüdyo veya dönem planı değişti. Taslak kaydedilmedi. Seçimlerinizi not edip sayfayı yenileyin."
                    : "Taslak kaydedilemedi. Bağlantıyı kontrol edin.");
      return false;
    }
    if (dirty) return flush();
    show("Taslak saklandı. Uygulamak için planı kaydedin.");
    return true;
  }
  for (const el of fields) el.addEventListener("input", () => {
    dirty = true;
    show("Taslak saklanıyor…");
    clearTimeout(timer);
    timer = setTimeout(flush, 300);
  });
  document.addEventListener("click", async e => {
    const dest = e.target.closest("a[href],tr[data-href]");
    if (!dest || (!dirty && !sending) || e.ctrlKey || e.metaKey || e.target.closest("input,button")) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (await flush()) location.href = dest.href || dest.dataset.href;
  },true);
  document.addEventListener("submit", async e => {
    if (leaving) return;
    const form = e.target, button = e.submitter;
    if (form===plan && button?.value==="discard") {
      clearTimeout(timer);
      leaving=true;
      return;
    }
    if (!dirty && !sending) return;
    e.preventDefault();
    if (await flush()) {
      leaving = true;
      form.requestSubmit(button || undefined);
    }
  },true);
  window.addEventListener("beforeunload", e => {
    if (!leaving && (dirty || sending)) {
      flush();
      e.preventDefault();
      e.returnValue = true;
    }
  });
})();
