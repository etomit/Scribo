// Scribo — langue de l'interface (français d'origine, anglais en traduction).
// Le texte est écrit en français dans index.html et app.js ; en anglais, chaque texte affiché (même ajouté plus
// tard par app.js) est remplacé à la volée s'il figure dans le dictionnaire. Le texte d'origine est gardé : on peut
// revenir au français sans recharger. Les contenus (transcriptions, comptes rendus, documents) ne sont jamais traduits.
"use strict";

const I18N_EN = {
  // en-tête, onglets
  "Réunion": "Meeting", "Réunions passées": "Past meetings", "Participants & voix": "Participants & voices",
  "Modèles": "Templates", "Modèles d'IA": "AI models", "Lexique": "Lexicon", "Documents": "Documents", "Paramètres": "Settings",
  "Thème": "Theme", "Thème clair": "Light theme", "Thème sombre": "Dark theme", "Comme Windows": "Same as Windows",
  "prêt": "ready", "● enregistrement": "● recording", "pause": "paused", "traitement…": "processing…",
  "arrêt…": "stopping…", "terminé": "done", "erreur": "error",
  "⚠️ Prévenez": "⚠️ Tell", "tous les participants": "all participants", "qu'ils sont enregistrés.": "they are being recorded.",
  // réunion
  "Sources": "Sources", "Type de réunion": "Meeting type",
  "En ligne (Teams, Zoom, Meet, Discord…) : micro + application": "Online (Teams, Zoom, Meet, Discord…): microphone + app",
  "En présentiel (salle) : micro seul, tout le monde autour de ce PC": "In person (room): microphone only, everyone around this PC",
  "Posez le PC ou un micro de conférence au centre de la table. Inscrivez la voix de chaque participant, la vôtre comprise, pour que Scribo mette les bons noms.":
    "Put the PC or a conference microphone in the middle of the table. Enroll every participant's voice, yours included, so Scribo can name them.",
  "Micro (piste « moi »)": "Microphone (\"me\" track)", "Micro de la salle": "Room microphone",
  "Micro par défaut de Windows": "Windows default microphone",
  "Application captée (uniquement ce processus)": "Captured app (this process only)", "Actualiser": "Refresh",
  "micro": "microphone", "application": "app", "Titre (facultatif)": "Title (optional)",
  "Réunion hebdomadaire, briefing…": "Weekly meeting, briefing…", "Compte rendu à produire": "Report to write",
  "J'ai prévenu les participants qu'ils sont enregistrés": "I told the participants they are being recorded",
  "● Démarrer": "● Start", "❚❚ Pause": "❚❚ Pause", "▶ Reprendre": "▶ Resume", "■ Arrêter": "■ Stop",
  "Modifier": "Edit", "État": "Status", "Durée": "Duration", "Micro": "Microphone", "Application": "App",
  "Source": "Source", "CPU outil / GPU": "Tool CPU / GPU", "Ce PC": "This PC",
  "Ajoutez-vous d'abord dans": "First add yourself in", "en cochant": "by ticking", "« C'est moi »": "\"This is me\"",
  ", puis vos collègues.": ", then your colleagues.",
  "Préparation de l'entretien": "Interview preparation", "Nom du candidat (facultatif)": "Candidate name (optional)",
  "Fiche du candidat (copier-coller de la candidature)": "Candidate profile (paste the application)",
  "Expériences, motivations…": "Experience, motivation…", "✨ Préparer les questions": "✨ Prepare the questions",
  "Effacer": "Clear", "Trame préparée": "Prepared grid", "Copier avec la mise en forme": "Copy with formatting",
  "Garde les couleurs d'origine du document": "Keeps the document's original colors",
  "Copier pour Google Docs": "Copy for Google Docs", "Les questions préparées s'afficheront ici.": "The prepared questions will appear here.",
  "Retouches enregistrées": "Edits saved", "Pas encore préparé : collez la fiche puis « Préparer les questions »":
    "Not prepared yet: paste the profile, then \"Prepare the questions\"",
  "L'IA prépare les questions… (environ 1 minute)": "The AI is preparing the questions… (about 1 minute)",
  // réunions passées
  "Réunions": "Meetings", "Sélectionnez une réunion.": "Select a meeting.", "Aucune réunion.": "No meetings yet.",
  "Chargement…": "Loading…", "↻ Régénérer": "↻ Regenerate", "Retraiter tout": "Reprocess all", "Supprimer": "Delete",
  "Modèle de compte rendu": "Report template", "Télécharger le MP3": "Download MP3", "Intervenants": "Speakers",
  "Écouter un extrait": "Play a sample", "C'est…": "This is…", "Le candidat": "The candidate", "Autre nom…": "Other name…",
  "Renommer": "Rename", "Nom de la personne": "Person's name", "Mémoriser cette voix": "Remember this voice",
  "Transcription": "Transcript", "— clic = écouter": "— click = play", "Pas encore de transcription.": "No transcript yet.",
  "Compte rendu complet et fichiers": "Full report and files", "Récap": "Recap", "non identifié": "unidentified",
  "Copier pour Discord": "Copy for Discord",
  // participants
  "Participant": "Participant", "Identifiant (initiales, n° d'employé…)": "ID (initials, employee number…)",
  "Nom": "Name", "Fonction": "Role", "Service": "Department", "Équipe": "Team",
  "Direction, RH, Commercial…": "Management, HR, Sales…", "Équipe produit, support…": "Product team, support…",
  "Surnoms oraux (séparés par des virgules)": "Spoken nicknames (comma-separated)", "C'est moi (piste micro)": "This is me (microphone track)",
  "Enregistrer": "Save", "Nouveau": "New", "Inscrire la voix": "Enroll the voice", "10 à 30 s, la personne seule.": "10 to 30 s, the person alone.",
  "Application (voix dans la visio)": "App (voice in the video call)", "Micro (si la personne parle sur ce PC)": "Microphone (person speaking at this PC)",
  "Fichier audio": "Audio file", "Durée (s)": "Duration (s)", "🎙 Enregistrer la voix": "🎙 Record the voice",
  "Participants connus": "Known participants", "Identifiant": "ID", "Voix": "Voice", "à inscrire": "to enroll",
  "piste micro (voix utile en présentiel)": "microphone track (voice useful in person)", "moi": "me",
  "Direction": "Management", "Chef de projet": "Project manager", "Commercial": "Sales", "Développeur": "Developer",
  "RH": "HR", "Candidat": "Candidate",
  // modèles
  "+ Nouveau": "+ New", "Importer…": "Import…", "Sélectionnez un modèle.": "Select a template.", "défaut": "default",
  "modifié": "edited", "perso": "custom", "modèle par défaut": "default template", "Utiliser par défaut": "Use as default",
  "Description": "Description", "À quoi sert ce modèle": "What this template is for", "Type de document": "Document type",
  "Situation": "Context", "Qui parle": "Who speaks", "Parties à rédiger": "Sections to write",
  "+ Ajouter une partie": "+ Add a section", "Grille d'évaluation (un critère par ligne)": "Evaluation grid (one criterion per line)",
  "Trame du document": "Document grid", "Consignes de rédaction": "Writing instructions",
  "Consignes de rédaction (communes)": "Writing instructions (shared)",
  "Vocabulaire métier (lexique, sigles)": "Business vocabulary (lexicon, acronyms)",
  "Mot pour mot (garde les « euh », répétitions et « … »)": "Word for word (keeps \"um\", repetitions and \"…\")",
  "Phrase d'amorce de la transcription": "Transcription prompt sentence", "Dupliquer": "Duplicate", "Exporter": "Export",
  "Rétablir l'original": "Restore original", "Fourni": "Built-in", "Perso": "Custom", "Modifié": "Edited",
  "Prompt complet envoyé à l'IA locale": "Full prompt sent to the local AI", "Instructions (système)": "Instructions (system)",
  "Message envoyé": "Message sent", "Modifications non enregistrées": "Unsaved changes", "Monter": "Move up",
  "Supprimer la partie": "Delete section", "Ce que l'IA doit écrire dans cette partie": "What the AI should write in this section",
  "Titre de la partie (ex. Partie 2 — Avis)": "Section title (e.g. Part 2 — Opinion)",
  "Préparation des questions (avant l'entretien)": "Question preparation (before the interview)",
  "Écriture des réponses (après l'entretien)": "Writing the answers (after the interview)",
  "Utiliser les documents pour les questions": "Use the documents for the questions",
  // lexique, documents
  "Tester la correction": "Test the correction", "Tester": "Test", "Prompt Whisper généré": "Generated Whisper prompt",
  "Documents de référence (knowledge/docs)": "Reference documents (knowledge/docs)", "Ajouter": "Add",
  "Réindexer tout": "Reindex all", "Aucun document.": "No documents.", "Réindexation…": "Reindexing…",
  // paramètres
  "Général": "General", "Langue de l'interface": "Interface language", "Clair": "Light", "Sombre": "Dark",
  "Mises à jour automatiques": "Automatic updates", "Réunion par défaut": "Default meeting", "En ligne": "Online",
  "En présentiel": "In person", "Micro préféré": "Preferred microphone", "Application préférée": "Preferred app",
  "Compte rendu par défaut": "Default report", "Raccourcis clavier": "Keyboard shortcuts",
  "Démarrer / arrêter": "Start / stop", "Pause / reprise": "Pause / resume",
  "Cliquez dans un champ puis appuyez sur la combinaison voulue.": "Click a field, then press the key combination.",
  "Appuyez sur la combinaison…": "Press the combination…", "Annuler": "Cancel", "À propos": "About", "Version": "Version",
  "IA locale": "Local AI", "Données": "Data", "100 % locales": "100% local", "GitHub": "GitHub", "Nouveautés": "Changelog",
  "Licence MIT © etomit": "MIT License © etomit", "Licence": "License", "✔ Enregistré": "✔ Saved",
  // messages
  "✔ configuration recommandée": "✔ recommended setup", "⚠ configuration minimum (traitement plus long)": "⚠ minimum setup (slower processing)",
  "⚠ en dessous du minimum": "⚠ below minimum", "✖ incompatible": "✖ incompatible", "Compris": "Got it",
  "Mettre à jour et redémarrer": "Update and restart", "Mise à jour…": "Updating…", "Après la réunion": "After the meeting",
  "Retraitement lancé": "Reprocessing started", "Lecture audio impossible pour cette réunion": "Audio playback unavailable for this meeting",
  "Récap copié : collez-le dans Discord (Ctrl+V)": "Recap copied: paste it into Discord (Ctrl+V)",
  "Récap copié : collez-le dans Google Docs (Ctrl+V)": "Recap copied: paste it into Google Docs (Ctrl+V)",
  "Document copié : collez-le dans votre éditeur (Ctrl+V)": "Document copied: paste it into your editor (Ctrl+V)",
  "Trame copiée : collez-la dans Google Docs (Ctrl+V)": "Grid copied: paste it into Google Docs (Ctrl+V)",
  "Trame copiée : collez-la dans votre éditeur (Ctrl+V)": "Grid copied: paste it into your editor (Ctrl+V)",
  "Choisissez un fichier audio": "Choose an audio file", "Analyse…": "Analysing…",
  // boîtes de dialogue
  "Cochez d'abord « J'ai prévenu les participants ».": "First tick \"I told the participants\".",
  "Supprimer ce participant et son empreinte vocale ?": "Delete this participant and their voice print?",
  "Enregistrez ou sélectionnez d'abord le participant (bouton Modifier).": "First save or select the participant (Edit button).",
  "Supprimer définitivement cette réunion et ses enregistrements ?": "Permanently delete this meeting and its recordings?",
  "Réutiliser la transcription Whisper existante (plus rapide) ?": "Reuse the existing Whisper transcript (faster)?",
  "Aucune fiche collée : préparer des questions génériques ?": "No profile pasted: prepare generic questions?",
  "Effacer la préparation en cours ?": "Clear the current preparation?", "Nom du nouveau modèle :": "Name of the new template:",
  "Revenir à la version fournie avec Scribo ? Vos modifications seront perdues.": "Restore the version shipped with Scribo? Your changes will be lost.",
};

// Textes avec une partie variable : [motif, remplacement]
const I18N_EN_RX = [
  [/^(\d\d:\d\d:\d\d) — (.+)$/s, (m, t, msg) => `${t} — ${tr(msg)}`],                               // journal
  [/^(\d\d:\d\d:\d\d) de parole · (\d+) interventions(.*)$/, "$1 talk time · $2 turns$3"],
  [/^(\d\d:\d\d:\d\d)? ?(termine|terminé|a_traiter|traitement|erreur)$/, (m, d, e) => `${d ? d + " " : ""}${I18N_EXTRA[e] || e}`],
  [/^Raccourcis \(même dans une autre application\) : (.+) = démarrer\/arrêter · (.+) = pause$/, "Shortcuts (from any app): $1 = start/stop · $2 = pause"],
  [/^Raccourcis : (.+) = démarrer\/arrêter · (.+) = pause$/, "Shortcuts: $1 = start/stop · $2 = pause"],
  [/^ASR (.+) \(après la réunion\) · LLM (.+?) (✔|\(Ollama arrêté\))$/, (m, a, l, ok) => `ASR ${a} (after the meeting) · LLM ${l} ${ok === "✔" ? "✔" : "(Ollama stopped)"}`],
  [/^(✔ configuration recommandée|⚠ configuration minimum \(traitement plus long\)|⚠ en dessous du minimum|✖ incompatible) · (.+)$/,
    (m, l, rest) => `${tr(l)} · ${rest.replace("pas de GPU NVIDIA", "no NVIDIA GPU").replace(/ Go/g, " GB")}`],
  [/^Index : (\d+) source\(s\) indexée\(s\)\.$/, "Index: $1 source(s) indexed."],
  [/^✔ Voix de (.+) enregistrée \((.+) s de parole\)\.$/, "✔ $1's voice saved ($2 s of speech)."],
  [/^Enregistrement : faites parler la personne pendant (\d+) s…$/, "Recording: let the person speak for $1 s…"],
  [/^Brouillon enregistré \((.*)\) — il sera utilisé au démarrage$/, "Draft saved ($1) — it will be used at start"],
  [/^Modèle « (.+) » (enregistré|importé)$/, (m, n, v) => `Template "${n}" ${v === "enregistré" ? "saved" : "imported"}`],
  [/^Supprimer le modèle « (.+) » \?$/, "Delete the template \"$1\"?"],
  [/^Régénération lancée : (.*)$/, "Regenerating: $1"],
  [/^Découpé en (\d+) messages \(limite Discord\)\.$/, "Split into $1 messages (Discord limit)."],
  [/^Copier pour Discord \((\d+\/\d+)\)$/, "Copy for Discord ($1)"],
  [/^(.+) \(par défaut\)$/, "$1 (default)"],
  [/^✔ (\d+)\/(\d+) emplacements remplis(.*) — relisez et retouchez si besoin$/, (m, a, b, t) => `✔ ${a}/${b} slots filled${t.replace(" en ", " in ")} — review and edit if needed`],
  [/^Mettre à jour et redémarrer$/, "Update and restart"],
];
const I18N_EXTRA = { "a_traiter": "to process", "traitement": "processing", "erreur": "error", "termine": "done", "terminé": "done" };

let LANG = (() => { try { return localStorage.getItem("langue") || "fr"; } catch (e) { return "fr"; } })();
const ORIG = new WeakMap();          // nœud -> texte français d'origine
const ORIG_ATTR = new WeakMap();     // élément -> {attribut: texte d'origine}
const ATTRS = ["placeholder", "title", "aria-label"];
const SKIP = "textarea, script, style, pre, code, [contenteditable], .tr-lines, .doc-paper, .recap, .report, .mono, .licence";

function tr(s) {
  if (LANG !== "en" || !s) return s;
  const k = s.trim();
  if (!k) return s;
  const hit = I18N_EN[k] || I18N_EXTRA[k];
  if (hit) return s.replace(k, hit);
  for (const [rx, rep] of I18N_EN_RX) if (rx.test(k)) return s.replace(k, k.replace(rx, rep));
  return s;
}

function skipped(el) { return !el || (el.closest && el.closest(SKIP)); }

function translateNode(node) {
  if (node.nodeType === 3) {
    if (skipped(node.parentElement)) return;
    if (!ORIG.has(node)) ORIG.set(node, node.nodeValue);
    const src = ORIG.get(node);
    const out = LANG === "en" ? tr(src) : src;
    if (node.nodeValue !== out) node.nodeValue = out;
    return;
  }
  if (node.nodeType !== 1 || skipped(node)) return;
  const saved = ORIG_ATTR.get(node) || {};
  for (const a of ATTRS) {
    if (!node.hasAttribute(a)) continue;
    if (!(a in saved)) saved[a] = node.getAttribute(a);
    const out = LANG === "en" ? tr(saved[a]) : saved[a];
    if (node.getAttribute(a) !== out) node.setAttribute(a, out);
  }
  ORIG_ATTR.set(node, saved);
  for (const c of node.childNodes) translateNode(c);
}

let observing = false;
const observer = new MutationObserver((muts) => {
  observer.disconnect();
  for (const m of muts) {
    if (m.type === "characterData") { ORIG.set(m.target, m.target.nodeValue); translateNode(m.target); }
    else if (m.type === "attributes") {
      const saved = ORIG_ATTR.get(m.target) || {}; saved[m.attributeName] = m.target.getAttribute(m.attributeName);
      ORIG_ATTR.set(m.target, saved); translateNode(m.target);
    } else m.addedNodes.forEach((n) => { if (n.nodeType === 3) ORIG.delete(n); translateNode(n); });
  }
  observe();
});
function observe() {
  observer.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  observing = true;
}

function setLang(l) {
  LANG = l === "en" ? "en" : "fr";
  try { localStorage.setItem("langue", LANG); } catch (e) { /* mémorisé seulement dans config.yaml */ }
  document.documentElement.lang = LANG;
  if (observing) observer.disconnect();
  translateNode(document.body);
  observe();
}

// boîtes de dialogue d'app.js
for (const fn of ["alert", "confirm", "prompt"]) {
  const orig = window[fn].bind(window);
  window[fn] = (msg, ...rest) => orig(tr(String(msg ?? "")), ...rest);
}

document.addEventListener("DOMContentLoaded", () => setLang(LANG));
if (document.readyState !== "loading") setLang(LANG);
