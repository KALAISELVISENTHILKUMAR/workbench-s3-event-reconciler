"use strict";
const $ = id => document.getElementById(id);
const names = {"cybersecurity":"Cybersecurity","reverse-engineering":"Reverse engineering","devsecops":"DevSecOps","networking":"Networking","cloud-computing":"Cloud computing"};
const headers = {"Content-Type":"application/json","X-Workbench":"local"};
let apps = [], selected = null, output = null, recent = [], cursor = 0;
function el(tag, content = "") { const n = document.createElement(tag); n.textContent = content; return n; }
async function api(path, opts) {
  const reply = await fetch(path, opts);
  const body = await reply.json();
  if (!reply.ok) throw new Error(body.error || "Request failed.");
  return body;
}
function catalog() {
  const query = $("search").value.trim().toLowerCase();
  const nav = $("apps"); nav.replaceChildren();
  for (const [category, name] of Object.entries(names)) {
    const list = apps.filter(a => a.category === category && (a.title + " " + a.description + " " + name).toLowerCase().includes(query));
    if (!list.length) continue;
    const group = el("div"); group.className = "nav-group"; group.append(el("h3",name));
    for (const a of list) {
      const link = el("a",a.title); link.href = "#" + a.slug;
      if (selected?.slug === a.slug) link.setAttribute("aria-current","page");
      group.append(link);
    }
    nav.append(group);
  }
  if (!nav.children.length) nav.append(el("p","No matching projects."));
}
function select() {
  const next = apps.find(a => "#" + a.slug === location.hash) || null;
  if (selected?.slug !== next?.slug) {
    $("input-form").reset(); $("message").textContent = ""; $("results").hidden = true; output = null;
  }
  selected = next;
  $("intro").hidden = !!next; $("work").hidden = !next;
  if (next) {
    $("title").textContent = next.title; $("domain").textContent = names[next.category];
    $("description").textContent = next.description; $("format").textContent = next.input_help;
    $("source").hidden = !/^https:\/\/devpost\.com\/software\/[a-z0-9-]+$/i.test(next.source);
    if (!$("source").hidden) $("source").href = next.source;
  }
  catalog();
}
function summarize(value, depth = 0) {
  if (depth > 3) return el("pre",JSON.stringify(value,null,2));
  if (value === null || typeof value !== "object") return el("pre",value === null ? "null" : String(value));
  if (Array.isArray(value)) {
    if (value.length === 0) return el("p","No entries.");
    const rows = value.slice(0,75);
    if (rows.every(v => v && typeof v === "object" && !Array.isArray(v))) {
      const keys = [...new Set(rows.flatMap(r => Object.keys(r)))].slice(0,15);
      const wrap = el("div"); wrap.className="table-wrap";
      const table = el("table"), head = table.createTHead().insertRow();
      keys.forEach(k => head.append(el("th",k.replaceAll("_"," "))));
      const body = table.createTBody();
      rows.forEach(r => { const tr = body.insertRow(); keys.forEach(k => { const v=r[k]; tr.insertCell().textContent = v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v); }); });
      wrap.append(table);
      if (value.length > rows.length) wrap.append(el("small","Showing 75 rows. Export JSON for all rows."));
      return wrap;
    }
    return el("pre",JSON.stringify(rows,null,2) + (value.length > 75 ? "\nShowing 75 entries; export for all." : ""));
  }
  const root = el("div"); root.className = "kv";
  for (const [key,v] of Object.entries(value)) {
    const section = el("section"); section.append(el("h3",key.replaceAll("_"," ")),summarize(v,depth+1)); root.append(section);
  }
  return root;
}
function render(result) {
  output = result;
  $("output").replaceChildren(summarize(result));
  $("artifact").hidden = !(typeof result.artifact?.text === "string" || typeof result.artifact?.base64 === "string");
  $("results").hidden = false;
}
function download(name,mime,bytes) {
  const href = URL.createObjectURL(new Blob([bytes],{type:mime}));
  const link = el("a"); link.href = href; link.download = name.replace(/[^\w.-]/g,"_").slice(0,120) || "report";
  document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(href),2000);
}
async function fileRecord(file) {
  const arr = new Uint8Array(await file.arrayBuffer()); let raw = "";
  for (let i=0;i<arr.length;i+=8192) raw += String.fromCharCode(...arr.subarray(i,i+8192));
  return {name:file.name,base64:btoa(raw)};
}
function status(text,error=false) { $("message").textContent = text; $("message").classList.toggle("error",error); }
$("input-form").addEventListener("submit",async e => {
  e.preventDefault(); if (!selected) return;
  const target = selected.slug; $("run").disabled = true; status("Processing input…");
  try {
    let options;
    try { options = JSON.parse($("options").value || "{}"); } catch { throw new Error("Options must be a valid JSON object."); }
    if (!options || Array.isArray(options) || typeof options !== "object") throw new Error("Options must be a JSON object.");
    const list = [...$("files").files];
    if (list.length > 8 || list.some(f=>f.size>5*1024*1024)) throw new Error("Select at most eight files of 5 MiB each.");
    const text = $("input").value, save = $("save").checked;
    const files = await Promise.all(list.map(fileRecord));
    const body = JSON.stringify({text,files,options,save});
    if (new TextEncoder().encode(body).length > 8 * 1024 * 1024) throw new Error("Combined request exceeds 8 MiB.");
    const data = await api("/api/run/"+target,{method:"POST",headers,body});
    if (selected?.slug === target) { render(data.result); status("Run "+data.id+" completed in "+data.duration_ms+" ms."); }
  } catch (err) { if (selected?.slug === target) status(err.message,true); }
  finally { $("run").disabled = false; }
});
$("export").onclick = () => output && download((selected?.slug || "workbench")+"-report.json","application/json",JSON.stringify(output,null,2));
$("artifact").onclick = () => {
  const a=output?.artifact;
  if (typeof a?.text==="string") download(a.name || "artifact.txt","application/octet-stream",a.text);
  else if (typeof a?.base64==="string") download(a.name || "artifact.bin","application/octet-stream",Uint8Array.from(atob(a.base64),c=>c.charCodeAt(0)));
};
function showHistory() {
  const list=$("runs"); list.replaceChildren();
  if (!recent.length) { list.append(el("li","No project runs recorded yet.")); return; }
  for (const run of recent.slice(0,20)) {
    const li=el("li"), item=el("div",apps.find(a=>a.slug===run.app)?.title || run.app);
    item.append(el("br"),el("small",new Date(run.at).toLocaleString()+" · "+run.duration_ms+" ms")); li.append(item);
    const menu=el("div");menu.className="actions";
    if (run.saved) {
      const view=el("button","View report"); view.onclick=async()=>{
        try { const result=await api("/api/history/"+run.id); location.hash=run.app; select(); render(result); status("Opened saved report "+run.id+"."); }
        catch(err){ $("connection").textContent=err.message; }
      }; menu.append(view);
    }
    const forget=el("button","Remove"); forget.onclick=async()=>{
      if (!window.confirm("Remove this local history entry and any saved report?")) return;
      try { await api("/api/history/"+run.id,{method:"DELETE",headers}); recent=recent.filter(r=>r.id!==run.id); showHistory(); }
      catch(err){ $("connection").textContent=err.message; }
    }; menu.append(forget); li.append(menu);list.append(li);
  }
}
function refresh() {
  api("/api/events?after="+cursor).then(rows=>{
    $("connection").textContent="Live · this device";
    if (rows.length) {
      cursor=Math.max(cursor,...rows.map(r=>r.id));
      recent=[...rows].reverse().concat(recent).slice(0,100);
      showHistory();
    }
    setTimeout(refresh,100);
  }).catch(()=> { $("connection").textContent="Disconnected · retrying"; setTimeout(refresh,3000); });
}
window.addEventListener("hashchange",select); $("search").addEventListener("input",catalog);
Promise.all([api("/api/apps"),api("/api/history")]).then(([catalogue,history])=>{
  apps=catalogue; recent=history; cursor=Math.max(0,...history.map(x=>x.id));
  const cards=$("domains");
  for(const [id,name] of Object.entries(names)){
    const group=apps.filter(a=>a.category===id);
    if(!group.length) continue;
    const a=el("a",name);a.href="#"+group[0].slug;a.append(el("small",group.length+" projects"));cards.append(a);
  }
  select();showHistory(); refresh();
}).catch(error=>{ $("connection").textContent="Could not load the workbench"; $("intro").append(el("p",error.message)); });
