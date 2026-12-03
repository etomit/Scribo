"""Modèles de compte rendu : ce que l'IA locale produit après l'enregistrement.

Un modèle = un fichier YAML. L'interface (onglet « Modèles ») les affiche et les édite comme un
formulaire en texte normal ; le YAML n'est que le format de stockage.

  - AUCUN modèle n'est publié : la version publique ne contient qu'un « Compte rendu simple » générique,
    défini dans ce fichier (FALLBACK) pour que l'outil fonctionne ;
  - modèles privés de référence : modeles_prives/*.yaml à la racine du dépôt PRIVÉ (exclus des versions
    publiées par .gitattributes) ;
  - modèles de l'utilisateur : knowledge/modeles/*.yaml (jamais touchés par une mise à jour, jamais publiés).
    Modifier un modèle de référence en crée une copie personnelle du même identifiant, qui le remplace ;
    « Rétablir l'original » supprime cette copie.
  - partage : « Exporter » donne le fichier .yaml d'un modèle, « Importer » l'ajoute chez un autre utilisateur.

Quatre moteurs :
  - « avis »          : récap court, une ligne d'avis par agent évoqué (réunion des sergents) ;
  - « compte_rendu »  : compte rendu détaillé (résumé, décisions, tâches, section par agent) ;
  - « parties »       : moteur libre — des parties à rédiger (titre + consigne) et, en option, une
                        grille de critères notés avec justification ;
  - « trame »         : document à trous (HTML collé depuis Google Docs, couleurs conservées). Avant
                        l'entretien l'IA y écrit les questions personnalisées (fiche du candidat + documents),
                        après l'entretien les réponses du candidat (transcription).
"""

from __future__ import annotations

import re
import threading
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from .env import project_root
from .llm.parts import final_system, notes_system, task_block
from .llm.recap import merge_system, recap_system
from .llm.summarizer import map_system, reduce_system
from .llm.trame import answers_system, preparation_user, questions_system
from .trame_html import Trame

BUILTIN_DIR = project_root() / "modeles_prives"
MOTEURS = {
    "avis": "Récap : une ligne d'avis par personne",
    "compte_rendu": "Compte rendu détaillé (résumé, décisions, tâches, par personne)",
    "parties": "Parties à rédiger + grille de critères (libre)",
    "trame": "Trame à trous : questions préparées avant, réponses écrites après (entretien)",
}
DEFAULT_ID = "recap_sergents"            # modèle préféré s'il existe (modèles privés), sinon repli
FALLBACK_ID = "compte_rendu_simple"


@dataclass
class Partie:
    titre: str
    consigne: str = ""


@dataclass
class Template:
    id: str
    nom: str
    moteur: str = "parties"
    description: str = ""
    contexte: str = ""                    # « Tu analyses… » : qui est l'IA, de quelle situation il s'agit
    roles: str = ""                       # qui parle sur quelle piste (micro = moi…)
    consignes: str = ""                   # règles de rédaction / style
    criteres: list[str] = field(default_factory=list)       # moteur « parties » : grille d'évaluation
    parties: list[Partie] = field(default_factory=list)     # moteur « parties » : sections à écrire
    lexique_rp: bool = True               # correction par le lexique métier (sigles, noms, codes) + relecture LLM
    amorce_whisper: str = ""              # 1re phrase du prompt de Whisper (contexte de la conversation)
    trame_html: str = ""                  # moteur « trame » : document à trous (HTML nettoyé)
    consignes_questions: str = ""         # moteur « trame » : comment préparer les questions
    consignes_reponses: str = ""          # moteur « trame » : comment écrire les réponses
    documents: bool = True                # moteur « trame » : s'appuyer sur knowledge/docs pour les questions
    verbatim: bool = False                # transcription mot pour mot : hésitations (euh…), répétitions, pauses « … »
    # renseignés au chargement
    integre: bool = False                 # existe dans les modèles fournis
    personnalise: bool = False            # une copie de l'utilisateur existe

    def to_yaml_dict(self) -> dict:
        d = {"nom": self.nom, "description": self.description, "moteur": self.moteur,
             "contexte": self.contexte, "roles": self.roles, "consignes": self.consignes,
             "lexique_rp": self.lexique_rp, "amorce_whisper": self.amorce_whisper, "verbatim": self.verbatim}
        if self.moteur == "parties":
            d["criteres"] = list(self.criteres)
            d["parties"] = [{"titre": p.titre, "consigne": p.consigne} for p in self.parties]
        if self.moteur == "trame":
            d.update({"documents": self.documents, "consignes_questions": self.consignes_questions,
                      "consignes_reponses": self.consignes_reponses, "trame_html": self.trame_html})
        return d

    def to_dict(self) -> dict:
        d = asdict(self)
        d["parties"] = [asdict(p) for p in self.parties]
        return d


def _str(v) -> str:
    return "" if v is None else str(v).strip()


def from_dict(tid: str, d: dict) -> Template:
    moteur = _str(d.get("moteur")) or "parties"
    if moteur not in MOTEURS:
        raise ValueError(f"Moteur inconnu « {moteur} » (attendu : {', '.join(MOTEURS)})")
    parties = []
    for p in d.get("parties") or []:
        if isinstance(p, dict) and _str(p.get("titre")):
            parties.append(Partie(_str(p["titre"]), _str(p.get("consigne"))))
        elif isinstance(p, str) and p.strip():
            parties.append(Partie(p.strip()))
    criteres = [c for c in (_str(x) for x in (d.get("criteres") or [])) if c]
    t = Template(id=tid, nom=_str(d.get("nom")) or tid, moteur=moteur, description=_str(d.get("description")),
                 contexte=_str(d.get("contexte")), roles=_str(d.get("roles")), consignes=_str(d.get("consignes")),
                 criteres=criteres, parties=parties, lexique_rp=bool(d.get("lexique_rp", True)),
                 amorce_whisper=_str(d.get("amorce_whisper")),
                 consignes_questions=_str(d.get("consignes_questions")),
                 consignes_reponses=_str(d.get("consignes_reponses")),
                 documents=bool(d.get("documents", True)), verbatim=bool(d.get("verbatim", False)))
    if t.moteur == "trame":
        tr = Trame(str(d.get("trame_html") or ""))
        if not tr.slots():
            raise ValueError("La trame ne contient aucun emplacement à remplir ([VOTRE QUESTION], "
                             "[VOTRE MISE EN SITUATION] ou [LA REPONSE DU CANDIDAT]).")
        t.trame_html = tr.html   # nettoyée : couleurs et mise en forme gardées, rien d'exécutable
    if t.moteur == "parties" and not t.parties:
        raise ValueError("Le moteur « parties » demande au moins une partie (titre + consigne).")
    if len({p.titre for p in t.parties}) != len(t.parties):
        raise ValueError("Deux parties ont le même titre.")
    return t


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:48] or "modele"


class _Literal(str):
    pass


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(_Literal, lambda d, v: d.represent_scalar("tag:yaml.org,2002:str", v, style="|"))


def dump_yaml(t: Template) -> str:
    """YAML lisible : les textes sur plusieurs lignes sont écrits en bloc « | »."""
    def lit(v):
        if isinstance(v, str) and "\n" in v:
            return _Literal(v.rstrip() + "\n")
        if isinstance(v, list):
            return [lit(x) for x in v]
        if isinstance(v, dict):
            return {k: lit(x) for k, x in v.items()}
        return v

    head = (f"# Modèle Scribo « {t.nom} » — édité par l'onglet Modèles de l'interface.\n"
            "# Vous pouvez aussi le modifier ici ; il est relu à chaque compte rendu.\n")
    return head + yaml.dump(lit(t.to_yaml_dict()), Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=110)


def fallback_template() -> Template:
    """Seul modèle présent dans la version publique : générique, sans contenu RP ni exemple réel."""
    return Template(
        id=FALLBACK_ID, nom="Compte rendu simple", moteur="parties",
        description="Résumé, décisions et actions. Importez vos propres modèles (onglet Modèles).",
        contexte="Tu rédiges le compte rendu d'une réunion à partir de sa transcription.",
        parties=[Partie("Résumé", "Les sujets abordés et ce qu'il faut en retenir. 8 à 15 lignes."),
                 Partie("Décisions", "Une décision par ligne. « Aucune » s'il n'y en a pas."),
                 Partie("Actions à mener", "Une ligne par action : qui, quoi, échéance (« non précisé » si absente).")],
        lexique_rp=True, integre=True)


class TemplateStore:
    def __init__(self, user_dir: Path, builtin_dir: Path = BUILTIN_DIR):
        self.user_dir = Path(user_dir)
        self.builtin_dir = Path(builtin_dir)
        self._lock = threading.Lock()

    def _read(self, p: Path) -> Template:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        return from_dict(p.stem, data)

    def list(self) -> list[Template]:
        found: dict[str, Template] = {}
        builtin_ids = {p.stem for p in self.builtin_dir.glob("*.yaml")}
        for d in (self.builtin_dir, self.user_dir):
            if not d.is_dir():
                continue
            for p in sorted(d.glob("*.yaml")):
                try:
                    found[p.stem] = self._read(p)
                except Exception:
                    continue  # un fichier cassé ne doit pas empêcher les autres de s'afficher
        user_ids = {p.stem for p in self.user_dir.glob("*.yaml")} if self.user_dir.is_dir() else set()
        for tid, t in found.items():
            t.integre = tid in builtin_ids
            t.personnalise = tid in user_ids
        if FALLBACK_ID not in found:
            found[FALLBACK_ID] = fallback_template()
        order = {DEFAULT_ID: 0}
        return sorted(found.values(), key=lambda t: (order.get(t.id, 1), t.id == FALLBACK_ID, not t.integre,
                                                     t.nom.lower()))

    def get(self, tid: str | None) -> Template:
        """Modèle demandé, sinon le modèle par défaut (jamais d'exception pour un identifiant inconnu)."""
        for cand in (tid, DEFAULT_ID):
            if not cand:
                continue
            cand = slugify(cand) if not re.fullmatch(r"[a-z0-9_]+", cand) else cand
            for d in (self.user_dir, self.builtin_dir):
                p = d / f"{cand}.yaml"
                if p.exists():
                    t = self._read(p)
                    t.integre = (self.builtin_dir / f"{cand}.yaml").exists()
                    t.personnalise = (self.user_dir / f"{cand}.yaml").exists()
                    return t
            if cand == FALLBACK_ID:
                return fallback_template()
        # version publique sans aucun modèle : le compte rendu simple intégré
        if tid and tid not in (DEFAULT_ID, FALLBACK_ID):
            raise FileNotFoundError(f"Modèle introuvable : {tid}")
        return fallback_template()

    def save(self, data: dict, tid: str | None = None) -> Template:
        tid = tid or slugify(_str(data.get("nom")))
        if not re.fullmatch(r"[a-z0-9_]+", tid):
            tid = slugify(tid)
        t = from_dict(tid, data)
        with self._lock:
            self.user_dir.mkdir(parents=True, exist_ok=True)
            (self.user_dir / f"{tid}.yaml").write_text(dump_yaml(t), encoding="utf-8")
        return self.get(tid)

    def delete(self, tid: str) -> str:
        """Supprime la copie personnelle. Retourne « retabli » (modèle fourni) ou « supprime »."""
        p = self.user_dir / f"{tid}.yaml"
        if not p.exists():
            raise FileNotFoundError(tid)
        p.unlink()
        return "retabli" if (self.builtin_dir / f"{tid}.yaml").exists() or tid == FALLBACK_ID else "supprime"

    # ------------------------------------------------------------------ partage entre utilisateurs
    def export_yaml(self, tid: str) -> tuple[str, str]:
        """(nom de fichier, contenu YAML) d'un modèle, à envoyer à quelqu'un."""
        t = self.get(tid)
        return f"{t.id}.yaml", dump_yaml(t)

    def import_yaml(self, filename: str, content: str, replace: bool = False) -> Template:
        """Ajoute un modèle reçu (fichier .yaml exporté). Sans « replace », un modèle du même nom est conservé
        et le modèle importé reçoit un nouvel identifiant."""
        data = yaml.safe_load(content) or {}
        if not isinstance(data, dict) or not data.get("nom"):
            raise ValueError("Ce fichier n'est pas un modèle Scribo (champ « nom » absent).")
        base = slugify(Path(filename or "").stem or str(data["nom"]))
        exists = (self.user_dir / f"{base}.yaml").exists() or (self.builtin_dir / f"{base}.yaml").exists()
        tid = base if (replace or not exists) else self.new_id(str(data["nom"]))
        return self.save(data, tid)

    def new_id(self, nom: str) -> str:
        base = slugify(nom)
        tid, n = base, 2
        while (self.user_dir / f"{tid}.yaml").exists() or (self.builtin_dir / f"{tid}.yaml").exists():
            tid, n = f"{base}_{n}", n + 1
        return tid


# ---------------------------------------------------------------------------- aperçu des prompts
def prompt_preview(t: Template, agents_txt: str = "(liste des agents connus)") -> list[dict]:
    """Les prompts exactement tels que l'IA locale les reçoit (la transcription est remplacée par un repère)."""
    tr = "[TRANSCRIPTION HORODATÉE : « [HH:MM:SS] Nom : texte », une ligne par intervention]"
    if t.moteur == "avis":
        return [{"etape": "Lecture de la transcription (par morceaux de ~5 000 jetons)", "systeme": recap_system(t),
                 "utilisateur": f"AGENTS CONNUS (matricule : nom) :\n{agents_txt}\n\nTRANSCRIPTION (1/N) :\n{tr}"},
                {"etape": "Fusion des morceaux (réunions longues)", "systeme": merge_system(t),
                 "utilisateur": f"AGENTS CONNUS :\n{agents_txt}\n\nNOTES DES MORCEAUX (dans l'ordre) : [JSON]"}]
    if t.moteur == "compte_rendu":
        return [{"etape": "Extraction par morceau", "systeme": map_system(t),
                 "utilisateur": f"Participants identifiés : …\n\nMORCEAU 1/N de la transcription :\n{tr}"},
                {"etape": "Compte rendu final", "systeme": reduce_system(t),
                 "utilisateur": "Participants identifiés : …\n\nEXTRACTIONS DES MORCEAUX (dans l'ordre) : [JSON]"}]
    if t.moteur == "trame":
        return [{"etape": "AVANT l'entretien — préparation des questions (bouton « Préparer les questions »)",
                 "systeme": questions_system(t),
                 "utilisateur": preparation_user(Trame(t.trame_html), "[FICHE DU CANDIDAT COLLÉE]",
                                                 "[EXTRAITS DES DOCUMENTS]" if t.documents else "")},
                {"etape": "APRÈS l'entretien — réponses du candidat (automatique à la fin de l'enregistrement)",
                 "systeme": answers_system(t),
                 "utilisateur": "TRAME (questions préparées) : …\nEMPLACEMENTS À REMPLIR : n=… | RÉPONSE à : ➡️ …\n\n"
                                f"TRANSCRIPTION DE L'ENTRETIEN :\n{tr}"}]
    return [{"etape": "Rédaction directe (transcription courte : tient dans le contexte du modèle)",
             "systeme": final_system(t), "utilisateur": f"{task_block(t)}\n\nTRANSCRIPTION :\n{tr}"},
            {"etape": "Réunion longue — 1) prise de notes par morceau", "systeme": notes_system(t),
             "utilisateur": f"{task_block(t)}\n\nMORCEAU 1/N de la transcription :\n{tr}"},
            {"etape": "Réunion longue — 2) rédaction à partir des notes", "systeme": final_system(t),
             "utilisateur": f"{task_block(t)}\n\nNOTES PRISES SUR TOUTE LA DURÉE (dans l'ordre) : [JSON]"}]
