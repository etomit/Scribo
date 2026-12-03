"""Exporte le vocabulaire de Scribo pour la version navigateur (navigateur/config.json).

    .venv\\Scripts\\python.exe tools\\exporter_navigateur.py              # pour ce PC (navigateur/config.json)
    .venv\\Scripts\\python.exe tools\\exporter_navigateur.py --public     # version en ligne : rien de personnel

--public : lexique d'exemple de la version publique (publication/defauts/knowledge), sans les documents ni les
modèles personnels : le site en ligne reste neutre, quel que soit le lexique de ce PC.

Contenu : la phrase d'amorce de Whisper (comme la passe finale de Scribo pour le modèle d'entretien), les
remplacements du lexique (variantes -> forme canonique) et les motifs d'hallucination de Whisper. La page ne
peut pas lire knowledge/lexique.yaml (YAML) ni utiliser le normaliseur Python : on lui donne l'essentiel en JSON.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma import env  # noqa: E402

env.setup()
from rpma.asr.engine import HALLUCINATIONS  # noqa: E402
from rpma.config import Config  # noqa: E402
from rpma.services import Services  # noqa: E402

MODELE = "entretien_embauche_rp"


def common_words(n: int = 30000) -> list[str]:
    """Mots français courants : jamais « corrigés » vers un terme du vocabulaire (même garde-fou que Scribo)."""
    from wordfreq import top_n_list

    return [w for w in top_n_list("fr", n) if len(w) >= 3]


def vocabulary(s, public: bool = False, min_count: int = 3) -> list[str]:
    """Formes à reconnaître : termes du lexique, noms d'agents, et vocabulaire propre des documents
    (knowledge/docs/*.md) : sigles et noms propres présents au moins `min_count` fois, hors mots courants.
    public=True : ni noms d'agents, ni noms propres des documents (internes : ils peuvent citer des personnes),
    seulement leurs sigles."""
    from collections import Counter

    from wordfreq import zipf_frequency

    words = {t.canonique for t in s.lexicon.terms} | {c.code for c in s.lexicon.codes if not c.code[0].isdigit()}
    if not public:
        words |= {part for a in s.lexicon.agents for part in (a.nom or "").split() if len(part) > 2}
    counts: Counter = Counter()
    for p in ([] if public else sorted((ROOT / "knowledge" / "docs").glob("*.md"))):
        text = p.read_text(encoding="utf-8", errors="ignore")
        counts.update(re.findall(r"\b[A-Z][A-Z0-9-]{1,7}\b", text))                         # sigles
        if not public:
            counts.update(re.findall(r"(?<![.!?]\s)(?<!^)\b[A-ZÉÈ][a-zéèêàâîïôûç]{3,}\b", text))  # noms propres
    for w, n in counts.items():
        if n >= min_count and zipf_frequency(w.lower(), "fr") < 3.0 and not w.isdigit():
            words.add(w)
    return sorted(w for w in words if len(w) >= 3)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--public", action="store_true", help="version en ligne : sans noms d'agents ni noms propres des documents")
    ap.add_argument("--sortie", default=str(ROOT / "navigateur" / "config.json"))
    ap.add_argument("--apps-script", action="store_true",
                    help="script du Google Doc (navigateur/apps_script.gs) avec le vocabulaire privé")
    args = ap.parse_args()
    s = Services(Config.load())
    if args.apps_script:
        # vocabulaire PRIVÉ, gardé dans le script du Google Doc de l'utilisateur : amorce avec les noms des présents,
        # et ce que la version publique n'a pas (noms d'agents, noms propres des documents)
        prompt, hot = s.whisper_prompt(None, s.template_for(MODELE))
        extra = sorted(set(vocabulary(s)) - set(vocabulary(s, public=True)))
        prive = {"amorce": (prompt + (" " + hot if hot else "")).strip(), "vocabulaire": extra}
        modele = (ROOT / "navigateur" / "apps_script_modele.gs").read_text(encoding="utf-8")
        assert "const VOCAB_PRIVE = null;" in modele
        dest = ROOT / "navigateur" / "apps_script.gs"
        dest.write_text(modele.replace("const VOCAB_PRIVE = null;",
                                       "const VOCAB_PRIVE = " + json.dumps(prive, ensure_ascii=False) + ";"), encoding="utf-8")
        print(f"{dest} : amorce de {len(prive['amorce'])} caractères, {len(extra)} termes privés")
        return
    personal = {part.lower() for a in s.lexicon.agents for part in [*(a.nom or "").split(), *a.surnoms] if len(part) > 2}
    if args.public:
        # lexique d'exemple public (sans participants) ; amorce = son contexte + hésitations (mot pour mot)
        from rpma.lexicon.model import Lexicon
        from rpma.lexicon.prompt import build_prompt
        from rpma.services import DISFLUENT
        s.lexicon = Lexicon.load(ROOT / "publication" / "defauts" / "knowledge")
        s.lexicon.agents = []          # l'amorce de Whisper ne cite plus les présents
        intro = ((s.lexicon.contexte + ". ") if s.lexicon.contexte else "") + DISFLUENT
        prompt, hot = build_prompt(s.lexicon, s.cfg.asr.prompt.max_tokens, intro=intro)
    else:
        prompt, hot = s.whisper_prompt(None, s.template_for(MODELE))
    pairs: dict[str, str] = {}
    for t in s.lexicon.terms:
        for v in t.variantes:
            v = v.strip()
            if len(v) >= 3 and v.lower() != t.canonique.lower():
                pairs[v.lower()] = t.canonique
    for c in s.lexicon.codes:
        for v in getattr(c, "variantes", []) or []:
            if len(v.strip()) >= 3:
                pairs[v.strip().lower()] = c.code
    # les plus longues d'abord (« elle esse pé dé » avant « pé dé »)
    remplacements = sorted(pairs.items(), key=lambda kv: -len(kv[0]))
    vocab = vocabulary(s, public=args.public)
    out = {"amorce": (prompt + (" " + hot if hot else "")).strip(),
           "remplacements": remplacements,
           "vocabulaire": vocab,
           "mots_courants": common_words(),
           "hallucinations": [h if isinstance(h, str) else h.pattern for h in HALLUCINATIONS]}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if args.public:   # garde-fou : aucun nom d'agent dans la version en ligne
        leaks = sorted(n for n in personal if re.search(rf"(?i)\b{re.escape(n)}\b", json.dumps({k: v for k, v in out.items()
                                                                                         if k != "mots_courants"}, ensure_ascii=False)))
        if leaks:
            sys.exit(f"Noms personnels trouvés dans la version publique : {leaks}")
    dest = Path(args.sortie)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    print(f"{dest} : amorce de {len(out['amorce'])} caractères, {len(remplacements)} remplacements, "
          f"{len(out['hallucinations'])} motifs d'hallucination")
    for pat in out["hallucinations"]:
        re.compile(pat)


if __name__ == "__main__":
    main()
