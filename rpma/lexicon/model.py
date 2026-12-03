"""Chargement du lexique (knowledge/lexique.yaml) et des agents (knowledge/agents.yaml)."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..textnorm import fold


@dataclass
class Term:
    canonique: str
    variantes: list[str] = field(default_factory=list)
    definition: str = ""
    categorie: str = "terme"   # service | unite | grade | lieu | canal | procedure | terme | agent | alphabet
    priorite: int = 5          # 1..10 : 10 = injecté en priorité dans le prompt Whisper
    flou: bool | None = None   # correspondance approximative autorisée ? (défaut : auto)

    @property
    def is_acronym(self) -> bool:
        s = self.canonique.replace(".", "").replace("-", "")
        return 2 <= len(s) <= 7 and s.isupper() and s.isalnum()

    @property
    def acronym_letters(self) -> str:
        return re.sub(r"[^A-Z0-9]", "", self.canonique.upper())

    @property
    def fuzzy_allowed(self) -> bool:
        if self.flou is not None:
            return self.flou
        # Pas de flou sur les sigles ni les mots courts (trop de faux positifs).
        return not self.is_acronym and len(fold(self.canonique).replace(" ", "")) >= 5


@dataclass
class RadioCode:
    code: str            # forme canonique : "10-13", "11-44", "Code 4", "Signal 100"
    signification: str = ""
    priorite: int = 5
    variantes: list[str] = field(default_factory=list)  # erreurs fréquentes de Whisper (« 10 cartes »)

    @property
    def family(self) -> str:
        c = self.code.lower()
        if c.startswith("code"):
            return "code"
        if c.startswith("signal"):
            return "signal"
        return c.split("-")[0]  # "10", "11"

    @property
    def number(self) -> int:
        m = re.findall(r"\d+", self.code)
        return int(m[-1]) if m else -1


@dataclass
class Agent:
    matricule: str
    nom: str
    grade: str = ""
    service: str = ""
    unite: str = ""
    surnoms: list[str] = field(default_factory=list)
    empreinte: str = ""        # chemin relatif (knowledge/voix/xxx.npy)
    moi: bool = False
    notes: str = ""

    @property
    def id(self) -> str:
        return str(self.matricule or self.nom)

    @property
    def label(self) -> str:
        """Nom affiché : « Nom (matricule) »."""
        if self.matricule and self.nom:
            return f"{self.nom} ({self.matricule})"
        return self.nom or str(self.matricule)

    def spoken_forms(self) -> list[str]:
        """Formes sous lesquelles l'agent peut être nommé à l'oral."""
        forms = [self.nom] + list(self.surnoms)
        parts = self.nom.split()
        if len(parts) > 1:
            forms.append(parts[-1])  # nom de famille seul
        if self.matricule:
            forms.append(str(self.matricule))
        return [f for f in dict.fromkeys(f.strip() for f in forms) if f]

    def to_dict(self) -> dict:
        d = {
            "matricule": self.matricule, "nom": self.nom, "grade": self.grade,
            "service": self.service, "unite": self.unite, "surnoms": self.surnoms,
            "empreinte": self.empreinte, "moi": self.moi, "notes": self.notes,
        }
        return {k: v for k, v in d.items() if v not in ("", None, [])} | {"matricule": self.matricule, "nom": self.nom}


class Lexicon:
    """Lexique métier + participants (« agents »), rechargeable à chaud."""

    def __init__(self, terms: list[Term], codes: list[RadioCode], agents: list[Agent],
                 lexique_path: Path | None = None, agents_path: Path | None = None):
        self.terms = terms
        self.codes = codes
        self.agents = agents
        self.lexique_path = lexique_path
        self.agents_path = agents_path
        # Contexte libre (« Réunions d'une équipe produit SaaS… ») : clé « contexte » de lexique.yaml
        self.contexte = ""
        self._lock = threading.RLock()

    # -- chargement ---------------------------------------------------------
    @classmethod
    def load(cls, knowledge_dir: str | Path, agents_path: str | Path | None = None) -> "Lexicon":
        """agents_path : autre liste d'agents (les tests utilisent tests/data/agents_exemple.yaml)."""
        kd = Path(knowledge_dir)
        lp, ap = kd / "lexique.yaml", Path(agents_path) if agents_path else kd / "agents.yaml"
        data = yaml.safe_load(lp.read_text(encoding="utf-8")) if lp.exists() else {}
        adata = yaml.safe_load(ap.read_text(encoding="utf-8")) if ap.exists() else {}
        return cls.from_dicts(data or {}, adata or {}, lp, ap)

    @classmethod
    def from_dicts(cls, data: dict, adata: dict, lp: Path | None = None, ap: Path | None = None) -> "Lexicon":
        terms = []
        for t in data.get("termes", []) or []:
            if not t or not t.get("canonique"):
                continue
            terms.append(Term(
                canonique=str(t["canonique"]),
                variantes=[str(v) for v in (t.get("variantes") or [])],
                definition=str(t.get("definition", "") or ""),
                categorie=str(t.get("categorie", "terme") or "terme"),
                priorite=int(t.get("priorite", 5) or 5),
                flou=t.get("flou"),
            ))
        codes = []
        for c in data.get("codes_radio", []) or []:
            if not c or not c.get("code"):
                continue
            codes.append(RadioCode(code=str(c["code"]), signification=str(c.get("signification", "") or ""),
                                   priorite=int(c.get("priorite", 5) or 5),
                                   variantes=[str(v) for v in (c.get("variantes") or [])]))
        agents = []
        for a in adata.get("agents", []) or []:
            if not a or not (a.get("nom") or a.get("matricule")):
                continue
            agents.append(Agent(
                matricule=str(a.get("matricule", "") or ""),
                nom=str(a.get("nom", "") or ""),
                grade=str(a.get("grade", "") or ""),
                service=str(a.get("service", "") or ""),
                unite=str(a.get("unite", "") or ""),
                surnoms=[str(s) for s in (a.get("surnoms") or [])],
                empreinte=str(a.get("empreinte", "") or ""),
                moi=bool(a.get("moi", False)),
                notes=str(a.get("notes", "") or ""),
            ))
        lex = cls(terms, codes, agents, lp, ap)
        lex.contexte = str(data.get("contexte", "") or "").strip()
        return lex

    # -- accès ----------------------------------------------------------------
    def code_map(self) -> dict[str, dict[int, RadioCode]]:
        """{famille: {numéro: code}} — ex. {"10": {13: RadioCode("10-13")}}."""
        out: dict[str, dict[int, RadioCode]] = {}
        for c in self.codes:
            out.setdefault(c.family, {})[c.number] = c
        return out

    def acronyms(self) -> dict[str, Term]:
        return {t.acronym_letters: t for t in self.terms if t.is_acronym}

    def agent_terms(self) -> list[Term]:
        """Les noms d'agents deviennent des termes pour la correction floue et le prompt.

        On ne remplace JAMAIS un surnom par le nom complet (« Jordan » reste « Jordan ») :
        seules les fautes d'orthographe d'un nom sont corrigées (« Kesler » -> « Kessler »).
        Les surnoms servent aux indices d'identification (rpma/speakers/hints.py).
        """
        out, seen = [], set()
        for a in self.agents:
            if not a.nom:
                continue
            forms = [a.nom] + [p for p in a.nom.split() if len(p) >= 4]
            for f in forms:
                if (k := fold(f)) in seen:
                    continue
                seen.add(k)
                out.append(Term(canonique=f, variantes=[], categorie="agent", priorite=8,
                                definition=f"{a.grade} {a.service} matricule {a.matricule}".strip()))
        return out

    def all_terms(self) -> list[Term]:
        return self.terms + self.agent_terms()

    def me(self) -> Agent | None:
        return next((a for a in self.agents if a.moi), None)

    def find_agent(self, ident: str) -> Agent | None:
        f = fold(str(ident))
        for a in self.agents:
            if fold(a.id) == f or fold(a.nom) == f or fold(str(a.matricule)) == f:
                return a
        return None

    # -- sauvegarde des agents (l'UI les modifie) ----------------------------
    def save_agents(self) -> None:
        if not self.agents_path:
            return
        with self._lock:
            existing = {}
            if self.agents_path.exists():
                existing = yaml.safe_load(self.agents_path.read_text(encoding="utf-8")) or {}
            existing["agents"] = [a.to_dict() for a in self.agents]
            header = ("# Participants connus : identifiant, nom, fonction, surnoms oraux et empreinte vocale.\n"
                      "# Fichier modifié par l'interface ; vous pouvez aussi l'éditer à la main.\n")
            self.agents_path.write_text(header + yaml.safe_dump(existing, allow_unicode=True, sort_keys=False),
                                        encoding="utf-8")
