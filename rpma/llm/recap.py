"""Récap court d'une réunion, prêt à coller dans Discord ou un Google Doc.

Demande de l'utilisateur (26/11/2026) : pas un long compte rendu, mais un récap simple, une ligne
par agent évoqué, dans le style de la réunion :

    **Avis 70** (favorable) : Bon agent, mérite de up
    **Avis 45** (réservé) : Remonté la semaine passée sur son comportement + up récent, on en attend plus de lui

Les Sergents-Chefs DONNENT UN AVIS, ils ne décident pas des montées : le sens de l'avis (favorable,
défavorable, réservé, non tranché) doit être explicitement dit dans la transcription.

Le LLM (gemma4:12b par défaut) lit la transcription de Whisper et en extrait ces avis ; pour une
longue réunion, extraction par morceaux puis fusion des avis d'un même agent.
Le texte produit est du Markdown compatible Discord (gras, listes, pas de tableau) ; collé dans
Google Docs, il garde sa mise en forme via le bouton « Copier pour Google Docs » (HTML).
"""

from __future__ import annotations

import html
import json
import logging
import re

from .client import OllamaClient
from .summarizer import format_transcript, split_segments

log = logging.getLogger(__name__)

DISCORD_LIMIT = 2000
SENS = ["favorable", "défavorable", "réservé", "non tranché"]

RECAP_SCHEMA = {
    "type": "object",
    "properties": {
        "titre": {"type": "string"},
        "avis": {"type": "array", "items": {"type": "object", "properties": {
            "agent": {"type": "string"},
            "sens": {"type": "string", "enum": SENS},
            "avis": {"type": "string"}, "moment": {"type": "string"}},
            "required": ["agent", "sens", "avis"]}},
        "points": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titre", "avis", "points"],
}

STYLE = """Style attendu (exemples réels, à imiter) :
- agent « 70 », avis « Bon agent, mérite de up »
- agent « 45 », avis « Remonté la semaine passée sur son comportement + up récent, on en attend plus de lui »

IMPORTANT — nature de la réunion : les participants (Sergents-Chefs…) DONNENT UN AVIS sur les agents ; ils ne
décident PAS des montées en grade. N'écris JAMAIS qu'un agent « est promu », « monte », « up validé », « passe
Officier II » : écris l'avis (« avis favorable au up », « pas d'up pour l'instant »…).
« sens » = le sens de l'avis tel qu'il est EXPLICITEMENT exprimé dans la transcription :
  favorable (« c'est favorable », « on peut le monter », « ça part », « mérite de up ») ;
  défavorable (« pas pour l'instant », « non », « il doit faire ses preuves ») ;
  réservé (favorable sous condition, ou réserves fortes) ;
  non tranché (on en parle sans conclure, ou c'est ambigu). Dans le doute : non tranché.
« avis » = les éléments qui justifient cet avis (faits évoqués : remontées, prérequis validés, comportement,
présence…), sans répéter le sens.

Règles :
- Une entrée par agent DONT ON PARLE (évalué, cité pour un up, un avertissement, un recadrage, une félicitation…).
  Ce ne sont pas les personnes qui parlent : ce sont les agents dont on parle.
- Toute AUTRE personne citée dans un avis ou un point (qui a remonté, validé, supervisé, certifié…) s'écrit
  « Grade matricule (Nom) » avec tout ce qui est connu par la transcription ou la liste des agents,
  ex. « Sergent I 18 (Alex Martin) », « Sergent II 63 (Sam Rivera) ». JAMAIS « le 18 », « l'agent 63 » ou un
  nombre seul. Si le grade n'est pas connu : « matricule 18 (Alex Martin) ».
- « agent » = son MATRICULE (nombre) s'il est dit ou s'il se déduit de la liste des agents ci-dessous ;
  sinon le nom tel qu'il est prononcé. Jamais de matricule inventé.
- « avis » = une phrase TRÈS courte, style prise de notes, avec le vocabulaire de la réunion (« up » = promotion,
  « derank », « recadrage », « à surveiller », « bon élément »…). Garde les nuances (« + », « mais »). Pas de phrase de politesse.
- « points » = les autres informations utiles (annonces, consignes, décisions générales), une ligne courte chacune.
  Rien d'autre : pas de résumé de la réunion. Tout ce qui concerne un agent déjà listé dans « avis »
  (remontée, certification, prérequis…) va dans SON avis, pas dans « points ».
- N'invente rien. Si rien ne correspond, liste vide.
- « titre » = 2 à 6 mots (ex. « Réunion des sergents »).
- « moment » = horodatage [HH:MM:SS] du passage."""

SYSTEM = ("Tu prends les notes d'une réunion de service du LSPD (jeu de rôle GTA RP, serveur Baylife).\n"
          "On te donne la transcription horodatée (nom de la personne qui parle avant les « : »).\n" + STYLE)

MERGE_SYSTEM = ("Tu fusionnes les notes prises sur plusieurs morceaux successifs d'une même réunion du LSPD.\n"
                "Regroupe les avis d'un même agent en UNE entrée (avis le plus récent en dernier, relié par « + »),"
                " supprime les doublons dans « points », garde le style télégraphique.\n" + STYLE)


def roster(lex) -> str:
    """Liste des agents connus pour relier noms / surnoms / matricules."""
    lines = []
    for a in getattr(lex, "agents", []):
        alias = ", ".join(a.surnoms) if a.surnoms else ""
        lines.append(f"- {a.matricule} : {a.nom}" + (f" ({a.grade})" if a.grade else "") +
                     (f" — appelé aussi : {alias}" if alias else ""))
    return "\n".join(lines) or "(aucun agent enregistré)"


def make_recap(segments: list[dict], llm: OllamaClient, agents_txt: str = "", chunk_tokens: int = 5000,
               progress=None) -> dict:
    if not segments:
        return {"titre": "Réunion vide", "avis": [], "points": []}
    chunks = split_segments(segments, chunk_tokens)
    parts = []
    for i, ch in enumerate(chunks):
        user = (f"AGENTS CONNUS (matricule : nom) :\n{agents_txt}\n\n"
                f"TRANSCRIPTION ({i + 1}/{len(chunks)}) :\n{format_transcript(ch)}")
        parts.append(llm.chat_json(SYSTEM, user, RECAP_SCHEMA))
        log.info("Récap : morceau %d/%d (%s)", i + 1, len(chunks), llm.last_stats)
        if progress:
            progress((i + 1) / (len(chunks) + (1 if len(chunks) > 1 else 0)))
    if len(parts) == 1:
        recap = parts[0]
    else:
        user = (f"AGENTS CONNUS :\n{agents_txt}\n\nNOTES DES MORCEAUX (dans l'ordre) :\n"
                + json.dumps(parts, ensure_ascii=False, indent=1))
        recap = llm.chat_json(MERGE_SYSTEM, user, RECAP_SCHEMA)
    if progress:
        progress(1.0)
    return clean_recap(recap)


def clean_recap(r: dict) -> dict:
    """Normalise la sortie du LLM (champs manquants, « Avis 70 » répété dans le champ agent…)."""
    avis = []
    for a in r.get("avis") or []:
        agent = re.sub(r"^\s*(avis|agent|matricule)\s*", "", str(a.get("agent", "")), flags=re.I).strip(" :#-")
        texte = str(a.get("avis", "")).strip().rstrip(".")
        sens = str(a.get("sens", "")).strip().lower()
        sens = sens if sens in SENS else "non tranché"
        if agent and texte:
            avis.append({"agent": agent, "sens": sens, "avis": texte[:1].upper() + texte[1:],
                         "moment": a.get("moment", "")})
    points = [str(p).strip().rstrip(".") for p in (r.get("points") or []) if str(p).strip()]
    return {"titre": str(r.get("titre") or "Réunion").strip(), "avis": avis, "points": points}


# ---------------------------------------------------------------------------- mise en forme
def render_discord(recap: dict, date_txt: str = "") -> str:
    """Markdown compatible Discord (et lisible tel quel dans un Google Doc)."""
    head = f"**{recap.get('titre') or 'Réunion'}**" + (f" — {date_txt}" if date_txt else "")
    L = [head, ""]
    if recap.get("avis"):
        L += [f"**Avis {a['agent']}** ({a.get('sens') or 'non tranché'}) : {a['avis']}" for a in recap["avis"]]
    else:
        L.append("_Aucun avis sur un agent relevé._")
    if recap.get("points"):
        L += ["", "**Autres points**"] + [f"- {p}" for p in recap["points"]]
    return "\n".join(L).strip() + "\n"


def split_discord(text: str, limit: int = DISCORD_LIMIT) -> list[str]:
    """Découpe en messages de moins de `limit` caractères, sans couper une ligne."""
    out, cur = [], ""
    for line in text.splitlines(keepends=True):
        if cur and len(cur) + len(line) > limit:
            out.append(cur.rstrip("\n"))
            cur = ""
        cur += line
    if cur.strip():
        out.append(cur.rstrip("\n"))
    return out


def render_html(text: str) -> str:
    """Le même récap en HTML simple (gras, italique, listes) pour un collage propre dans Google Docs."""
    out, in_list = [], False
    for line in text.splitlines():
        s = html.escape(line)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<i>\1</i>", s)
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{s[2:]}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        out.append(f"<p>{s}</p>" if s.strip() else "")
    if in_list:
        out.append("</ul>")
    return "\n".join(x for x in out if x)
