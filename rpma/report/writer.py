"""Écriture des livrables d'une réunion : transcription et compte rendu (Markdown + JSON)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from rapidfuzz import fuzz, process

from ..llm.recap import render_discord
from ..llm.summarizer import fmt_ts

CONSENT = ("> ⚠️ **Rappel** : cet enregistrement n'est légitime que si tous les participants ont été prévenus "
           "qu'ils sont enregistrés, conformément aux règles de votre organisation (RGPD, règlement intérieur). Ne diffusez pas ce document "
           "hors du cadre prévu.")


def _md_escape(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def write_transcript(meeting_dir: Path, segments: list[dict], meta: dict) -> tuple[Path, Path]:
    md = [f"# Transcription — {meta.get('titre_date', '')}", "", CONSENT, ""]
    for s in segments:
        flag = " _(?)_" if s.get("speaker_method") == "inconnu" else ""
        md.append(f"**[{fmt_ts(s['start'])}] {s['speaker']}**{flag} : {s['text']}  ")
    p_md = meeting_dir / "transcription.md"
    p_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    p_js = meeting_dir / "transcription.json"
    p_js.write_text(json.dumps({"meta": meta, "segments": segments}, ensure_ascii=False, indent=1), encoding="utf-8")
    return p_md, p_js


def write_report(meeting_dir: Path, report: dict, segments: list[dict], participants: list[dict],
                 glossary: list[dict], mentions: dict[str, list[str]], meta: dict) -> tuple[Path, Path]:
    L: list[str] = []
    title = report.get("titre") or "Réunion"
    L += [f"# Compte rendu — {title}", ""]
    L += [f"**Date** : {meta.get('titre_date', '')} · **Durée** : {fmt_ts(meta.get('duree_s', 0))} · "
          f"**Source application** : {meta.get('source_application', '—')}", ""]
    L += [CONSENT, ""]

    if report.get("sortie"):
        L += [f"## {report['sortie']['nom']}", "", report["sortie"]["texte"].strip(), ""]
    elif report.get("recap"):
        L += ["## Récap", "", render_discord(report["recap"]).strip(), ""]

    L += ["## Participants", "", "| Intervenant | Grade | Temps de parole | Interventions | Identification |",
          "|---|---|---|---|---|"]
    for p in participants:
        ident = {"micro": "piste micro (100 %)", "voix-forte": f"voix ({p.get('score', 0):.2f})",
                 "voix": f"voix ({p.get('score', 0):.2f})", "indice": "indice textuel",
                 "renommage": "renommé manuellement", "inconnu": "non identifié"}.get(p.get("method", ""), p.get("method", ""))
        L.append(f"| {_md_escape(p['label'])} | {_md_escape(p.get('grade', ''))} | {fmt_ts(p.get('temps_parole', 0))} | "
                 f"{p.get('nb_interventions', 0)} | {ident} |")
    L.append("")

    if report.get("detaille", True):   # anciens comptes rendus : détaillés
        _detailed_sections(L, report, participants, mentions)

    if report.get("incertitudes"):
        L += ["## Incertitudes", ""] + [f"- {x}" for x in report["incertitudes"]] + [""]

    L += ["## Glossaire des termes rencontrés", ""]
    if glossary:
        L += ["| Terme | Définition | Catégorie | Occurrences |", "|---|---|---|---|"]
        for g in glossary:
            L.append(f"| {_md_escape(g['terme'])} | {_md_escape(g['definition'])} | {g['categorie']} | {g['occurrences']} |")
    else:
        L.append("_Aucun terme du lexique rencontré._")
    L.append("")

    L += ["## Transcription complète", "", "<details><summary>Afficher</summary>", ""]
    for s in segments:
        L.append(f"**[{fmt_ts(s['start'])}] {s['speaker']}** : {s['text']}  ")
    L += ["", "</details>", ""]

    q = meta.get("qualite", {})
    L += ["## Informations techniques", "",
          f"- Modèle ASR final : {meta.get('asr_modele', '?')} · LLM : {meta.get('llm_modele', '?')}",
          f"- Corrections lexique (déterministes) : {q.get('corrections_lexique', 0)} · "
          f"relecture LLM acceptées : {q.get('corrections_llm', 0)} / proposées : {q.get('corrections_llm_proposees', 0)}",
          f"- Temps de traitement : {q.get('duree_traitement_s', '?')} s",
          f"- Généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')} par Scribo (100 % local)", ""]

    p_md = meeting_dir / "compte_rendu.md"
    p_md.write_text("\n".join(L), encoding="utf-8")
    p_js = meeting_dir / "compte_rendu.json"
    p_js.write_text(json.dumps({"meta": meta, "participants": participants, "compte_rendu": report,
                                "glossaire": glossary, "mentions": mentions}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return p_md, p_js


def _detailed_sections(L: list[str], report: dict, participants: list[dict], mentions: dict) -> None:
    """Compte rendu détaillé (moteur « compte_rendu ») : résumé, décisions, tâches, par agent."""
    L += ["## Résumé", "", report.get("resume", "").strip() or "_Non disponible._", ""]

    L += ["## Décisions", ""]
    decs = report.get("decisions") or []
    if decs:
        L += ["| # | Décision | Par | Moment | Certitude |", "|---|---|---|---|---|"]
        for i, d in enumerate(decs, 1):
            L.append(f"| {i} | {_md_escape(d.get('decision', ''))} | {_md_escape(d.get('par', ''))} | "
                     f"{_md_escape(d.get('moment', ''))} | {_md_escape(d.get('certitude', ''))} |")
    else:
        L.append("_Aucune décision explicite relevée._")
    L.append("")

    L += ["## Tâches", ""]
    tasks = report.get("taches") or []
    if tasks:
        L += ["| Qui | Quoi | Échéance | Moment | Certitude |", "|---|---|---|---|---|"]
        for t in tasks:
            L.append(f"| {_md_escape(t.get('qui', ''))} | {_md_escape(t.get('quoi', ''))} | "
                     f"{_md_escape(t.get('echeance', 'non précisé'))} | {_md_escape(t.get('moment', ''))} | "
                     f"{_md_escape(t.get('certitude', ''))} |")
    else:
        L.append("_Aucune tâche explicite relevée._")
    L.append("")

    L += ["## Points à suivre", ""]
    pts = report.get("points_a_suivre") or []
    L += [f"- {p.get('point', '')}" + (f" _( {p['moment']} )_" if p.get("moment") else "") for p in pts] or ["_Aucun._"]
    L.append("")

    L += ["## Par agent", ""]
    by_agent = {a.get("agent", ""): a for a in report.get("par_agent") or []}
    for p in participants:
        a = by_agent.get(p["label"]) or _fuzzy_get(by_agent, p["label"]) or {}
        L += [f"### {p['label']}" + (f" — {p['grade']}" if p.get("grade") else ""), ""]
        L.append(f"_Temps de parole : {fmt_ts(p.get('temps_parole', 0))} · {p.get('nb_interventions', 0)} interventions_")
        L.append("")
        if a.get("synthese"):
            L += [a["synthese"], ""]
        for key, title_ in (("interventions_cles", "Interventions clés"), ("positions", "Positions"),
                            ("taches_confiees", "Tâches confiées")):
            items = a.get(key) or []
            if items:
                L.append(f"**{title_}**")
                L += [f"- {x}" for x in items]
                L.append("")
        codes = list(dict.fromkeys((a.get("codes_procedures") or []) + mentions.get(p["label"], [])))
        if codes:
            L += ["**Codes / procédures mentionnés** : " + ", ".join(codes), ""]
        if not a and not codes:
            L += ["_Pas d'intervention significative relevée._", ""]


def _fuzzy_get(d: dict, label: str):
    if not d:
        return None
    best = process.extractOne(label, list(d), scorer=fuzz.WRatio, score_cutoff=85)
    return d[best[0]] if best else None
