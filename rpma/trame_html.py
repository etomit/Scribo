"""Trame HTML à trous (entretien…) : lecture, nettoyage et remplissage SANS perdre la mise en forme.

La trame est collée depuis Google Docs (ou Word) : c'est du HTML avec couleurs, gras, emojis. L'IA ne
réécrit jamais ce HTML : on repère les emplacements à remplir (« [VOTRE QUESTION] »,
« [VOTRE MISE EN SITUATION] », « [LA REPONSE DU CANDIDAT] »…) dans le TEXTE, l'IA fournit le texte de
chaque emplacement, et on le remplace dans les nœuds texte — couleurs et styles restent intacts.

Nettoyage : seules des balises et des propriétés de style inoffensives sont gardées (pas de script, pas
d'attribut on…, pas de lien), ce qui permet d'afficher la trame dans l'interface sans risque.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

ALLOWED_TAGS = {"p", "br", "span", "b", "strong", "i", "em", "u", "s", "ul", "ol", "li", "h1", "h2", "h3", "h4",
                "h5", "h6", "div", "table", "thead", "tbody", "tr", "td", "th", "font", "hr", "blockquote", "sup", "sub"}
BLOCK_TAGS = {"p", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "tr", "hr", "blockquote", "table"}
VOID_TAGS = {"br", "hr"}
# label : case à cocher d'une liste de tâches (Tiptap), dont le libellé caché ne doit pas devenir du texte
DROP_CONTENT = {"script", "style", "head", "title", "iframe", "object", "noscript", "template", "label"}
STYLE_PROPS = {"color", "background-color", "font-weight", "font-style", "text-decoration", "font-size",
               "text-align", "margin-left", "padding-left", "list-style-type"}

# Emplacements reconnus : type -> motif
PLACEHOLDERS = {
    "question": r"\[\s*VOTRE\s+QUESTION\s*\]",
    "situation": r"\[\s*VOTRE\s+MISE\s+EN\s+SITUATION\s*\]",
    "reponse": r"\[\s*LA\s+R[ÉE]PONSE\s+DU\s+CANDIDAT\s*\]",
}
_PH_RX = re.compile("|".join(f"(?P<{k}>{v})" for k, v in PLACEHOLDERS.items()), re.IGNORECASE)
# Saut de ligne DANS un emplacement rempli (ex. réponse + relances) : caractère « séparateur de ligne »
# gardé dans le nœud texte (même longueur qu'un « \n », donc positions inchangées), rendu en <br />.
LINE_SEP = "\u2028"
# Mise en avant DANS un emplacement rempli (ex. la question de relance d'un recruteur) : marqueurs invisibles
# (1 caractère chacun, positions inchangées) rendus en <span> gras de la couleur du texte ; absents du texte brut.
EMPH_START, EMPH_END = "\ue000", "\ue001"
EMPH_STYLE = "color:var(--foreground);font-weight:700"   # noir sur Google Docs, clair dans un CAD sombre


def emphasize(text: str) -> str:
    return f"{EMPH_START}{text}{EMPH_END}"


# Couleurs « par variable » : les éditeurs Tiptap (ex. un CAD de serveur) écrivent « color: var(--hue-blue) »,
# variable qui n'existe que sur leur site. Ailleurs (Scribo, Google Docs, fichier) la couleur serait perdue :
# la trame garde la variable (recollée telle quelle dans l'éditeur d'origine, elle suit son thème) et on
# fournit ces valeurs-ci, relevées sur un tel éditeur en thème clair (lisibles sur fond blanc).
# Mêmes valeurs dans style.css (.doc-paper) ; un test vérifie qu'elles concordent.
VAR_COLORS = {"hue-red": "#ab2121", "hue-orange": "#9d3a10", "hue-amber": "#91460d", "hue-green": "#06684c",
              "hue-blue": "#2252c3", "hue-violet": "#7d2ac5", "hue-pink": "#a71e58", "hue-teal": "#116660",
              "muted-foreground": "#525c6e", "foreground": "#000000"}
_VAR_RX = re.compile(r"var\(\s*--([\w-]+)\s*(?:,\s*([^)]*))?\)")


def css_variables() -> str:
    """Déclarations CSS des couleurs par variable (pour un document HTML autonome)."""
    return ";".join(f"--{k}:{v}" for k, v in VAR_COLORS.items())


def fixed_colors(doc: str) -> str:
    """Remplace var(--…) par la couleur réelle (Google Docs et Word ignorent les variables CSS)."""
    return _VAR_RX.sub(lambda m: VAR_COLORS.get(m.group(1)) or (m.group(2) or "").strip() or m.group(0), doc)


def _strip_marks(s: str) -> str:
    return s.replace(EMPH_START, "").replace(EMPH_END, "")


def _clean_style(style: str) -> str:
    keep = []
    for decl in style.split(";"):
        if ":" not in decl:
            continue
        prop, val = decl.split(":", 1)
        prop, val = prop.strip().lower(), val.strip()
        if prop in STYLE_PROPS and not re.search(r"url\s*\(|expression|javascript", val, re.I):
            keep.append(f"{prop}:{val}")
    return ";".join(keep)


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens: list[list] = []   # [genre, valeur] ; genre = "tag" (HTML déjà nettoyé) ou "text"
        self.skip = 0

    def _tag(self, tag, attrs, close=False):
        if tag not in ALLOWED_TAGS:
            return
        out = []
        for k, v in attrs:
            k = (k or "").lower()
            if k == "style" and v:
                st = _clean_style(v)
                if st:
                    out.append(f' style="{html.escape(st, quote=True)}"')
            elif k == "color" and tag == "font" and v and re.fullmatch(r"#?[\w]+", v):
                out.append(f' color="{v}"')
        self.tokens.append(["tag", f"<{tag}{''.join(out)}{' /' if close else ''}>", tag])

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_CONTENT:
            self.skip += 1
            return
        if not self.skip:
            self._tag(tag, attrs, close=tag in VOID_TAGS)

    def handle_startendtag(self, tag, attrs):
        if not self.skip:
            self._tag(tag.lower(), attrs, close=True)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if not self.skip and tag in ALLOWED_TAGS and tag not in VOID_TAGS:
            self.tokens.append(["tag", f"</{tag}>", "/" + tag])

    def handle_data(self, data):
        data = _strip_marks(data)
        if not self.skip and data:
            self.tokens.append(["text", data, None])


@dataclass
class Slot:
    n: int                 # numéro (ordre dans le document, à partir de 1)
    genre: str             # question | situation | reponse
    start: int             # position dans le texte à plat
    end: int
    ligne: str             # ligne qui contient l'emplacement (« ➡️ Question 2 : [VOTRE QUESTION] »)
    section: str           # dernière ligne de section au-dessus (« - Ethique et intégration (3 questions) : »)
    question: str = ""     # pour une réponse : la question à laquelle elle répond (texte de la ligne ➡️ au-dessus)


class Trame:
    """Document HTML nettoyé + texte à plat aligné (pour repérer et remplacer les emplacements)."""

    def __init__(self, raw_html: str):
        if raw_html and "<" not in raw_html:  # texte brut collé : une ligne = un paragraphe
            raw_html = "".join(f"<p>{html.escape(line)}</p>" if line.strip() else "<p><br /></p>"
                               for line in raw_html.splitlines())
        p = _Parser()
        p.feed(raw_html or "")
        p.close()
        self.tokens = p.tokens
        self._index()

    def _index(self) -> None:
        parts, self.spans = [], []
        pos = 0
        for i, (kind, val, tag) in enumerate(self.tokens):
            if kind == "text":
                parts.append(val.replace(LINE_SEP, "\n"))
                self.spans.append((i, pos, pos + len(val)))
                pos += len(val)
            elif (tag or "").lstrip("/") in BLOCK_TAGS:
                parts.append("\n")
                pos += 1
        self.text = "".join(parts)

    # ------------------------------------------------------------------ lecture
    @property
    def html(self) -> str:
        return "".join(val if kind == "tag" else html.escape(val, quote=False).replace(LINE_SEP, "<br />")
                       .replace(EMPH_START, f'<span style="{EMPH_STYLE}">').replace(EMPH_END, "</span>")
                       for kind, val, _ in self.tokens)

    def plain_text(self) -> str:
        t = re.sub(r"[ \t]+\n", "\n", _strip_marks(self.text).replace("\xa0", " "))
        return re.sub(r"\n{3,}", "\n\n", t).strip() + "\n"

    def slots(self) -> list[Slot]:
        out: list[Slot] = []
        text = self.text
        for k, m in enumerate(_PH_RX.finditer(text), 1):
            genre = m.lastgroup or "question"
            ls = text.rfind("\n", 0, m.start()) + 1
            le = text.find("\n", m.end())
            ligne = text[ls: le if le >= 0 else len(text)].strip()
            section = ""
            for line in reversed(text[:ls].splitlines()):
                s = line.strip()
                if re.match(r"^[-•]\s|^[-•]?\s*[\U0001F300-\U0001FAFF]", s) or re.search(r"\(\s*(\d+|≈)", s):
                    section = s
                    break
            question = ""
            if genre == "reponse":
                for line in reversed(text[:ls].splitlines()):
                    s = line.strip()
                    if s.startswith("➡") or re.match(r"^(question|mise en situation)", s, re.I):
                        question = s
                        break
            out.append(Slot(k, genre, m.start(), m.end(), _strip_marks(ligne), _strip_marks(section),
                            _strip_marks(question)))
        return out

    # ------------------------------------------------------------------ écriture
    def fill(self, values: dict[int, str]) -> "Trame":
        """Remplace les emplacements numérotés par du texte ; renvoie la trame mise à jour (mise en forme intacte)."""
        repl = [(s.start, s.end, str(values[s.n]).replace("\r", "").replace("\n", LINE_SEP))
                for s in self.slots() if values.get(s.n)]
        for start, end, new in sorted(repl, reverse=True):
            first = True
            for i, a, b in self.spans:
                if b <= start or a >= end:
                    continue
                val = self.tokens[i][1]
                ls, le = max(start, a) - a, min(end, b) - a
                self.tokens[i][1] = val[:ls] + (new if first else "") + val[le:]
                first = False
        self._index()
        return self


def sanitize(raw_html: str) -> str:
    return Trame(raw_html).html
