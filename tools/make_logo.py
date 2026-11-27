"""Génère le logo de Scribo (écusson de police + micro) — reproductible.

    .venv\\Scripts\\python.exe tools\\make_logo.py

Sorties (versionnées) :
  rpma/ui/static/logo.png      512 px  (en-tête de l'interface)
  rpma/ui/static/favicon.png    64 px
  rpma/ui/static/rpma.ico      16 à 256 px (fenêtre, barre des tâches, raccourci du Bureau)

Dessin sur une toile de 1024 px puis réduction (anticrénelage). En dessous de 48 px, une
variante simplifiée (micro agrandi, sans ondes) reste lisible.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "rpma" / "ui" / "static"
S = 1024

NAVY_TOP = (30, 58, 138)
NAVY_BOTTOM = (10, 20, 52)
GOLD = (232, 185, 49)
GOLD_DARK = (176, 128, 18)
SHIELD_IN = (17, 33, 84)
WHITE = (246, 248, 252)


def _bezier(p0, p1, p2, p3, n=40):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def shield(cx=512, top=150, bottom=900, half=280, scale=1.0, cy=520):
    """Écusson : bord supérieur en couronne, flancs droits, pointe en bas."""
    def tr(p):
        return (cx + (p[0] - cx) * scale, cy + (p[1] - cy) * scale)

    tl, tc, trr = (cx - half, top + 55), (cx, top), (cx + half, top + 55)
    right = _bezier(trr, (cx + half, top + 300), (cx + half, top + 300), (cx + half, top + 330), 8)
    right += _bezier((cx + half, top + 330), (cx + half, bottom - 190), (cx + 150, bottom - 70), (cx, bottom))
    top_edge = _bezier(tl, (cx - half * 0.55, top + 55), (cx - half * 0.25, top), tc)
    top_edge += _bezier(tc, (cx + half * 0.25, top), (cx + half * 0.55, top + 55), trr)
    left = [(2 * cx - x, y) for x, y in reversed(right)]
    return [tr(p) for p in top_edge + right + left]


def draw_mic(d: ImageDraw.ImageDraw, cx=512, cy=470, k=1.0, waves=True):
    def r(v):
        return v * k

    # capsule
    d.rounded_rectangle((cx - r(62), cy - r(175), cx + r(62), cy + r(85)), radius=r(62), fill=WHITE)
    # grille (trois fentes sombres)
    if k >= 1.0 and waves:
        for dy in (-95, -55, -15):
            d.rounded_rectangle((cx - r(34), cy + r(dy), cx + r(34), cy + r(dy + 14)), radius=r(7), fill=SHIELD_IN)
    # étrier en U
    w = r(26)
    d.arc((cx - r(112), cy - r(110), cx + r(112), cy + r(160)), start=0, end=180, fill=WHITE, width=int(w))
    # pied
    d.rectangle((cx - r(13), cy + r(155), cx + r(13), cy + r(235)), fill=WHITE)
    d.rounded_rectangle((cx - r(85), cy + r(228), cx + r(85), cy + r(258)), radius=r(15), fill=WHITE)
    if waves:
        for rad in (178,):
            box = (cx - r(rad), cy - r(rad) - r(30), cx + r(rad), cy + r(rad) - r(30))
            d.arc(box, start=-38, end=38, fill=GOLD, width=int(r(22)))
            d.arc(box, start=142, end=218, fill=GOLD, width=int(r(22)))


def render(simple: bool) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # tuile arrondie avec dégradé vertical
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(NAVY_TOP, NAVY_BOTTOM)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((24, 24, S - 24, S - 24), radius=210, fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    outer = shield()
    d.polygon(outer, fill=GOLD)
    if not simple:
        d.line(outer + [outer[0]], fill=GOLD_DARK, width=10, joint="curve")
    d.polygon(shield(scale=0.84 if not simple else 0.80), fill=SHIELD_IN)
    if simple:
        draw_mic(d, cy=470, k=1.25, waves=False)
    else:
        draw_mic(d, cy=470, k=1.0, waves=True)
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    full, simple = render(False), render(True)
    full.resize((512, 512), Image.LANCZOS).save(OUT / "logo.png", optimize=True)
    simple.resize((64, 64), Image.LANCZOS).save(OUT / "favicon.png", optimize=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
    frames = [(simple if s < 48 else full).resize((s, s), Image.LANCZOS) for s in sizes]
    frames[-1].save(OUT / "rpma.ico", format="ICO", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    # planche de contrôle (non versionnée) : toutes les tailles côte à côte
    sheet = Image.new("RGBA", (sum(sizes) + 10 * len(sizes) + 10, 270), (255, 255, 255, 255))
    x = 10
    for s, f in zip(sizes, frames):
        sheet.paste(f, (x, 260 - s), f)
        x += s + 10
    sheet.save(ROOT / "data" / "logo_planche.png")
    wizard_images(full)
    print("Logo écrit dans", OUT)


def _font(size: int, bold: bool = True):
    from PIL import ImageFont

    for name in (("segoeuib.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def wizard_images(full: Image.Image) -> None:
    """Images de l'installateur (installer/scribo.iss) : bandeau gauche 430x824 (rapport 164:314) et
    vignette 147x147 en haut à droite. Grandes tailles : Inno Setup les réduit selon le DPI."""
    out = ROOT / "installer"
    out.mkdir(exist_ok=True)
    w, h = 430, 824
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(NAVY_TOP, NAVY_BOTTOM)))
    logo = full.resize((300, 300), Image.LANCZOS)
    img.paste(logo, ((w - 300) // 2, 150), logo)
    for text, size, bold, color, y in (("Scribo", 74, True, GOLD, 480), ("Greffier de réunion", 30, False, WHITE, 580),
                                       ("100 % local", 30, False, WHITE, 622)):
        f = _font(size, bold)
        tw = d.textlength(text, font=f)
        d.text(((w - tw) / 2, y), text, font=f, fill=color)
    d.line([(w // 2 - 60, 690), (w // 2 + 60, 690)], fill=GOLD, width=3)
    img.save(out / "assistant.png", optimize=True)
    full.resize((147, 147), Image.LANCZOS).save(out / "assistant_petit.png", optimize=True)


if __name__ == "__main__":
    main()
