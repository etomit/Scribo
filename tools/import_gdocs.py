"""Importe / met à jour les documents Google (partagés « lecture via le lien ») dans knowledge/docs/.

    python tools\\import_gdocs.py                 # importe la liste par défaut (knowledge/sources_google.yaml)
    python tools\\import_gdocs.py URL [URL…]      # importe des liens précis

Docs Google -> Markdown (texte) ; Sheets Google -> un fichier .md par onglet (tableau CSV converti).
Seul le téléchargement initial utilise Internet ; les fichiers sont ensuite indexés localement.
"""

from __future__ import annotations

import csv
import html as _html
import io
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "knowledge" / "docs"
SOURCES = ROOT / "knowledge" / "sources_google.yaml"


class _Text(HTMLParser):
    BLOCK = {"p", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "table"}

    def __init__(self):
        super().__init__()
        self.out: list[str] = []
        self.skip = 0
        self.prefix = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "title"):
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag in ("h1", "h2", "h3", "h4"):
            self.out.append("#" * int(tag[1]) + " ")
        if tag == "li":
            self.out.append("- ")
        if tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    txt = "".join(p.out).replace("‌", "").replace("‏", "").replace("\xa0", " ")
    txt = re.sub(r"[ \t]+\n", "\n", txt)
    return re.sub(r"\n\s*\n+", "\n\n", txt).strip()


def slug(s: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", s, flags=re.UNICODE).strip().replace(" ", "_")
    return s[:80] or "document"


def fetch_doc(client: httpx.Client, doc_id: str) -> tuple[str, str]:
    # « mobilebasic » est servi directement par docs.google.com (pas de redirection vers un CDN)
    r = client.get(f"https://docs.google.com/document/d/{doc_id}/mobilebasic")
    r.raise_for_status()
    title = re.search(r"<title>(.*?)</title>", r.text, re.S)
    title = re.sub(r"\s*-\s*Google.*$", "", _html.unescape(title.group(1))).strip() if title else doc_id
    return title, html_to_text(r.text)


def fetch_sheet(client: httpx.Client, sheet_id: str) -> list[tuple[str, str]]:
    r = client.get(f"https://docs.google.com/spreadsheets/d/{sheet_id}/htmlview")
    r.raise_for_status()
    title = re.search(r"<title>(.*?)</title>", r.text, re.S)
    title = re.sub(r"\s*-\s*Google.*$", "", _html.unescape(title.group(1))).strip() if title else sheet_id
    gids = sorted(set(re.findall(r"gid=(\d+)", r.text))) or ["0"]
    names = dict(re.findall(r'"(\d{1,12})"\s*:\s*\{[^}]*?"name"\s*:\s*"([^"]+)"', r.text))
    out = []
    for gid in gids:
        c = client.get(f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq", params={"tqx": "out:csv", "gid": gid})
        if c.status_code != 200 or not c.text.strip():
            continue
        rows = [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(c.text))]
        rows = [r for r in rows if any(r)]
        if not rows:
            continue
        lines = []
        for row in rows:
            cells = [x.replace("\n", " ").replace("|", "/") for x in row if x]
            if cells:
                lines.append(" | ".join(cells))
        tab = names.get(gid, f"onglet {gid}")
        out.append((f"{title} — {tab}", "\n".join(lines)))
    return out


def main(urls: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    if not urls and SOURCES.exists():
        urls = yaml.safe_load(SOURCES.read_text(encoding="utf-8")).get("liens", [])
    with httpx.Client(follow_redirects=False, timeout=30) as client:
        for url in urls:
            m = re.search(r"/(document|spreadsheets)/d/([\w-]+)", url)
            if not m:
                print("Lien ignoré :", url)
                continue
            kind, did = m.groups()
            try:
                if kind == "document":
                    title, text = fetch_doc(client, did)
                    path = OUT / f"{slug(title)}.md"
                    path.write_text(f"# {title}\n\nSource : {url}\n\n{text}\n", encoding="utf-8")
                    print(f"✔ {path.name} ({len(text)} caractères)")
                else:
                    for title, text in fetch_sheet(client, did):
                        path = OUT / f"{slug(title)}.md"
                        path.write_text(f"# {title}\n\nSource : {url}\n\n{text}\n", encoding="utf-8")
                        print(f"✔ {path.name} ({len(text)} caractères)")
            except httpx.HTTPError as e:
                print(f"✖ {url} : {e} (le document est-il partagé « tous les utilisateurs disposant du lien » ?)")


if __name__ == "__main__":
    main(sys.argv[1:])
