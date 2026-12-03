// Scribo — interface (JavaScript sans dépendance)
"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (t) => { t = Math.max(0, Math.floor(t || 0)); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60; return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`; };

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = { "Content-Type": "application/json" }; delete o.json; }
  const r = await fetch(path, o);
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.erreur) || r.statusText);
  return data;
}

function log(msg, err = false) {
  const d = document.createElement("div");
  if (err) d.className = "err";
  d.textContent = `${new Date().toLocaleTimeString()} — ${msg}`;
  $("#log").prepend(d);
}
const logErr = (e) => log(e.message, true);

// ------------------------------------------------------------------ thème (clair / sombre / comme Windows)
function applyTheme(mode) {
  if (mode === "light" || mode === "dark") document.documentElement.dataset.theme = mode;
  else delete document.documentElement.dataset.theme;
  try { localStorage.setItem("theme", mode); } catch (e) { /* stockage indisponible : thème pour cette session */ }
  document.querySelectorAll("[data-theme-set]").forEach((b) => b.classList.toggle("on", b.dataset.themeSet === mode));
  const sel = document.getElementById("p-theme"); if (sel) sel.value = mode || "system";
}
document.querySelectorAll("[data-theme-set]").forEach((b) => b.onclick = () => applyTheme(b.dataset.themeSet));
applyTheme((() => { try { return localStorage.getItem("theme") || "system"; } catch (e) { return "system"; } })());

// ------------------------------------------------------------------ onglets
function showTab(name) {
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + name));
  $("#btn-settings").classList.toggle("on", name === "parametres");
  ({ historique: loadMeetings, agents: loadAgents, modeles: loadTemplates, lexique: loadLexique, documents: loadDocs,
     parametres: loadSettings }[name] || (() => {}))();
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
// roue crantée (à droite de la bannière) : Paramètres ; un second clic revient à la réunion
$("#btn-settings").onclick = () => showTab($("#btn-settings").classList.contains("on") ? "reunion" : "parametres");

// ------------------------------------------------------------------ sources & état
async function loadSources() {
  const s = await api("/api/sources");
  const mic = $("#sel-micro");
  mic.innerHTML = `<option value="">Micro par défaut de Windows</option>` +
    s.micros.map((m) => `<option value="${m.index}" ${String(s.micro_defaut || "") && m.name.includes(s.micro_defaut || "§") ? "selected" : ""}>${esc(m.name)}</option>`).join("");
  const cib = $("#sel-cible");
  cib.innerHTML = s.cibles.map((c) => `<option value="${esc(c.key)}" ${c.key === s.cible_defaut ? "selected" : ""}>${esc(c.label)}${c.has_audio ? " 🔊" : ""}</option>`).join("");
  if (s.erreur_micro) log("Micro : " + s.erreur_micro, true);
  if (!modeTouched) { $("#sel-mode").value = s.presentiel_defaut ? "presentiel" : "ligne"; applyMode(); }
  return s;
}
$("#btn-refresh").onclick = loadSources;

// Type de réunion : en ligne (micro = vous + application = les autres) ou présentiel (micro seul, voix séparées)
function applyMode() {
  const room = $("#sel-mode").value === "presentiel";
  $("#app-box").classList.toggle("hidden", room);
  $("#pistes-box").classList.toggle("hidden", room);
  $("#presentiel-aide").classList.toggle("hidden", !room);
  $("#lbl-micro").textContent = room ? "Micro de la salle" : "Micro (piste « moi »)";
  $("#kv-app").classList.toggle("hidden", room);
  if (room) $("#en-source").value = "micro";   // en salle, les voix s'inscrivent au micro
}
let modeTouched = false;   // type choisi à la main pour cette réunion : la préférence ne l'écrase plus
$("#sel-mode").onchange = () => { modeTouched = true; applyMode(); };
applyMode();

function setState(st) {
  const rec = st === "enregistrement" || st === "pause";
  $("#btn-start").disabled = rec || st === "arret";
  $("#btn-pause").disabled = !rec;
  $("#btn-stop").disabled = !rec;
  $("#btn-pause").textContent = st === "pause" ? "▶ Reprendre" : "❚❚ Pause";
  const pill = $("#pill");
  pill.textContent = { enregistrement: "● enregistrement", pause: "pause", traitement: "traitement…", arret: "arrêt…", termine: "terminé", erreur: "erreur" }[st] || "prêt";
  pill.classList.toggle("rec", st === "enregistrement");
}

// « ctrl+alt+n » -> « Ctrl+Alt+N », « pageup » -> « Page↑ »
function prettyKey(spec) {
  const names = { pageup: "Page↑", pagedown: "Page↓", home: "Début", end: "Fin", insert: "Inser",
                  delete: "Suppr", ctrl: "Ctrl", control: "Ctrl", alt: "Alt", shift: "Maj", win: "Win" };
  return String(spec || "").split("+").map(k => names[k.trim().toLowerCase()] ||
    k.trim().toUpperCase()).join("+");
}

// ------------------------------------------------------------------ raccourcis modifiables
let kbMap = null;   // disposition réelle du clavier (AZERTY…) : « KeyQ » -> « a »
try { navigator.keyboard?.getLayoutMap?.().then((m) => { kbMap = m; }).catch(() => {}); } catch (e) { /* non disponible */ }
const HK_KEYS = { Space: "space", Enter: "enter", Tab: "tab", Pause: "pause", Insert: "insert", Delete: "delete", Home: "home",
  End: "end", PageUp: "pageup", PageDown: "pagedown", ScrollLock: "scrolllock", PrintScreen: "printscreen" };
function keySpec(e) {
  const mods = [];
  if (e.ctrlKey) mods.push("ctrl"); if (e.altKey) mods.push("alt"); if (e.shiftKey) mods.push("shift"); if (e.metaKey) mods.push("win");
  const code = e.code || "";
  let k = null;
  if (/^F([1-9]|1\d|2[0-4])$/.test(e.key)) k = e.key.toLowerCase();
  else if (/^Key[A-Z]$/.test(code)) {
    const lay = kbMap && kbMap.get(code);
    k = lay && /^[a-z]$/i.test(lay) ? lay.toLowerCase() : (/^[a-z]$/i.test(e.key) ? e.key.toLowerCase() : code.slice(3).toLowerCase());
  } else if (/^Digit\d$/.test(code)) k = code.slice(5);
  else if (/^Numpad\d$/.test(code)) k = "num" + code.slice(6);
  else if (HK_KEYS[e.key] || HK_KEYS[code]) k = HK_KEYS[e.key] || HK_KEYS[code];
  return { mods, key: k };
}
async function hkSuspend(on) { try { await api("/api/raccourcis/suspendre", { method: "POST", json: { suspendre: on } }); } catch (e) { /* hors Windows */ } }
let hkSuspended = false;   // raccourcis en veille pendant la saisie (sinon la combinaison actuelle les déclencherait)
async function hkLoad() {
  const r = await api("/api/raccourcis");
  $("#hk-start").dataset.spec = r.demarrer_arreter; $("#hk-start").value = prettyKey(r.demarrer_arreter);
  $("#hk-pause").dataset.spec = r.pause; $("#hk-pause").value = prettyKey(r.pause);
  $("#hk-msg").textContent = "";
}
function hkClose(resume) {
  document.querySelectorAll(".hk-input").forEach((i) => i.classList.remove("capture"));
  if (resume && hkSuspended) hkSuspend(false);
  hkSuspended = false;
}
document.querySelectorAll(".hk-input").forEach((inp) => {
  inp.onfocus = () => { if (!hkSuspended) { hkSuspended = true; hkSuspend(true); }
    inp.classList.add("capture"); inp.dataset.prev = inp.dataset.spec || ""; inp.value = "Appuyez sur la combinaison…"; };
  inp.onblur = () => { inp.classList.remove("capture"); if (!inp.dataset.spec || inp.value.startsWith("Appuyez")) { inp.dataset.spec = inp.dataset.prev || ""; inp.value = prettyKey(inp.dataset.spec); } };
  inp.onkeydown = (e) => {
    e.preventDefault(); e.stopPropagation();
    if (e.key === "Escape" && !e.ctrlKey && !e.altKey && !e.shiftKey) { inp.blur(); return; }
    const { mods, key } = keySpec(e);
    if (!key) { inp.value = mods.length ? prettyKey(mods.join("+")) + "+…" : "Appuyez sur la combinaison…"; return; }
    inp.dataset.spec = [...mods, key].join("+");
    inp.value = prettyKey(inp.dataset.spec);
    $("#hk-msg").textContent = "";
    inp.blur();
  };
});
$("#hk-edit").onclick = () => showTab("parametres");
$("#hk-cancel").onclick = () => { hkClose(true); hkLoad(); };
$("#hk-save").onclick = async () => {
  try {
    const r = await api("/api/raccourcis", { method: "PUT", json: { demarrer_arreter: $("#hk-start").dataset.spec, pause: $("#hk-pause").dataset.spec } });
    if (r.erreurs && r.erreurs.length) { $("#hk-msg").textContent = "⚠ " + r.erreurs.join(" ; "); log(r.erreurs.join(" ; "), true); return; }
    log(`Raccourcis : ${prettyKey(r.demarrer_arreter)} = démarrer/arrêter · ${prettyKey(r.pause)} = pause`);
    hkClose(false);
    poll();
  } catch (e) { $("#hk-msg").textContent = "✖ " + e.message; }
};

// Mises à jour : bandeau « nouvelle version » et notes de la version qui vient d'être installée
let majShown = "";
function majBanner(e) {
  $("#version").textContent = "v" + e.version;
  const m = e.maj || {}, b = $("#maj-banner");
  const busy = e.session && ["enregistrement", "pause", "arret", "traitement"].includes(e.session.etat);
  let html = "";
  if (m.derniere) {
    const c = (m.derniere.conserves || []);
    html = `✅ <b>Scribo a été mis à jour en version ${esc(m.derniere.version)}.</b> ${esc(m.derniere.notes || "")}`
      + (c.length ? ` <br><span class="small">Vos fichiers modifiés sont conservés (${c.map(esc).join(", ")}).</span>` : "")
      + ` <button id="maj-ok" class="ghost">OK</button>`;
  } else if (m.disponible) {
    html = `⬆️ <b>Nouvelle version de Scribo : ${esc(m.disponible.version)}</b> ${esc(m.disponible.notes || "")} `
      + (m.dev ? `<span class="small">(installation de développement : git pull)</span>`
        : `<button id="maj-go" class="primary" ${busy ? "disabled title='Après la réunion'" : ""}>Mettre à jour et redémarrer</button>`);
  }
  if (html === majShown) return;
  majShown = html;
  b.innerHTML = html; b.classList.toggle("hidden", !html);
  const ok = $("#maj-ok"); if (ok) ok.onclick = () => api("/api/maj/vu", { method: "POST" });
  const go = $("#maj-go"); if (go) go.onclick = async () => {
    go.disabled = true; go.textContent = "Mise à jour…";
    try { await api("/api/maj/installer", { method: "POST" }); } catch (err) { log(err.message, true); go.disabled = false; }
  };
}

// Configuration du PC : niveau dans « État » + avertissement si en dessous du recommandé
let pcShown = null;
function pcBanner(c) {
  if (!c || pcShown === c.niveau) return;
  pcShown = c.niveau;
  const label = { recommandee: "✔ configuration recommandée", minimum: "⚠ configuration minimum (traitement plus long)",
                  insuffisante: "⚠ en dessous du minimum", incompatible: "✖ incompatible" }[c.niveau] || c.niveau;
  const pc = c.pc || {};
  $("#st-pc").textContent = `${label} · ${pc.gpu || "pas de GPU NVIDIA"}${pc.vram_go ? ` ${pc.vram_go} Go` : ""} · ${pc.ram_go} Go RAM`;
  const b = $("#pc-banner"), key = "scribo-pc-vu-" + c.niveau;
  let seen = false; try { seen = localStorage.getItem(key) === "1"; } catch (e) {}
  if (c.niveau === "recommandee" || seen) { b.classList.add("hidden"); return; }
  b.className = "pc-banner " + (c.niveau === "minimum" ? "warn" : "bad");
  b.innerHTML = `<div><b>${esc(c.resume)}</b><ul>${c.problemes.map((p) => `<li>${esc(p.message)}</li>`).join("")}</ul></div>
    <button id="pc-ok" class="ghost">Compris</button>`;
  $("#pc-ok").onclick = () => { try { localStorage.setItem(key, "1"); } catch (e) {} b.classList.add("hidden"); };
}

async function poll() {
  try {
    const e = await api("/api/etat");
    $("#st-models").textContent = `ASR ${e.asr_final} (après la réunion)`
      + ` · LLM ${e.llm_modele} ${e.ollama ? "✔" : "(Ollama arrêté)"}`;
    majBanner(e);
    pcBanner(e.config_pc);
    $("#first-run").classList.toggle("hidden", e.moi_defini !== false);
    $("#hotkeys").textContent = `Raccourcis (même dans une autre application) : ${prettyKey(e.raccourcis.demarrer_arreter)} = démarrer/arrêter · ${prettyKey(e.raccourcis.pause)} = pause`;
    $("#chk-consent").checked = $("#chk-consent").checked || e.consentement;
    const s = e.session;
    if (s) {
      setState(s.etat);
      $("#st-duree").textContent = fmt(s.duree_s);
      for (const k of ["micro", "application"]) {
        const v = (s.niveaux || {})[k] || 0;
        $("#vu-" + k).style.width = Math.min(100, Math.sqrt(v) * 250) + "%";
      }
      $("#st-source").textContent = s.source_application || "—";
      const al = (s.alertes || []).join(" ");
      $("#alerte").textContent = al;
      $("#alerte").classList.toggle("hidden", !al);
      const p = s.perf || {};
      if (p.cpu_outil_pct !== undefined) $("#st-perf").textContent = `CPU ${p.cpu_outil_pct} % · GPU ${p.gpu_util_pct ?? "?"} % · VRAM ${p.vram_totale_mo ?? "?"} Mo`;
    }
  } catch (err) { /* serveur en redémarrage */ }
}
setInterval(poll, 1000);

$("#chk-consent").onchange = (ev) => api("/api/consentement", { method: "POST", json: { ok: ev.target.checked } });

$("#btn-start").onclick = async () => {
  if (!$("#chk-consent").checked) { alert("Cochez d'abord « J'ai prévenu les participants »."); return; }
  try {
    await api("/api/reunion/demarrer", { method: "POST", json: {
      consentement: true, micro: $("#sel-micro").value, cible: $("#sel-cible").value, titre: $("#inp-titre").value,
      micro_actif: $("#chk-mic").checked, application_active: $("#chk-app").checked, modele: $("#sel-modele").value,
      presentiel: $("#sel-mode").value === "presentiel" } });
  } catch (e) { logErr(e); }
};
$("#btn-pause").onclick = () => api("/api/reunion/pause", { method: "POST" }).catch(logErr);
$("#btn-stop").onclick = () => api("/api/reunion/arreter", { method: "POST" }).catch(logErr);

// ------------------------------------------------------------------ flux temps réel
function connectWS() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (m) => {
    const e = JSON.parse(m.data);
    if (e.type === "status") { if (e.etat) setState(e.etat); if (e.message) log(e.message); }
    else if (e.type === "progress") {
      $("#prog").classList.remove("hidden");
      $("#prog-bar").style.width = Math.round(e.valeur * 100) + "%";
      $("#prog-txt").textContent = `${e.reunion} — ${e.message || e.etape} (${Math.round(e.valeur * 100)} %)`;
      if (e.etape === "termine") { log(e.message); setTimeout(() => $("#prog").classList.add("hidden"), 4000); }
    }
    else if (e.type === "error") log(e.message, true);
    else if (e.type === "info") log(e.message);
  };
  ws.onclose = () => setTimeout(connectWS, 1500);
}

// ------------------------------------------------------------------ réunions passées
async function loadMeetings() {
  const list = await api("/api/reunions");
  $("#meetings").innerHTML = list.map((m) => `<li data-id="${esc(m.id)}"><span>${esc(m.titre)}<br><span class="small muted">${m.duree_s ? fmt(m.duree_s) : ""} ${esc(m.etat)}</span></span>${m.compte_rendu ? '<span class="tag">CR</span>' : ""}</li>`).join("") || '<li class="muted">Aucune réunion.</li>';
  document.querySelectorAll("#meetings li[data-id]").forEach((li) => li.onclick = () => { document.querySelectorAll("#meetings li").forEach((x) => x.classList.remove("sel")); li.classList.add("sel"); showMeeting(li.dataset.id); });
}

// Intervenants d'une réunion : temps de parole + extrait le plus long (pour reconnaître la voix)
function speakerStats(segs) {
  const by = new Map();
  for (const sg of segs) {
    const d = Math.max(0, sg.end - sg.start);
    const o = by.get(sg.speaker) || { name: sg.speaker, total: 0, n: 0, sample: null, method: sg.speaker_method || "" };
    o.total += d; o.n += 1;
    if (!o.sample || d > o.sample.end - o.sample.start) o.sample = { start: sg.start, end: sg.end };
    by.set(sg.speaker, o);
  }
  return [...by.values()].sort((a, b) => b.total - a.total);
}

let stopAt = null;   // fin de l'extrait en cours d'écoute
function playRange(start, end) {
  const a = $("#mv-audio"); if (!a) return;
  a.currentTime = Math.max(0, start - 0.2); stopAt = end ? Math.min(end, start + 10) : null; a.play();
}

async function showMeeting(id) {
  const v = $("#meeting-view");
  v.innerHTML = '<p class="muted">Chargement…</p>';
  const eid = encodeURIComponent(id);
  const m = await api("/api/reunions/" + eid);
  const agents = await api("/api/agents");
  const segs = m.transcription ? m.transcription.segments : [];
  const spk = speakerStats(segs);
  const agentOpts = agents.map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join("");
  const files = m.fichiers.filter((f) => /\.(md|json|csv)$/.test(f)).map((f) => `<a href="/api/reunions/${eid}/fichier/${encodeURIComponent(f)}" target="_blank">${esc(f)}</a>`).join(" · ");
  const R = m.recap;
  const nMsg = R ? R.messages_discord.length : 0;
  v.innerHTML = `
    <div class="row"><h2 style="flex:1">${esc((m.meta || {}).titre_date || id)}</h2>
      <select id="mv-modele" title="Modèle de compte rendu"></select><button id="mv-regen">↻ Régénérer</button><button id="mv-redo" class="ghost">Retraiter tout</button><button id="mv-del" class="ghost">Supprimer</button></div>
    ${m.audio ? `<div class="player"><audio id="mv-audio" controls preload="metadata" src="/api/reunions/${eid}/audio"></audio>
      <a class="small" href="/api/reunions/${eid}/audio" download="${esc(id)}.mp3">Télécharger le MP3</a></div>` : ""}

    ${R ? `<div class="recap-box"><div class="row"><h3 style="flex:1;margin:0">${esc(R.modele_nom || "Récap")}</h3>
      ${R.riche ? "" : R.messages_discord.map((_, i) => `<button class="primary" data-discord="${i}">Copier pour Discord${nMsg > 1 ? ` (${i + 1}/${nMsg})` : ""}</button>`).join("")}
      ${R.riche ? `<button id="mv-cad" title="Garde les couleurs d'origine du document">Copier avec la mise en forme</button>` : ""}
      <button id="mv-gdoc" class="${R.riche ? "primary" : ""}">Copier pour Google Docs</button></div>
      ${R.riche ? `<div class="doc-paper">${R.riche}</div>` : `<div class="recap">${md(R.texte)}</div>`}
      ${nMsg > 1 && !R.riche ? `<p class="muted small">Découpé en ${nMsg} messages (limite Discord).</p>` : ""}</div>` : ""}

    ${spk.length ? `<div class="card-lite"><h3>Intervenants</h3>
      <div class="speakers">${spk.map((o, k) => `
        <div class="spk" data-k="${k}">
          <button class="play" title="Écouter un extrait" data-t="${o.sample.start}" data-e="${o.sample.end}" ${m.audio ? "" : "disabled"}>▶</button>
          <div class="spk-name"><b>${esc(o.name)}</b><span class="muted small">${fmt(o.total)} de parole · ${o.n} interventions${o.method === "inconnu" ? " · <span class='tag warn'>non identifié</span>" : ""}</span></div>
          <select class="spk-sel"><option value="">C'est…</option><option value="__candidat">Le candidat</option>${agentOpts}<option value="__autre">Autre nom…</option></select>
          <button class="spk-ok" disabled>Renommer</button>
          <input class="spk-free hidden" placeholder="Nom de la personne">
        </div>`).join("")}</div>
      <label class="check small"><input type="checkbox" id="mv-learn" checked> Mémoriser cette voix</label></div>` : ""}

    ${segs.length ? `<div class="card-lite"><h3>Transcription <span class="muted small">— clic = écouter</span></h3>
      <div class="tr-lines" id="mv-lines">${segs.map((sg) => `<div class="seg line${sg.track === "micro" ? " me" : ""}" data-t="${sg.start}"><span class="t">${fmt(sg.start)}</span><span class="who">${esc(sg.speaker)}</span><span>${esc(sg.text)}</span></div>`).join("")}</div></div>`
      : "<p class='muted'>Pas encore de transcription.</p>"}

    ${m.markdown ? `<details class="more"><summary>Compte rendu complet et fichiers</summary><p class="small">${files}</p><div class="report">${md(m.markdown)}</div></details>` : ""}`;

  // lecteur : extraits limités à 10 s, ligne en cours surlignée
  const audio = $("#mv-audio");
  if (audio) {
    const lines = [...v.querySelectorAll("#mv-lines .line")];
    const sync = () => {
      if (stopAt !== null && audio.currentTime >= stopAt) { audio.pause(); stopAt = null; }
      const t = audio.currentTime; let cur = null;
      for (const l of lines) { if (+l.dataset.t <= t + 0.05) cur = l; else break; }
      lines.forEach((l) => l.classList.toggle("playing", l === cur && !audio.paused));
    };
    audio.ontimeupdate = sync; audio.onpause = sync; audio.onplay = sync;
    audio.onerror = () => log("Lecture audio impossible pour cette réunion", true);
    v.querySelectorAll(".spk .play").forEach((b) => b.onclick = () => playRange(+b.dataset.t, +b.dataset.e));
    lines.forEach((l) => l.onclick = () => { stopAt = null; audio.currentTime = Math.max(0, +l.dataset.t - 0.2); audio.play(); });
  }
  if (R) {
    v.querySelectorAll("[data-discord]").forEach((b) => b.onclick = () =>
      copyText(R.messages_discord[+b.dataset.discord], null).then(() => log("Récap copié : collez-le dans Discord (Ctrl+V)")));
    $("#mv-gdoc").onclick = () => copyText(R.texte, fixedColors(R.html)).then(() => log("Récap copié : collez-le dans Google Docs (Ctrl+V)"));
    if ($("#mv-cad")) $("#mv-cad").onclick = () => copyText(R.texte, R.html).then(() => log("Document copié : collez-le dans votre éditeur (Ctrl+V)"));
  }
  // renommage : une ligne par intervenant
  v.querySelectorAll(".spk").forEach((row) => {
    const o = spk[+row.dataset.k], sel = row.querySelector(".spk-sel"), free = row.querySelector(".spk-free"), ok = row.querySelector(".spk-ok");
    const refresh = () => {
      free.classList.toggle("hidden", sel.value !== "__autre");
      ok.disabled = !sel.value || (sel.value === "__autre" && !free.value.trim());
    };
    sel.onchange = () => { refresh(); if (sel.value === "__autre") free.focus(); };
    free.oninput = refresh;
    ok.onclick = async () => {
      ok.disabled = true;
      try {
        const cand = sel.value === "__candidat";
        const agent = sel.value !== "__autre" && !cand ? sel.value : "";
        const r = await api(`/api/reunions/${eid}/renommer`, { method: "POST", json: {
          ancien: o.name, agent_id: agent, nouveau: cand ? "Candidat" : (agent ? "" : free.value.trim()),
          apprendre: cand ? false : $("#mv-learn").checked } });
        log(`${o.name} → ${r.label} (${r.segments} interventions)${r.empreinte_mise_a_jour ? ", voix mémorisée" : ""}`);
        showMeeting(id);
      } catch (e) { log(e.message, true); refresh(); }
    };
  });
  fillTemplateSelect($("#mv-modele"), (R && R.modele) || ((m.meta || {}).modele));
  $("#mv-regen").onclick = () => api(`/api/reunions/${eid}/regenerer`, { method: "POST", json: { modele: $("#mv-modele").value } })
    .then(() => log(`Régénération lancée : ${$("#mv-modele").selectedOptions[0]?.textContent || ""}`)).catch(logErr);
  $("#mv-redo").onclick = () => api(`/api/reunions/${eid}/retraiter`, { method: "POST", json: { garder_asr: confirm("Réutiliser la transcription Whisper existante (plus rapide) ?") } }).then(() => log("Retraitement lancé")).catch(logErr);
  $("#mv-del").onclick = async () => { if (confirm("Supprimer définitivement cette réunion et ses enregistrements ?")) { await api(`/api/reunions/${eid}`, { method: "DELETE" }); loadMeetings(); v.innerHTML = ""; } };
}

// Couleurs par variable (« var(--hue-blue) », éditeurs Tiptap) remplacées par leur valeur, lue
// sur la feuille de l'interface (.doc-paper) : Google Docs ignore les variables CSS.
function fixedColors(html) {
  if (!html || !html.includes("var(--")) return html;
  const probe = document.createElement("div"); probe.className = "doc-paper hidden"; document.body.appendChild(probe);
  const cs = getComputedStyle(probe);
  const out = html.replace(/var\(\s*--([\w-]+)\s*(?:,\s*([^)]*))?\)/g, (m, name, fb) => cs.getPropertyValue("--" + name).trim() || (fb || "").trim() || m);
  probe.remove();
  return out;
}

// Copie dans le presse-papiers : texte brut (Discord) ou HTML + texte (Google Docs garde gras et listes)
async function copyText(text, html) {
  try {
    if (html && window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([html], { type: "text/html" }), "text/plain": new Blob([text], { type: "text/plain" }) })]);
    } else {
      await navigator.clipboard.writeText(text);
    }
  } catch (e) {
    const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta);
    ta.select(); document.execCommand("copy"); ta.remove();
  }
}

// Rendu Markdown minimal (titres, tableaux, listes, gras, italique, citations, <details>)
function md(src) {
  const lines = src.split("\n"); let html = ""; let i = 0;
  const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/_(.+?)_/g, "<i>$1</i>").replace(/`(.+?)`/g, "<code>$1</code>");
  while (i < lines.length) {
    const l = lines[i];
    if (/^<\/?details>|^<summary>/.test(l)) { html += l; i++; continue; }
    const h = l.match(/^(#{1,4})\s+(.*)/);
    if (h) { html += `<h${h[1].length + 1}>${inline(h[2])}</h${h[1].length + 1}>`; i++; continue; }
    if (l.startsWith("|")) {
      const rows = []; while (i < lines.length && lines[i].startsWith("|")) { rows.push(lines[i]); i++; }
      const cells = (r) => r.replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.replace(/\\\|/g, "|").trim());
      html += "<table><tr>" + cells(rows[0]).map((c) => `<th>${inline(c)}</th>`).join("") + "</tr>" +
        rows.slice(2).map((r) => "<tr>" + cells(r).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") + "</table>";
      continue;
    }
    if (/^- /.test(l)) { html += "<ul>"; while (i < lines.length && /^- /.test(lines[i])) { html += `<li>${inline(lines[i].slice(2))}</li>`; i++; } html += "</ul>"; continue; }
    if (l.startsWith("> ")) { html += `<blockquote>${inline(l.slice(2))}</blockquote>`; i++; continue; }
    if (l.trim()) html += `<p>${inline(l)}</p>`;
    i++;
  }
  return html;
}

// ------------------------------------------------------------------ agents
async function loadAgents() {
  const list = await api("/api/agents");
  $("#agents").innerHTML = list.map((a) => `<tr><td>${esc(a.matricule)}</td><td>${esc(a.nom)}${a.moi ? ' <span class="tag">moi</span>' : ""}</td><td>${esc(a.grade || "")}</td><td>${a.voix ? `✔ <span class="small muted">(${a.nb_echantillons})</span>` : (a.moi ? '<span class="small muted">piste micro (voix utile en présentiel)</span>' : '<span class="tag warn">à inscrire</span>')}</td><td><button class="ghost" data-edit="${esc(a.id)}">Modifier</button><button class="ghost" data-del="${esc(a.id)}">✕</button></td></tr>`).join("");
  document.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => {
    const a = list.find((x) => x.id === b.dataset.edit);
    $("#ag-orig").value = a.id; $("#ag-mat").value = a.matricule || ""; $("#ag-nom").value = a.nom || ""; $("#ag-grade").value = a.grade || "";
    $("#ag-service").value = a.service || ""; $("#ag-unite").value = a.unite || ""; $("#ag-surnoms").value = (a.surnoms || []).join(", "); $("#ag-moi").checked = !!a.moi;
  });
  document.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => { if (confirm("Supprimer ce participant et son empreinte vocale ?")) { await api("/api/agents/" + encodeURIComponent(b.dataset.del), { method: "DELETE" }); loadAgents(); } });
}
$("#ag-new").onclick = () => { ["#ag-orig", "#ag-mat", "#ag-nom", "#ag-grade", "#ag-unite", "#ag-surnoms"].forEach((s) => $(s).value = ""); $("#ag-moi").checked = false; };
$("#ag-save").onclick = async () => {
  try {
    await api("/api/agents", { method: "POST", json: { id_original: $("#ag-orig").value, matricule: $("#ag-mat").value, nom: $("#ag-nom").value, grade: $("#ag-grade").value, service: $("#ag-service").value, unite: $("#ag-unite").value, surnoms: $("#ag-surnoms").value, moi: $("#ag-moi").checked } });
    $("#ag-orig").value = $("#ag-mat").value || $("#ag-nom").value; loadAgents();
  } catch (e) { alert(e.message); }
};
$("#en-source").onchange = () => $("#en-file").classList.toggle("hidden", $("#en-source").value !== "fichier");
$("#en-go").onclick = async () => {
  const id = $("#ag-orig").value;
  if (!id) { alert("Enregistrez ou sélectionnez d'abord le participant (bouton Modifier)."); return; }
  const fd = new FormData();
  fd.append("source", $("#en-source").value); fd.append("secondes", $("#en-sec").value);
  fd.append("cible", $("#sel-cible").value || ""); fd.append("micro", $("#sel-micro").value || "");
  if ($("#en-source").value === "fichier") { if (!$("#en-file").files[0]) { alert("Choisissez un fichier audio"); return; } fd.append("fichier", $("#en-file").files[0]); }
  $("#en-msg").textContent = $("#en-source").value === "fichier" ? "Analyse…" : `Enregistrement : faites parler la personne pendant ${$("#en-sec").value} s…`;
  $("#en-go").disabled = true;
  try { const r = await api("/api/agents/" + encodeURIComponent(id) + "/voix", { method: "POST", body: fd }); $("#en-msg").textContent = `✔ Voix de ${r.agent} enregistrée (${r.parole_s} s de parole).`; loadAgents(); }
  catch (e) { $("#en-msg").textContent = "✖ " + e.message; }
  finally { $("#en-go").disabled = false; }
};

// ------------------------------------------------------------------ lexique
async function loadLexique() { $("#lx-yaml").value = await api("/api/lexique"); }
$("#lx-save").onclick = async () => {
  try { const r = await api("/api/lexique", { method: "PUT", json: { yaml: $("#lx-yaml").value } }); $("#lx-msg").textContent = `✔ ${r.termes} termes, ${r.codes} codes`; }
  catch (e) { $("#lx-msg").textContent = "✖ " + e.message; }
};
$("#lx-run").onclick = async () => {
  const r = await api("/api/lexique/tester", { method: "POST", json: { texte: $("#lx-test").value } });
  $("#lx-out").innerHTML = `<p><b>${esc(r.texte)}</b></p>` + r.changements.map((c) => `<div class="change"><span class="tag">${esc(c.rule)}</span> <del>${esc(c.before)}</del> → <ins>${esc(c.after)}</ins></div>`).join("");
  $("#lx-prompt").textContent = `initial_prompt : ${r.prompt}\n\nhotwords : ${r.hotwords}`;
};

// ------------------------------------------------------------------ documents
async function loadDocs() {
  const d = await api("/api/documents");
  $("#docs").innerHTML = d.fichiers.map((f) => `<li><span>${esc(f.nom)} <span class="small muted">${Math.round(f.taille / 1024)} Ko</span></span><button class="ghost" data-doc="${esc(f.nom)}">✕</button></li>`).join("") || '<li class="muted">Aucun document.</li>';
  $("#doc-msg").textContent = `Index : ${d.index.nb_sources} source(s) indexée(s).`;
  document.querySelectorAll("[data-doc]").forEach((b) => b.onclick = async () => { await api("/api/documents/" + encodeURIComponent(b.dataset.doc), { method: "DELETE" }); loadDocs(); });
}
$("#doc-up").onclick = async () => {
  for (const f of $("#doc-file").files) { const fd = new FormData(); fd.append("fichier", f); await api("/api/documents", { method: "POST", body: fd }); }
  loadDocs();
};
$("#doc-reindex").onclick = async () => {
  $("#doc-msg").textContent = "Réindexation…";
  try { const r = await api("/api/documents/reindexer", { method: "POST" }); $("#doc-msg").textContent = `✔ ${JSON.stringify(r)}`; } catch (e) { $("#doc-msg").textContent = "✖ " + e.message; }
};

// ------------------------------------------------------------------ modèles de compte rendu
let TPL = { modeles: [], moteurs: {}, defaut: "" }, tplCur = null, tplTimer = null;

async function refreshTemplates() {
  TPL = await api("/api/modeles");
  fillTemplateSelect($("#sel-modele"), $("#sel-modele").value || TPL.defaut);
  return TPL;
}
function fillTemplateSelect(sel, chosen) {
  if (!sel) return;
  const fill = () => {
    sel.innerHTML = TPL.modeles.map((t) => `<option value="${esc(t.id)}">${esc(t.nom)}${t.id === TPL.defaut ? " (par défaut)" : ""}</option>`).join("");
    sel.value = chosen && TPL.modeles.some((t) => t.id === chosen) ? chosen : TPL.defaut;
  };
  if (TPL.modeles.length) fill(); else refreshTemplates().then(fill).catch(() => {});
}

async function loadTemplates(selectId) {
  await refreshTemplates();
  const list = $("#tpl-list");
  list.innerHTML = TPL.modeles.map((t) => `<li data-id="${esc(t.id)}" class="${tplCur && tplCur.id === t.id ? "sel" : ""}">
      <span>${esc(t.nom)}<br><span class="small muted">${esc(t.description || TPL.moteurs[t.moteur] || "")}</span></span>
      <span class="tpl-badges">${t.id === TPL.defaut ? '<span class="tag">défaut</span>' : ""}${t.personnalise && t.integre ? '<span class="tag warn">modifié</span>' : ""}${!t.integre ? '<span class="tag">perso</span>' : ""}</span></li>`).join("");
  list.querySelectorAll("li[data-id]").forEach((li) => li.onclick = () => showTemplate(li.dataset.id));
  const want = selectId || (tplCur && tplCur.id) || TPL.defaut;
  if (want) showTemplate(want);
}

function partRow(p = { titre: "", consigne: "" }) {
  const d = document.createElement("div");
  d.className = "tpl-part";
  d.innerHTML = `<div class="row"><input class="p-titre" placeholder="Titre de la partie (ex. Partie 2 — Avis)" value="${esc(p.titre)}">
      <button class="ghost p-up" title="Monter">↑</button><button class="ghost p-del" title="Supprimer la partie">✕</button></div>
    <textarea class="p-consigne" rows="2" placeholder="Ce que l'IA doit écrire dans cette partie">${esc(p.consigne)}</textarea>`;
  d.querySelector(".p-del").onclick = () => { d.remove(); tplChanged(); };
  d.querySelector(".p-up").onclick = () => { if (d.previousElementSibling) d.parentNode.insertBefore(d, d.previousElementSibling); tplChanged(); };
  d.querySelectorAll("input,textarea").forEach((x) => x.oninput = tplChanged);
  return d;
}

function tplFromForm() {
  return {
    id: tplCur ? tplCur.id : "", nom: $("#t-nom").value.trim(), description: $("#t-desc").value.trim(), moteur: $("#t-moteur").value,
    contexte: $("#t-contexte").value.trim(), roles: $("#t-roles").value.trim(), consignes: $("#t-consignes").value.trim(),
    criteres: $("#t-criteres").value.split("\n").map((x) => x.trim()).filter(Boolean),
    parties: [...document.querySelectorAll("#t-parties .tpl-part")].map((d) => ({ titre: d.querySelector(".p-titre").value.trim(), consigne: d.querySelector(".p-consigne").value.trim() })).filter((p) => p.titre),
    lexique_rp: $("#t-lexique").checked, amorce_whisper: $("#t-amorce").value.trim(),
    verbatim: $("#t-verbatim").checked,
    trame_html: $("#t-trame").innerHTML, consignes_questions: $("#t-cq").value.trim(),
    consignes_reponses: $("#t-cr").value.trim(), documents: $("#t-docs").checked,
  };
}

function tplChanged() {
  $("#t-save").disabled = false;
  $("#t-msg").textContent = "Modifications non enregistrées";
  $("#t-libre").classList.toggle("hidden", $("#t-moteur").value !== "parties");
  $("#t-trame-box").classList.toggle("hidden", $("#t-moteur").value !== "trame");
  clearTimeout(tplTimer);
  tplTimer = setTimeout(async () => {
    try { renderPreview((await api("/api/modeles/apercu", { method: "POST", json: tplFromForm() })).apercu); }
    catch (e) { $("#t-preview").innerHTML = `<p class="small" style="color:var(--danger)">${esc(e.message)}</p>`; }
  }, 500);
}

function renderPreview(steps) {
  $("#t-preview").innerHTML = steps.map((st) => `<div class="tpl-step">${esc(st.etape)}</div>
    <div class="small muted">Instructions (système)</div><div class="tpl-prompt">${esc(st.systeme)}</div>
    <div class="small muted">Message envoyé</div><div class="tpl-prompt">${esc(st.utilisateur)}</div>`).join("");
}

async function showTemplate(id) {
  const t = await api("/api/modeles/" + encodeURIComponent(id));
  const url = "/api/modeles/" + encodeURIComponent(t.id);
  tplCur = t;
  document.querySelectorAll("#tpl-list li").forEach((li) => li.classList.toggle("sel", li.dataset.id === id));
  const moteurs = Object.entries(TPL.moteurs).map(([k, v]) => `<option value="${k}" ${k === t.moteur ? "selected" : ""}>${esc(v)}</option>`).join("");
  $("#tpl-form").innerHTML = `
    <div class="row"><h2 style="flex:1">${esc(t.nom)}</h2>
      ${t.id === TPL.defaut ? '<span class="tag">modèle par défaut</span>' : '<button id="t-def" class="ghost">Utiliser par défaut</button>'}</div>
    <label>Nom<input id="t-nom" value="${esc(t.nom)}"></label>
    <label>Description<input id="t-desc" value="${esc(t.description)}" placeholder="À quoi sert ce modèle"></label>
    <label>Type de document<select id="t-moteur">${moteurs}</select></label>
    <label>Situation<textarea id="t-contexte" rows="3">${esc(t.contexte)}</textarea>
</label>
    <label>Qui parle<textarea id="t-roles" rows="2">${esc(t.roles)}</textarea>
</label>
    <div id="t-libre" class="${t.moteur === "parties" ? "" : "hidden"}">
      <h3>Parties à rédiger</h3>
      <div id="t-parties"></div>
      <button id="t-addpart" class="ghost">+ Ajouter une partie</button>
      <label>Grille d'évaluation (un critère par ligne)<textarea id="t-criteres" rows="4" placeholder="Motivation&#10;Connaissance des procédures&#10;Attitude">${esc((t.criteres || []).join("\n"))}</textarea>
</label>
    </div>
    <div id="t-trame-box" class="${t.moteur === "trame" ? "" : "hidden"}">
      <h3>Trame du document</h3>
      <p class="field-help">Collée depuis Google Docs (couleurs gardées). Trous : <b>[VOTRE QUESTION]</b>, <b>[VOTRE MISE EN SITUATION]</b>, <b>[LA REPONSE DU CANDIDAT]</b>.</p>
      <div id="t-trame" class="doc-paper trame-edit" contenteditable="true">${t.trame_html || ""}</div>
      <label>Préparation des questions (avant l'entretien)<textarea id="t-cq" rows="6">${esc(t.consignes_questions || "")}</textarea></label>
      <label>Écriture des réponses (après l'entretien)<textarea id="t-cr" rows="7">${esc(t.consignes_reponses || "")}</textarea></label>
      <label class="check"><input type="checkbox" id="t-docs" ${t.documents ? "checked" : ""}> Utiliser les documents pour les questions</label>
    </div>
    <label>Consignes de rédaction${t.moteur === "trame" ? " (communes)" : ""}<textarea id="t-consignes" rows="${t.moteur === "parties" || t.moteur === "trame" ? 4 : 12}">${esc(t.consignes)}</textarea>
</label>
    <label class="check"><input type="checkbox" id="t-lexique" ${t.lexique_rp ? "checked" : ""}> Vocabulaire métier (lexique, sigles)</label>
    <label class="check"><input type="checkbox" id="t-verbatim" ${t.verbatim ? "checked" : ""}> Mot pour mot (garde les « euh », répétitions et « … »)</label>
    <label>Phrase d'amorce de la transcription<input id="t-amorce" value="${esc(t.amorce_whisper)}" placeholder="Ex. Entretien d'embauche pour un poste de chef de projet.">
</label>
    <div class="row buttons">
      <button id="t-save" class="primary" disabled>Enregistrer</button>
      <button id="t-copy" class="ghost">Dupliquer</button>
      <a class="btn-link" href="${url}/exporter" download>Exporter</a>
      ${t.integre && t.personnalise ? '<button id="t-reset" class="ghost">Rétablir l\'original</button>' : ""}
      ${!t.integre ? '<button id="t-del" class="ghost">Supprimer</button>' : ""}
      <span id="t-msg" class="small muted">${t.integre ? (t.personnalise ? "Modifié" : "Fourni") : "Perso"}</span>
    </div>
    <details class="more" open><summary>Prompt complet envoyé à l'IA locale</summary><div id="t-preview"></div></details>`;
  const parts = $("#t-parties");
  (t.parties || []).forEach((p) => parts.appendChild(partRow(p)));
  $("#t-addpart").onclick = () => { parts.appendChild(partRow()); tplChanged(); };
  ["#t-nom", "#t-desc", "#t-contexte", "#t-roles", "#t-criteres", "#t-consignes", "#t-amorce", "#t-cq", "#t-cr", "#t-trame"].forEach((s) => $(s).oninput = tplChanged);
  ["#t-docs", "#t-verbatim", "#t-moteur", "#t-lexique"].forEach((s) => $(s).onchange = tplChanged);
  renderPreview(t.apercu);
  $("#t-save").onclick = async () => {
    try { await api(url, { method: "PUT", json: tplFromForm() }); log(`Modèle « ${$("#t-nom").value} » enregistré`); loadTemplates(t.id); }
    catch (e) { $("#t-msg").textContent = "✖ " + e.message; }
  };
  $("#t-copy").onclick = async () => {
    const nom = prompt("Nom du nouveau modèle :", `${t.nom} (copie)`); if (!nom) return;
    const n = await api("/api/modeles", { method: "POST", json: { nom, copier_de: t.id } }); loadTemplates(n.id);
  };
  const reset = $("#t-reset"); if (reset) reset.onclick = async () => { if (confirm("Revenir à la version fournie avec Scribo ? Vos modifications seront perdues.")) { await api(url, { method: "DELETE" }); loadTemplates(t.id); } };
  const del = $("#t-del"); if (del) del.onclick = async () => { if (confirm(`Supprimer le modèle « ${t.nom} » ?`)) { await api(url, { method: "DELETE" }); tplCur = null; loadTemplates(); } };
  const def = $("#t-def"); if (def) def.onclick = async () => { await api(url + "/defaut", { method: "POST" }); loadTemplates(t.id); };
}
$("#tpl-import").onclick = () => $("#tpl-file").click();
$("#tpl-file").onchange = async () => {
  const f = $("#tpl-file").files[0]; if (!f) return;
  const fd = new FormData(); fd.append("fichier", f);
  try { const r = await api("/api/modeles/importer", { method: "POST", body: fd }); log(`Modèle « ${r.nom} » importé`); loadTemplates(r.id); }
  catch (e) { logErr(e); }
  finally { $("#tpl-file").value = ""; }
};
$("#tpl-new").onclick = async () => {
  const nom = prompt("Nom du nouveau modèle :", "Entretien");
  if (!nom) return;
  try { const n = await api("/api/modeles", { method: "POST", json: { nom } }); loadTemplates(n.id); } catch (e) { logErr(e); }
};

// ------------------------------------------------------------------ préparation d'entretien (modèle « trame »)
let prepTimer = null;
function currentTemplate() { return TPL.modeles.find((t) => t.id === $("#sel-modele").value); }
async function updatePrepCard() {
  const t = currentTemplate();
  const show = !!t && t.moteur === "trame";
  $("#prep-card").classList.toggle("hidden", !show);
  if (!show) return;
  const d = await api("/api/preparation");
  if (d && d.html && d.modele === t.id) {
    $("#prep-doc").innerHTML = d.html; $("#prep-fiche").value = d.fiche || ""; $("#prep-nom").value = d.candidat || "";
    $("#prep-state").textContent = `Brouillon enregistré (${(d.maj || "").replace("T", " ")}) — il sera utilisé au démarrage`;
  } else {
    const full = await api("/api/modeles/" + encodeURIComponent(t.id));
    $("#prep-doc").innerHTML = full.trame_html || "";
    $("#prep-state").textContent = "Pas encore préparé : collez la fiche puis « Préparer les questions »";
  }
}
$("#sel-modele").onchange = () => updatePrepCard().catch(logErr);
$("#prep-go").onclick = async () => {
  const t = currentTemplate(); if (!t) return;
  if (!$("#prep-fiche").value.trim() && !confirm("Aucune fiche collée : préparer des questions génériques ?")) return;
  $("#prep-go").disabled = true; $("#prep-state").textContent = "L'IA prépare les questions… (environ 1 minute)";
  try {
    const r = await api("/api/preparation/generer", { method: "POST", json: { modele: t.id, fiche: $("#prep-fiche").value, candidat: $("#prep-nom").value } });
    $("#prep-doc").innerHTML = r.html;
    $("#prep-state").textContent = `✔ ${r.remplis}/${r.a_remplir} emplacements remplis${r.duree_s ? ` en ${Math.round(r.duree_s)} s` : ""} — relisez et retouchez si besoin`;
  } catch (e) { $("#prep-state").textContent = "✖ " + e.message; }
  finally { $("#prep-go").disabled = false; }
};
function savePrepSoon() {
  clearTimeout(prepTimer);
  prepTimer = setTimeout(async () => {
    const t = currentTemplate(); if (!t) return;
    try { await api("/api/preparation", { method: "PUT", json: { modele: t.id, fiche: $("#prep-fiche").value, candidat: $("#prep-nom").value, html: $("#prep-doc").innerHTML } });
      $("#prep-state").textContent = "Retouches enregistrées"; } catch (e) { /* trame vide : rien à garder */ }
  }, 1200);
}
$("#prep-doc").oninput = savePrepSoon; $("#prep-nom").oninput = savePrepSoon;
$("#prep-copy").onclick = () => copyText($("#prep-doc").innerText, fixedColors($("#prep-doc").innerHTML)).then(() => log("Trame copiée : collez-la dans Google Docs (Ctrl+V)"));
$("#prep-cad").onclick = () => copyText($("#prep-doc").innerText, $("#prep-doc").innerHTML).then(() => log("Trame copiée : collez-la dans votre éditeur (Ctrl+V)"));
$("#prep-clear").onclick = async () => {
  if (!confirm("Effacer la préparation en cours ?")) return;
  await api("/api/preparation", { method: "DELETE" }); $("#prep-fiche").value = ""; $("#prep-nom").value = ""; updatePrepCard();
};

// ------------------------------------------------------------------ paramètres
async function saveSetting(json) {
  try { await api("/api/parametres", { method: "PUT", json }); $("#p-msg").textContent = "✔ Enregistré"; }
  catch (e) { $("#p-msg").textContent = "✖ " + e.message; }
  setTimeout(() => { $("#p-msg").textContent = ""; }, 2500);
}
async function loadSettings() {
  const [p, src] = await Promise.all([api("/api/parametres"), api("/api/sources").catch(() => ({ micros: [] }))]);
  $("#p-langue").value = p.langue;
  $("#p-maj").checked = p.maj_actives;
  $("#p-mode").value = p.presentiel ? "presentiel" : "ligne";
  const mics = [...new Set(src.micros.map((m) => m.name))];
  if (p.micro_prefere && !mics.includes(p.micro_prefere)) mics.push(p.micro_prefere);
  $("#p-micro").innerHTML = `<option value="">Micro par défaut de Windows</option>` +
    mics.map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
  $("#p-micro").value = p.micro_prefere || "";
  $("#p-cible").innerHTML = `<option value="">—</option>` +
    Object.entries(p.profils).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("");
  $("#p-cible").value = p.application_preferee || "";
  fillTemplateSelect($("#p-modele"), TPL.defaut);
  $("#p-version").textContent = "v" + p.version;
  $("#p-asr").textContent = "Whisper " + p.asr;
  $("#p-llm").textContent = "Ollama · " + p.llm;
  if (!$("#p-licence").textContent) $("#p-licence").textContent = await api("/api/licence");
  hkLoad().catch(() => {});
}
$("#p-langue").onchange = async () => {
  await saveSetting({ langue: $("#p-langue").value });
  setLang($("#p-langue").value);   // toute l'interface passe dans la nouvelle langue (i18n.js)
};
$("#p-theme").onchange = () => applyTheme($("#p-theme").value);
$("#p-maj").onchange = () => saveSetting({ maj_actives: $("#p-maj").checked });
$("#p-mode").onchange = () => saveSetting({ presentiel: $("#p-mode").value === "presentiel" }).then(() => { modeTouched = false; loadSources(); });
$("#p-micro").onchange = () => saveSetting({ micro_prefere: $("#p-micro").value }).then(loadSources);
$("#p-cible").onchange = () => saveSetting({ application_preferee: $("#p-cible").value }).then(loadSources);
$("#p-modele").onchange = async () => {
  try { await api("/api/modeles/" + encodeURIComponent($("#p-modele").value) + "/defaut", { method: "POST" });
    $("#p-msg").textContent = "✔ Enregistré"; await refreshTemplates(); }
  catch (e) { $("#p-msg").textContent = "✖ " + e.message; }
};
// langue enregistrée dans config.yaml (i18n.js a déjà appliqué celle mémorisée par le navigateur, pour l'affichage immédiat)
api("/api/parametres").then((p) => setLang(p.langue)).catch(() => {});

refreshTemplates().then(() => updatePrepCard()).catch((e) => log("Modèles : " + e.message, true));
loadSources().catch(logErr);
connectWS();
poll();
