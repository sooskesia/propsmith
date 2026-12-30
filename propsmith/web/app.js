const $ = i => document.getElementById(i), el = (t, x) => { const e = document.createElement(t); if (x != null) e.textContent = x; return e; };
let steps = "", shelf = "", shown = "", current = "", looking = "", changing = false, pics = [];

const show = (url, id, file) => { if (shown === url) return; shown = url; $("empty").hidden = !!url; $("save").hidden = !url; $("save").href = url; $("save").download = file + ".glb"; window.showModel && showModel(url, id); };

async function tick() {
  let s; try { s = await (await fetch("/state")).json(); } catch { $("now").textContent = "Propsmith was closed. Start it again."; return; }
  $("keyform").hidden = s.key && !changing; $("ask").hidden = !s.key; $("service").textContent = s.service.includes("deepseek") ? "DeepSeek" : s.service;
  if (!$("msg").textContent) $("msg").textContent = `Your description, pictures and renders go to ${s.service}. Each job stops at $${s.limit}.`;
  if (s.project !== current) { current = s.project; looking = ""; }
  $("name").textContent = looking || s.asset || s.project || "Your first prop";
  $("now").textContent = looking ? "From your library" : s.now + (s.waiting ? ` ${s.waiting} more waiting.` : ""); $("error").textContent = s.busy ? "" : s.error; document.title = s.busy ? s.now : "Propsmith";
  $("stop").hidden = !s.busy; $("paint").hidden = !s.paint || !!looking; $("livebox").hidden = !s.live;
  if (s.live) { const p = $("live"), end = p.scrollHeight - p.scrollTop - p.clientHeight < 40; p.textContent = s.live; if (end) p.scrollTop = p.scrollHeight; }
  if (looking) show(`/asset/${looking}.glb`, looking, looking); else show(s.model ? `/model/${s.project}.glb?${s.model}` : "", s.project, s.asset || s.project);
  $("lib").hidden = !s.assets.length; $("where").textContent = s.library;
  const k = s.assets.join();
  if (k !== shelf) { shelf = k; $("shelf").textContent = ""; for (const a of s.assets) { const b = el("button"), m = el("img"); m.src = `/asset/${a}.png`; m.alt = ""; m.loading = "lazy"; b.append(m, a.replaceAll("_", " ")); b.onclick = () => { looking = a; tick(); $("name").scrollIntoView({ behavior: "smooth" }); }; $("shelf").append(b); } }
  const key = JSON.stringify([s.project, s.attempts]); if (key === steps) return; steps = key;
  const box = $("list"); box.textContent = "";
  s.attempts.forEach((a, i) => {
    const d = el("section"); if (!i) d.className = "big";
    d.append(el("h2", "Step " + a.n + (a.part ? ": " + a.part.replaceAll("_", " ") : "") + (a.score != null ? " - it scored itself " + a.score + "/10" : "")), el("div", a.info));
    if (a.shots.length) { const g = el("div"); g.className = "g"; for (const v of a.shots) { const m = el("img"); m.alt = v.replace("_", " ") + " view"; m.src = `/img/${s.project}/${a.n}/${v}?${a.time}`; g.append(m); } d.append(g); }
    if (a.problems.length) { const u = el("ul"); a.problems.forEach(p => u.append(el("li", p))); d.append(u); }
    box.append(d);
  });
}
tick(); setInterval(tick, 2000);

const post = (u, b) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json", "X-Propsmith": "1" }, body: JSON.stringify(b) }).then(async r => { const j = await r.json(); if (!r.ok) throw new Error(j.error); return j; });
const send = async (button, note, u, b, ok) => { button.disabled = true; try { const j = await post(u, b); note.textContent = j.note || ok; return true; } catch (e) { note.textContent = "That didn't work: " + e.message; } finally { button.disabled = false; tick(); } };

const draw = () => { const p = $("pics"); p.textContent = ""; pics.forEach((d, i) => { const b = el("button"), m = el("img"); b.type = "button"; b.setAttribute("aria-label", "Remove picture " + (i + 1)); m.src = d; m.alt = ""; b.append(m, el("span", "x")); b.onclick = () => { pics.splice(i, 1); draw(); }; p.append(b); }); };
async function addPics(files) {
  for (const f of files) {
    if (!f.type.startsWith("image/")) continue;
    if (pics.length >= 4) { $("msg").textContent = "Four pictures is the most."; break; }
    try {
      const b = await createImageBitmap(f), k = Math.min(1, 2000 / Math.max(b.width, b.height)), c = el("canvas"); c.width = Math.round(b.width * k); c.height = Math.round(b.height * k);
      const x = c.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height); x.drawImage(b, 0, 0, c.width, c.height); pics.push(c.toDataURL("image/jpeg", 0.9));
    } catch { $("msg").textContent = "Could not open " + (f.name || "that picture") + ". Use a PNG or JPG."; }
  }
  draw();
}
$("pick").onclick = () => $("file").click(); $("file").onchange = e => { addPics([...e.target.files]); e.target.value = ""; };
addEventListener("paste", e => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); addPics(f); } });
addEventListener("dragover", e => { e.preventDefault(); $("ask").classList.add("over"); }); addEventListener("dragleave", () => $("ask").classList.remove("over"));
addEventListener("drop", e => { e.preventDefault(); $("ask").classList.remove("over"); addPics([...e.dataTransfer.files]); });

$("wire").onchange = e => window.setWire && setWire(e.target.checked);
$("newkey").onclick = () => { changing = true; tick(); scrollTo(0, 0); };
$("open").onclick = () => post("/open", { a: 1 }).catch(() => {});
$("stop").onclick = async () => { if (confirm("Stop this job? Finished parts are kept.")) { try { await post("/stop", { a: 1 }); } catch {} tick(); } };
$("keyform").onsubmit = async e => { e.preventDefault(); if (await send(e.submitter, $("keymsg"), "/key", { key: $("key").value }, "Key saved.")) { $("key").value = ""; changing = false; $("msg").textContent = $("keymsg").textContent; $("keymsg").textContent = ""; tick(); } };
$("ask").onsubmit = async e => {
  e.preventDefault(); const v = ["sx", "sy", "sz"].map(i => $(i).value.trim().replace(",", ".")), some = v.filter(Boolean).length;
  if (some && (some < 3 || v.some(x => !(+x > 0)))) { $("msg").textContent = "Fill in all three sizes in metres, or leave all three empty."; return; }
  if (await send($("go"), $("msg"), "/make", { description: $("desc").value, size: some ? v.map(Number) : null, quality: $("quality").value, refs: pics }, "Added. It starts in a few seconds.")) { $("desc").value = ""; pics = []; draw(); }
};
$("paint").onsubmit = async e => { e.preventDefault(); if (await send($("dopaint"), $("pmsg"), "/make", { paint: current, condition: $("cond").value, texture: +$("tex").value, description: $("wish").value }, "Added. The unpainted model is kept, so you can try other conditions.")) $("wish").value = ""; };
