"""Compte rendu par résumé hiérarchique (map -> reduce) avec le LLM local.

1. MAP : la transcription est découpée en morceaux (~5 000 jetons) ; pour chacun le modèle
   extrait résumé, décisions, tâches, points à suivre et apports de chaque agent (JSON strict).
2. REDUCE : les extractions sont fusionnées (par groupes si nécessaire) en un compte rendu
   unique, dédoublonné, avec une synthèse par agent.
Le modèle doit indiquer `certitude` et n'utiliser QUE la transcription : « non précisé »
plutôt qu'une échéance ou un responsable inventé.
"""

from __future__ import annotations

import json
import logging

from .client import OllamaClient, estimate_tokens

log = logging.getLogger(__name__)

CERT = {"type": "string", "enum": ["certaine", "probable", "incertaine"]}

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "resume": {"type": "string"},
        "decisions": {"type": "array", "items": {"type": "object", "properties": {
            "decision": {"type": "string"}, "par": {"type": "string"}, "moment": {"type": "string"},
            "certitude": CERT}, "required": ["decision", "par", "moment", "certitude"]}},
        "taches": {"type": "array", "items": {"type": "object", "properties": {
            "qui": {"type": "string"}, "quoi": {"type": "string"}, "echeance": {"type": "string"},
            "moment": {"type": "string"}, "certitude": CERT}, "required": ["qui", "quoi", "echeance", "moment", "certitude"]}},
        "points_a_suivre": {"type": "array", "items": {"type": "object", "properties": {
            "point": {"type": "string"}, "moment": {"type": "string"}}, "required": ["point"]}},
        "par_agent": {"type": "array", "items": {"type": "object", "properties": {
            "agent": {"type": "string"},
            "interventions_cles": {"type": "array", "items": {"type": "string"}},
            "positions": {"type": "array", "items": {"type": "string"}},
            "taches_confiees": {"type": "array", "items": {"type": "string"}},
            "codes_procedures": {"type": "array", "items": {"type": "string"}},
        }, "required": ["agent", "interventions_cles", "positions", "taches_confiees", "codes_procedures"]}},
        "incertitudes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["resume", "decisions", "taches", "points_a_suivre", "par_agent", "incertitudes"],
}

FINAL_SCHEMA = json.loads(json.dumps(ITEM_SCHEMA))
FINAL_SCHEMA["properties"]["par_agent"]["items"]["properties"]["synthese"] = {"type": "string"}
FINAL_SCHEMA["properties"]["par_agent"]["items"]["required"].append("synthese")
FINAL_SCHEMA["properties"]["titre"] = {"type": "string"}
FINAL_SCHEMA["required"].append("titre")

RULES = """Règles impératives :
- Écris en français, de façon factuelle et concise.
- N'utilise QUE ce qui est dit dans la transcription. N'invente rien : ni nom, ni date, ni chiffre, ni décision.
- Si une information manque (responsable, échéance…), écris « non précisé ».
- Si un passage est ambigu ou mal transcrit, marque l'élément « incertaine » et signale-le dans « incertitudes ».
- Les intervenants sont désignés EXACTEMENT par le nom figurant avant les « : » dans la transcription.
  « Intervenant N » = personne non identifiée : garde ce libellé.
- « moment » = horodatage [HH:MM:SS] du passage concerné.
- Une décision est un choix acté par le groupe ou un supérieur ; une tâche est une action confiée à quelqu'un.
- Conserve les codes radio (10-13, Code 4…) et sigles (LSPD, EMS…) tels quels."""

CONTEXTE = "Tu rédiges des comptes rendus de réunions."


def _ctx(template) -> tuple[str, str]:
    if template is None:
        return CONTEXTE, RULES
    ctx = template.contexte or CONTEXTE
    if template.roles:
        ctx += "\n" + template.roles
    return ctx, (template.consignes or RULES)


def map_system(template=None) -> str:
    ctx, rules = _ctx(template)
    return (ctx + "\nOn te donne UN MORCEAU d'une transcription horodatée avec le nom des intervenants.\n"
            "Extrais les éléments demandés pour ce morceau uniquement.\n" + rules)


def reduce_system(template=None) -> str:
    ctx, rules = _ctx(template)
    return (ctx + "\nTu rédiges le compte rendu FINAL. On te donne les extractions de plusieurs morceaux successifs "
            "de la même réunion.\nFusionne-les : un résumé global (8 à 15 phrases, structuré par sujets), décisions et "
            "tâches dédoublonnées, points à suivre, et pour CHAQUE intervenant une section consolidée avec une "
            "« synthese » de 2 à 4 phrases. Donne un titre court à la réunion.\n" + rules)


def format_transcript(segments: list[dict]) -> str:
    return "\n".join(f"[{fmt_ts(s['start'])}] {s['speaker']} : {s['text']}" for s in segments)


def fmt_ts(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


def split_segments(segments: list[dict], max_tokens: int) -> list[list[dict]]:
    chunks, cur, size = [], [], 0
    for s in segments:
        n = estimate_tokens(s["text"]) + 12
        if cur and size + n > max_tokens:
            chunks.append(cur)
            # léger recouvrement : 3 derniers segments pour garder le fil
            cur = cur[-3:]
            size = sum(estimate_tokens(x["text"]) + 12 for x in cur)
        cur.append(s)
        size += n
    if cur:
        chunks.append(cur)
    return chunks


def summarize(segments: list[dict], llm: OllamaClient, participants: list[dict], lexicon_hint: str = "",
              chunk_tokens: int = 5000, progress=None, template=None) -> dict:
    """Produit le compte rendu structuré (dict conforme à FINAL_SCHEMA)."""
    if not segments:
        return {"titre": "Réunion vide", "resume": "Aucune parole détectée.", "decisions": [], "taches": [],
                "points_a_suivre": [], "par_agent": [], "incertitudes": []}
    part_txt = "\n".join(f"- {p['label']}" + (f" — {p['grade']}" if p.get("grade") else "") for p in participants)
    chunks = split_segments(segments, chunk_tokens)
    steps = len(chunks) + 1
    partials = []
    for i, ch in enumerate(chunks):
        user = (f"Participants identifiés :\n{part_txt}\n\n{lexicon_hint}\n\n"
                f"MORCEAU {i + 1}/{len(chunks)} de la transcription :\n{format_transcript(ch)}")
        partials.append(llm.chat_json(map_system(template), user, ITEM_SCHEMA))
        log.info("Morceau %d/%d résumé (%s)", i + 1, len(chunks), llm.last_stats)
        if progress:
            progress((i + 1) / steps)

    # REDUCE hiérarchique : on regroupe tant que l'ensemble dépasse la fenêtre de contexte
    budget = max(2000, llm.num_ctx // 2)
    level = partials
    while True:
        blob = json.dumps(level, ensure_ascii=False)
        if estimate_tokens(blob) <= budget or len(level) == 1:
            break
        avg = max(1, estimate_tokens(blob) // len(level))
        size = max(2, budget // avg)
        groups = [level[i:i + size] for i in range(0, len(level), size)]
        level = [llm.chat_json(map_system(template), "Fusionne ces extractions successives en une seule :\n" +
                               json.dumps(g, ensure_ascii=False), ITEM_SCHEMA) for g in groups]

    user = (f"Participants identifiés :\n{part_txt}\n\nEXTRACTIONS DES MORCEAUX (dans l'ordre) :\n"
            + json.dumps(level, ensure_ascii=False, indent=1))
    final = llm.chat_json(reduce_system(template), user, FINAL_SCHEMA)
    if progress:
        progress(1.0)
    final["_morceaux"] = len(chunks)
    return final
