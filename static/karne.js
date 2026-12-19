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
