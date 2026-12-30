"""Cartes images pour les publications (1080x1350) et les stories (1080x1920), au style Jeune Chrétien.

Usage : python montage/cartes.py <lot>.json <dossier_sortie>   (copie cloud de AGENT REACH/studio/cards.py)
Types de carte : "verset" (ref, texte), "conseil" (num, titre, detail), "question" (texte, sous_titre).
Les versets passent par la même vérification que les vidéos (versets_verifies.json).
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
import build  # noqa: E402
from kinetic import THEMES, load_logo  # noqa: E402
from render import font, hex2rgb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SIZES = {"publication": (1080, 1350), "story": (1080, 1920)}


def background(w, h, th):
    img = Image.new("RGB", (w, h), th["bg"])
    d = ImageDraw.Draw(img)
    if th.get("sans_grille"):
        return img
    for x in range(0, w + 1, 60):
        d.line((x, 0, x, h), fill=th["grid"], width=2)
    for y in range(0, h + 1, 60):
        d.line((0, y, w, y), fill=th["grid"], width=2)
    return img


def wrap(text, fnt, maxw):
    lines, cur = [], ""
    for w in text.split():
        test = (cur + " " + w).strip()
        if cur and fnt.getlength(test) > maxw:
            lines.append(cur)
            cur = w
        else:
            cur = test
    return lines + ([cur] if cur else [])


def fit(text, fname, maxw, max_lines, start):
    size = start
    while size > 30:
        f = font(fname, size)
        lines = wrap(text, f, maxw)
        if len(lines) <= max_lines:
            return f, lines
        size -= 4
    return f, wrap(text, f, maxw)


def draw_lines(d, lines, f, cx, y, fill, gap=1.15):
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * gap)
    for ln in lines:
        d.text((cx - f.getlength(ln) / 2, y), ln, font=f, fill=fill)
        y += lh
    return y


def card(c, fmt, th, acc, logo):
    """Redessine la carte en réduisant le texte tant qu'il toucherait le logo du bas."""
    for k in (1.0, 0.92, 0.84, 0.76, 0.68):
        img, ok = _card(c, fmt, th, acc, logo, k)
        if ok:
            return img
    raise build.CharteError(f"texte trop long pour une carte {fmt} : {c.get('titre') or c.get('texte')}")


def _card(c, fmt, th, acc, logo, k):
    w, h = SIZES[fmt]
    img = background(w, h, th)
    d = ImageDraw.Draw(img)
    cx, maxw = w / 2, w - 160
    if not th.get("sans_barre"):
        d.rectangle((0, 0, w, 10), fill=acc)
    fb = font("bold", 30)
    d.rectangle((60, 66, 76, 82), fill=acc)
    d.text((92, 58), "JEUNE CHRÉTIEN", font=fb, fill=th["ink"])
    if c.get("serie"):
        fs = font("semibold", 28)
        d.text((w - 60 - fs.getlength(c["serie"].upper()), 60), c["serie"].upper(), font=fs, fill=th["muted"])
    top = 200 if fmt == "publication" else 520
    s = lambda v: int(v * k)  # noqa: E731

    y = top
    if c["type"] == "verset":
        fr = font("bebas", s(96))
        ref = c["ref"].upper()
        d.text((cx - fr.getlength(ref) / 2, top), ref, font=fr, fill=acc)
        fv = font("semibold", 30)
        d.text((cx - fv.getlength("Louis Segond 1910") / 2, top + s(110)), "Louis Segond 1910", font=fv, fill=th["muted"])
        f, lines = fit(f"« {c['texte']} »", "serif", maxw, 7, s(70))
        y = draw_lines(d, lines, f, cx, top + s(190), th["ink"], 1.25)
        if c.get("explication"):
            d.rectangle((cx - 60, y + 24, cx + 60, y + 30), fill=acc)
            f2, l2 = fit(c["explication"], "bold", maxw, 4, s(46))
            y = draw_lines(d, l2, f2, cx, y + 60, th["ink"])
    elif c["type"] == "conseil":
        fn = font("serif_bi", s(220))
        num = f"{c['num']:02d}"
        d.text((cx - fn.getlength(num) / 2, top - 60), num, font=fn, fill=acc)
        f, lines = fit(c["titre"].upper(), "extrabold", maxw, 3, s(96))
        y = draw_lines(d, lines, f, cx, top + s(230), th["ink"], 1.05)
        if c.get("detail"):
            f2, l2 = fit(c["detail"], "serif_bi", maxw, 4, s(58))
            y = draw_lines(d, l2, f2, cx, y + 40, acc, 1.2)
    elif c["type"] == "question":
        fk = font("bold", 40)
        q = "—  " + c.get("surtitre", "QUESTION DU JOUR").upper() + "  —"
        d.text((cx - fk.getlength(q) / 2, top), q, font=fk, fill=acc)
        f, lines = fit(c["texte"].upper(), "extrabold", maxw, 5, s(100))
        y = draw_lines(d, lines, f, cx, top + 110, th["ink"], 1.05)
        if c.get("sous_titre"):
            f2, l2 = fit(c["sous_titre"], "serif_bi", maxw, 3, s(56))
            y = draw_lines(d, l2, f2, cx, y + 40, acc, 1.2)

    lg = logo.copy()
    lg.thumbnail((300, 150))
    logo_y = h - lg.height - (60 if fmt == "publication" else 260)
    img.paste(lg, (int(cx - lg.width / 2), logo_y), lg)
    return img, y + 30 <= logo_y


# Style « texte sur fond » façon Facebook (30/12/2026) : carré, dégradé coloré, grand texte blanc centré.
FONDS = [((200, 16, 30), (120, 6, 20)), ((106, 27, 154), (198, 40, 120)), ((15, 32, 67), (36, 90, 160)),
         ((0, 105, 92), (38, 166, 154)), ((30, 30, 30), (90, 20, 25)), ((230, 81, 0), (200, 16, 30))]


def carte_fond(c, k_fond, logo):
    w = h = 1080
    a, b = FONDS[k_fond % len(FONDS)]
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):  # dégradé diagonal simple
        t = y / h
        d.line((0, y, w, y), fill=tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3)))
    texte = c.get("texte") or c.get("titre") or ""
    for taille in (92, 84, 76, 68, 60, 54):
        f, lines = fit(texte, "extrabold", w - 180, 7, taille)
        asc, desc = f.getmetrics()
        lh = int((asc + desc) * 1.12)
        f2 = l2 = None
        hauteur = lh * len(lines)
        if c.get("sous_titre"):
            f2, l2 = fit(c["sous_titre"], "serif_bi", w - 220, 3, int(taille * 0.55))
            a2, d2 = f2.getmetrics()
            hauteur += 50 + int((a2 + d2) * 1.2) * len(l2)
        if hauteur <= h - 330:
            break
    y = (h - hauteur) / 2 - 30
    y = draw_lines(d, lines, f, w / 2, y, (255, 255, 255), 1.12)
    if l2:
        draw_lines(d, l2, f2, w / 2, y + 50, (255, 235, 220), 1.2)
    fm = font("bold", 30)
    m = "JEUNE CHRÉTIEN"
    d.text((w / 2 - fm.getlength(m) / 2, h - 90), m, font=fm, fill=(255, 255, 255))
    return img


def main(path, out=None):
    lot = json.loads(Path(path).read_text(encoding="utf-8"))
    verses = json.loads((ROOT / "moteur" / "versets_verifies.json").read_text(encoding="utf-8"))
    if lot.get("theme") == "blanc":  # fond blanc pur, sans grille ni barre rouge (demande du 28/12/2026)
        th = dict(THEMES["clair"], bg=(255, 255, 255), sans_grille=True, sans_barre=True)
    else:
        th = THEMES[lot.get("theme", "clair")]
    acc = hex2rgb(lot.get("accent", "#c8101e"))
    logo = load_logo(th, 600)
    out = Path(out) if out else ROOT / "sorties" / lot["id"]
    out.mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(lot["cartes"], 1):
        if c["type"] == "verset":
            v = verses.get(c["ref"])
            if not v or build.norm(c["texte"]) != build.norm(v["texte"]):
                raise build.CharteError(f"verset non vérifié ou différent de la Louis Segond 1910 : {c['ref']}")
        leg = c.get("legende", "")
        if leg:
            build.check({"scenes": [{"type": "titre"}, {"type": "cta"}], "legende": leg,
                         "hashtags": c.get("hashtags", [])})
        for fmt in c.get("formats", ["publication"]):
            name = f"{lot['id']}_{i:02d}_{c['type']}_{fmt}.png"
            if lot.get("style") == "fond" and fmt == "publication":
                carte_fond(c, sum(map(ord, lot["id"])) + i, logo).save(out / name)
            else:
                card(c, fmt, th, acc, logo).save(out / name)
            print("OK", name)
        if leg:
            (out / f"{lot['id']}_{i:02d}_legende.txt").write_text(leg + "\n\n" + " ".join(c.get("hashtags", [])),
                                                                encoding="utf-8")


if __name__ == "__main__":
    try:
        main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    except build.CharteError as e:
        print("REFUSÉ PAR LA CHARTE :", e)
        sys.exit(2)
