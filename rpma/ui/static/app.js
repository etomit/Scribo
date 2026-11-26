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

// ------------------------------------------------------------------ onglets
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + b.dataset.tab));
  ({ historique: loadMeetings, agents: loadAgents, lexique: loadLexique, documents: loadDocs }[b.dataset.tab] || (() => {}))();
}));

// ------------------------------------------------------------------ sources & état
async function loadSources() {
  const s = await api("/api/sources");
  const mic = $("#sel-micro");
  mic.innerHTML = `<option value="">Micro par défaut de Windows</option>` +
    s.micros.map((m) => `<option value="${m.index}" ${String(s.micro_defaut || "") && m.name.includes(s.micro_defaut || "§") ? "selected" : ""}>${esc(m.name)}</option>`).join("");
  const cib = $("#sel-cible");
  cib.innerHTML = s.cibles.map((c) => `<option value="${esc(c.key)}" ${c.key === s.cible_defaut ? "selected" : ""}>${esc(c.label)}${c.has_audio ? " 🔊" : ""}</option>`).join("");
  if (s.erreur_micro) log("Micro : " + s.erreur_micro, true);
}
$("#btn-refresh").onclick = loadSources;

let sessionState = null;
function setState(st) {
  sessionState = st;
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

// Enregistrement seul (défaut) : pas de texte pendant la réunion, la transcription est faite à l'arrêt.
function liveMode(direct, s) {
  $("#live-title").textContent = direct ? "Transcription en direct" : "Transcription";
  const hint = $("#live-hint");
  if (direct || !hint) return;
  const etat = s ? s.etat : "";
  hint.innerHTML = etat === "enregistrement"
    ? "<b>● Enregistrement en cours.</b> Rien n'est transcrit pendant la réunion pour laisser le GPU au jeu : "
      + "la transcription précise sera faite à l'arrêt."
    : etat === "pause" ? "<b>❚❚ En pause</b> : rien n'est enregistré."
    : etat === "traitement" ? "Transcription et compte rendu en cours (barre de progression ci-dessus). "
      + "Le résultat apparaîtra dans « Réunions passées »."
    : "Mode enregistrement seul : l'audio est enregistré pendant la réunion, puis transcrit précisément à l'arrêt. "
      + "Le compte rendu apparaît ensuite dans « Réunions passées ».";
}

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
      + (c.length ? ` <br><span class="small">Vos fichiers modifiés ont été conservés (${c.map(esc).join(", ")}) ; la nouvelle version est à côté (« .nouvelle-version »).</span>` : "")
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
    $("#st-models").textContent = (e.direct ? `ASR direct ${e.asr_live} / final ${e.asr_final}` : `ASR ${e.asr_final} (après la réunion)`)
      + ` · LLM ${e.llm_modele} ${e.ollama ? "✔" : "(Ollama arrêté)"}`;
    liveMode(e.direct, e.session);
    majBanner(e);
    pcBanner(e.config_pc);
    $("#first-run").classList.toggle("hidden", e.moi_defini !== false);
    $("#hotkeys").textContent = `Raccourcis globaux (même en jeu) : ${prettyKey(e.raccourcis.demarrer_arreter)} = démarrer/arrêter · ${prettyKey(e.raccourcis.pause)} = pause`;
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
  if (!$("#chk-consent").checked) { alert("Confirmez d'abord que les participants ont été prévenus qu'ils sont enregistrés."); return; }
  try {
    $("#live").innerHTML = "";
    await api("/api/reunion/demarrer", { method: "POST", json: {
      consentement: true, micro: $("#sel-micro").value, cible: $("#sel-cible").value, titre: $("#inp-titre").value,
      micro_actif: $("#chk-mic").checked, application_active: $("#chk-app").checked } });
  } catch (e) { log(e.message, true); }
};
$("#btn-pause").onclick = () => api("/api/reunion/pause", { method: "POST" }).catch((e) => log(e.message, true));
$("#btn-stop").onclick = () => api("/api/reunion/arreter", { method: "POST" }).catch((e) => log(e.message, true));

// ------------------------------------------------------------------ flux temps réel
function segRow(seg) {
  const d = document.createElement("div");
  d.className = "seg" + (seg.track === "micro" ? " me" : "") + (seg.partial ? " partial" : "");
  d.id = "seg-" + seg.id;
  d.innerHTML = `<span class="t">${fmt(seg.start)}</span><span class="who" title="${seg.score ? "similarité " + seg.score : ""}">${esc(seg.speaker)}</span><span>${esc(seg.text)}</span>`;
  return d;
}
function addSeg(seg) {
  const live = $("#live");
  if (live.querySelector("p.muted")) live.innerHTML = "";
  const old = document.getElementById("seg-" + seg.id);
  const row = segRow(seg);
  const atBottom = live.scrollHeight - live.scrollTop - live.clientHeight < 40;
  if (old) old.replaceWith(row); else live.appendChild(row);
  if (atBottom) live.scrollTop = live.scrollHeight;
}

function connectWS() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (m) => {
    const e = JSON.parse(m.data);
    if (e.type === "segment" || e.type === "partial") addSeg(e);
    else if (e.type === "partial_clear") { const o = document.getElementById(`seg-${e.track}-${e.uid}`); if (o) o.remove(); }
    else if (e.type === "status") { if (e.etat) setState(e.etat); if (e.message) log(e.message); }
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
  const m = await api("/api/reunions/" + encodeURIComponent(id));
  const agents = await api("/api/agents");
  const eid = encodeURIComponent(id);
  const segs = m.transcription ? m.transcription.segments : [];
  const spk = speakerStats(segs);
  const agentOpts = agents.map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join("");
  const files = m.fichiers.filter((f) => /\.(md|json|csv)$/.test(f)).map((f) => `<a href="/api/reunions/${eid}/fichier/${encodeURIComponent(f)}" target="_blank">${esc(f)}</a>`).join(" · ");
  const R = m.recap;
  const nMsg = R ? R.messages_discord.length : 0;
  v.innerHTML = `
    <div class="row"><h2 style="flex:1">${esc((m.meta || {}).titre_date || id)}</h2>
      <button id="mv-regen">↻ Régénérer le récap</button><button id="mv-redo" class="ghost">Retraiter tout</button><button id="mv-del" class="ghost">Supprimer</button></div>
    ${m.audio ? `<div class="player"><audio id="mv-audio" controls preload="metadata" src="/api/reunions/${eid}/audio"></audio>
      <a class="small" href="/api/reunions/${eid}/audio" download="${esc(id)}.mp3">Télécharger le MP3</a></div>` : ""}

    ${R ? `<div class="recap-box"><div class="row"><h3 style="flex:1;margin:0">Récap</h3>
      ${R.messages_discord.map((_, i) => `<button class="primary" data-discord="${i}">Copier pour Discord${nMsg > 1 ? ` (${i + 1}/${nMsg})` : ""}</button>`).join("")}
      <button id="mv-gdoc">Copier pour Google Docs</button></div>
      <div class="recap">${md(R.texte)}</div>
      ${nMsg > 1 ? `<p class="muted small">Discord limite un message à 2000 caractères : le récap est découpé en ${nMsg} messages.</p>` : ""}</div>` : ""}

    ${spk.length ? `<div class="card-lite"><h3>Intervenants</h3>
      <p class="muted small">Écoutez un extrait de chaque voix (▶) puis choisissez qui c'est : la transcription et le récap sont mis à jour.</p>
      <div class="speakers">${spk.map((o, k) => `
        <div class="spk" data-k="${k}">
          <button class="play" title="Écouter un extrait" data-t="${o.sample.start}" data-e="${o.sample.end}" ${m.audio ? "" : "disabled"}>▶</button>
          <div class="spk-name"><b>${esc(o.name)}</b><span class="muted small">${fmt(o.total)} de parole · ${o.n} interventions${o.method === "inconnu" ? " · <span class='tag warn'>non identifié</span>" : ""}</span></div>
          <select class="spk-sel"><option value="">C'est…</option>${agentOpts}<option value="__autre">Autre nom…</option></select>
          <button class="spk-ok" disabled>Renommer</button>
          <input class="spk-free hidden" placeholder="Nom de la personne">
        </div>`).join("")}</div>
      <label class="check small"><input type="checkbox" id="mv-learn" checked> Mémoriser la voix de l'agent choisi pour les prochaines réunions</label></div>` : ""}

    ${segs.length ? `<div class="card-lite"><h3>Transcription <span class="muted small">— cliquez une ligne pour l'écouter</span></h3>
      <div class="tr-lines" id="mv-lines">${segs.map((sg) => `<div class="seg line${sg.track === "micro" ? " me" : ""}" data-t="${sg.start}"><span class="t">${fmt(sg.start)}</span><span class="who">${esc(sg.speaker)}</span><span>${esc(sg.text)}</span></div>`).join("")}</div></div>`
      : (m.direct ? "<p class='muted'>Traitement non terminé. Transcription directe :</p>" + m.direct.map((sg) => `<div class="seg"><span class="t">${fmt(sg.start)}</span><span class="who">${esc(sg.speaker)}</span><span>${esc(sg.text)}</span></div>`).join("") : "<p class='muted'>Pas encore de transcription.</p>")}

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
    $("#mv-gdoc").onclick = () => copyText(R.texte, R.html).then(() => log("Récap copié : collez-le dans Google Docs (Ctrl+V)"));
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
        const agent = sel.value !== "__autre" ? sel.value : "";
        const r = await api(`/api/reunions/${eid}/renommer`, { method: "POST", json: {
          ancien: o.name, agent_id: agent, nouveau: agent ? "" : free.value.trim(), apprendre: $("#mv-learn").checked } });
        log(`${o.name} → ${r.label} (${r.segments} interventions)${r.empreinte_mise_a_jour ? ", voix mémorisée" : ""}`);
        showMeeting(id);
      } catch (e) { log(e.message, true); refresh(); }
    };
  });
  $("#mv-regen").onclick = () => api(`/api/reunions/${eid}/regenerer`, { method: "POST" }).then(() => log("Régénération du récap lancée")).catch((e) => log(e.message, true));
  $("#mv-redo").onclick = () => api(`/api/reunions/${eid}/retraiter`, { method: "POST", json: { garder_asr: confirm("Réutiliser la transcription Whisper existante (plus rapide) ?") } }).then(() => log("Retraitement lancé")).catch((e) => log(e.message, true));
  $("#mv-del").onclick = async () => { if (confirm("Supprimer définitivement cette réunion et ses enregistrements ?")) { await api(`/api/reunions/${eid}`, { method: "DELETE" }); loadMeetings(); v.innerHTML = ""; } };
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
  $("#agents").innerHTML = list.map((a) => `<tr><td>${esc(a.matricule)}</td><td>${esc(a.nom)}${a.moi ? ' <span class="tag">moi</span>' : ""}</td><td>${esc(a.grade || "")}</td><td>${a.voix ? `✔ <span class="small muted">(${a.nb_echantillons})</span>` : (a.moi ? '<span class="small muted">piste micro</span>' : '<span class="tag warn">à inscrire</span>')}</td><td><button class="ghost" data-edit="${esc(a.id)}">Modifier</button><button class="ghost" data-del="${esc(a.id)}">✕</button></td></tr>`).join("");
  document.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => {
    const a = list.find((x) => x.id === b.dataset.edit);
    $("#ag-orig").value = a.id; $("#ag-mat").value = a.matricule || ""; $("#ag-nom").value = a.nom || ""; $("#ag-grade").value = a.grade || "";
    $("#ag-service").value = a.service || "LSPD"; $("#ag-unite").value = a.unite || ""; $("#ag-surnoms").value = (a.surnoms || []).join(", "); $("#ag-moi").checked = !!a.moi;
  });
  document.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => { if (confirm("Supprimer cet agent et son empreinte vocale ?")) { await api("/api/agents/" + encodeURIComponent(b.dataset.del), { method: "DELETE" }); loadAgents(); } });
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
  if (!id) { alert("Enregistrez ou sélectionnez d'abord l'agent (bouton Modifier)."); return; }
  const fd = new FormData();
  fd.append("source", $("#en-source").value); fd.append("secondes", $("#en-sec").value);
  fd.append("cible", $("#sel-cible").value || ""); fd.append("micro", $("#sel-micro").value || "");
  if ($("#en-source").value === "fichier") { if (!$("#en-file").files[0]) { alert("Choisissez un fichier audio"); return; } fd.append("fichier", $("#en-file").files[0]); }
  $("#en-msg").textContent = $("#en-source").value === "fichier" ? "Analyse…" : `Enregistrement : faites parler l'agent pendant ${$("#en-sec").value} s…`;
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

loadSources().catch((e) => log(e.message, true));
connectWS();
poll();
