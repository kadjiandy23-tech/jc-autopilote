"""Moteur « dynamique » : texte cinétique synchronisé sur la voix, icônes, chiffres, mots barrés, logo final.

Inspiré du rythme des vidéos explicatives : il se passe quelque chose toutes les secondes.
"""
import math
import os
import re
import subprocess
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from render import FPS, H, W, clamp, ease_out, ease_out_back, font, hex2rgb, mix, paste_center, with_alpha

THEMES = {
    "clair": {"bg": (248, 245, 242), "grid": (234, 228, 224), "ink": (22, 17, 18), "muted": (155, 145, 145),
              "card": (255, 255, 255)},
    "sombre": {"bg": (14, 8, 9), "grid": (36, 23, 24), "ink": (255, 255, 255), "muted": (150, 138, 138),
               "card": (28, 17, 18)},
}
LOGO_SRC = os.path.join(os.path.dirname(__file__), "logo_jeune_chretien.jpg")
CENTER_Y = 860   # centre de la zone de contenu (au-dessus des boutons de Facebook en bas de l'écran)
TEXT_W = 960
GAP = 34


def nrm(w):
    w = unicodedata.normalize("NFD", w.lower())
    return "".join(c for c in w if c.isalnum())


class Sync:
    """Associe chaque mot affiché au moment où la voix le prononce."""

    def __init__(self, words, start):
        self.words = [(nrm(w["w"]), w["s"]) for w in words]
        self.i, self.last = 0, start

    def find(self, token, lookahead=8, anywhere=False):
        """anywhere=True : cherche dans toute la phrase sans déplacer le curseur (déclencheurs explicites
        d'icônes, d'étapes ou de chiffres, qui peuvent viser les mêmes mots qu'un autre élément)."""
        t = nrm(token)
        if t:
            rng = range(len(self.words)) if anywhere else range(self.i, min(len(self.words), self.i + lookahead))
            for j in rng:
                a = self.words[j][0]
                if a == t or (min(len(a), len(t)) >= 4 and (a.startswith(t) or t.startswith(a))):
                    if anywhere:
                        return self.words[j][1]
                    self.i, self.last = j + 1, self.words[j][1]
                    return self.last
        self.last += 0.12
        return self.last


def popv(t, t0, dur=0.28):
    return clamp((t - t0) / dur)


def paste_word(frame, img, x, y, p):
    """Mot qui surgit : glisse de bas en haut, grossit avec un léger rebond."""
    if p <= 0:
        return
    s = 0.6 + 0.4 * ease_out_back(p)
    dy = 30 * (1 - ease_out(p))
    paste_center(frame, img, x + img.width / 2, y + img.height / 2 + dy, s, clamp(p * 2.2))


def paste_word_fade(frame, img, x, y, p):
    """Variante : fondu, vient d'en haut, sans rebond (pour varier les entrées d'une scène à l'autre)."""
    if p <= 0:
        return
    e = ease_out(p)
    s = 0.92 + 0.08 * e
    dy = -24 * (1 - e)
    paste_center(frame, img, x + img.width / 2, y + img.height / 2 + dy, s, clamp(p * 2.0))


# ---------------- éléments ----------------

class TextEl:
    STYLES = {"gros": ("extrabold", 132), "moyen": ("bold", 92), "italique": ("serif_bi", 124),
              "petit": ("semibold", 52)}

    def __init__(self, spec, th, acc, variant=0):
        self.spec, self.th, self.acc, self.variant = spec, th, acc, variant
        style = spec.get("style", "gros")
        fname, size = self.STYLES[style]
        text = spec["txt"] if style == "italique" else spec["txt"].upper()
        words = []
        for part in re.split(r"(\*[^*]+\*)", text):
            a = part.startswith("*") and part.endswith("*")
            for w in part.strip("*").split():
                # « . », « , » et « … » collés au mot précédent ; « ? » « ! » « : » gardent l'espace français
                if words and re.fullmatch(r"[.,…]+", w):
                    words[-1] = (words[-1][0] + w, words[-1][1])
                elif words and words[-1][0].endswith(("'", "’")):
                    # « d' » + mot en couleur : on les colle (sinon « D' APPELÉS »)
                    words[-1] = (words[-1][0] + w, words[-1][1] or a)
                else:
                    words.append((w, a or style == "italique"))
        strike = {nrm(w) for w in spec.get("barre", "").split()}
        while True:
            fnt = font(fname, size)
            sp = fnt.getlength(" ")
            lines, cur, cw = [], [], 0
            for w, a in words:
                ww = fnt.getlength(w)
                if cur and cw + sp + ww > TEXT_W:
                    lines.append(cur)
                    cur, cw = [], 0
                cw += (sp if cur else 0) + ww
                cur.append((w, a, ww))
            lines.append(cur)
            if len(lines) <= spec.get("lignes_max", 3) or size < 40:
                break
            size -= 6
        asc, desc = fnt.getmetrics()
        lh = int((asc + desc) * 1.02)
        self.h = lh * len(lines)
        self.words = []   # (image, x relatif au centre, y relatif, mot, barré)
        for li, line in enumerate(lines):
            lw = sum(w[2] for w in line) + sp * (len(line) - 1)
            x = -lw / 2
            for w, a, ww in line:
                img = Image.new("RGBA", (int(ww) + 8, asc + desc + 8), (0, 0, 0, 0))
                ImageDraw.Draw(img).text((4, 4), w, font=fnt, fill=acc if a else th["ink"])
                self.words.append([img, x, li * lh, w, nrm(w) in strike, 0.0])
                x += ww + sp
        self.strike_t = None

    def setup(self, sync, first):
        for wd in self.words:
            wd[5] = -1.0 if first else sync.find(wd[3])
        if any(wd[4] for wd in self.words):
            at = self.spec.get("barre_a")
            self.strike_t = sync.find(at) if at else self.words[-1][5] + 0.7
        return [self.words[0][5]] + ([self.strike_t] if self.strike_t else [])

    def draw(self, frame, d, t, top):
        paster = paste_word_fade if self.variant else paste_word
        for img, x, y, w, struck, t0 in self.words:
            p = 1.0 if t0 < 0 else popv(t, t0)
            if struck and self.strike_t and t > self.strike_t:
                k = clamp((t - self.strike_t) / 0.35)
                img = with_alpha(img, 1 - 0.55 * k)
            paster(frame, img, W / 2 + x, top + y, p)
            if struck and self.strike_t and t > self.strike_t:
                k = ease_out(clamp((t - self.strike_t) / 0.3))
                yy = top + y + img.height * 0.55
                d.line((W / 2 + x, yy, W / 2 + x + (img.width - 8) * k, yy), fill=self.acc, width=10)


class NumberEl:
    def __init__(self, spec, th, acc, variant=0):
        self.spec, self.th, self.acc = spec, th, acc
        self.fn, self.fs = font("black", 380), font("serif_bi", 190)
        self.fl = font("bold", 50)
        self.h = 480 if spec.get("label") else 400

    def setup(self, sync, first):
        self.t0 = -1 if first else sync.find(self.spec.get("a", ""), anywhere=True)
        return [self.t0]

    def draw(self, frame, d, t, top):
        p = 1.0 if self.t0 < 0 else popv(t, self.t0, 0.9)
        if p <= 0:
            return
        val = self.spec["valeur"]
        n = round(val * ease_out(p))
        num = f"{self.spec.get('avant', '')}{n:,}".replace(",", " ")
        full = f"{self.spec.get('avant', '')}{val:,}".replace(",", " ")
        suf = self.spec.get("apres", "")
        tw = self.fn.getlength(full) + (self.fs.getlength(suf) + 16 if suf else 0)
        x = W / 2 - tw / 2
        a = clamp(p * 3)
        d.text((x, top - 40), num, font=self.fn, fill=mix(self.th["bg"], self.th["ink"], a))
        if suf:
            d.text((x + self.fn.getlength(full) + 16, top + 140), suf, font=self.fs, fill=mix(self.th["bg"], self.acc, a))
        if self.spec.get("label"):
            lab = self.spec["label"].upper()
            d.text((W / 2 - self.fl.getlength(lab) / 2, top + 410), lab, font=self.fl,
                   fill=mix(self.th["bg"], self.th["muted"], clamp((p - 0.4) * 3)))


def draw_icon(name, size, col, ink):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c, s = size / 2, size * 0.28
    if name == "croix":
        d.rectangle((c - s * 0.18, c - s, c + s * 0.18, c + s), fill=col)
        d.rectangle((c - s * 0.65, c - s * 0.5, c + s * 0.65, c - s * 0.14), fill=col)
    elif name == "livre":
        d.polygon([(c - s, c - s * 0.7), (c - 4, c - s * 0.45), (c - 4, c + s * 0.8), (c - s, c + s * 0.55)], outline=col, width=7)
        d.polygon([(c + s, c - s * 0.7), (c + 4, c - s * 0.45), (c + 4, c + s * 0.8), (c + s, c + s * 0.55)], outline=col, width=7)
    elif name == "horloge":
        d.ellipse((c - s, c - s, c + s, c + s), outline=col, width=8)
        d.line((c, c, c, c - s * 0.65), fill=col, width=8)
        d.line((c, c, c + s * 0.45, c + s * 0.2), fill=col, width=8)
    elif name == "coeur":
        r = s * 0.55
        d.ellipse((c - 2 * r, c - r * 1.6, c, c + r * 0.4), fill=col)
        d.ellipse((c, c - r * 1.6, c + 2 * r, c + r * 0.4), fill=col)
        d.polygon([(c - 2 * r + 2, c - r * 0.35), (c + 2 * r - 2, c - r * 0.35), (c, c + s)], fill=col)
    elif name == "flamme":
        d.ellipse((c - s * 0.6, c - s * 0.1, c + s * 0.6, c + s * 0.95), fill=col)
        d.polygon([(c - s * 0.6, c + s * 0.4), (c, c - s), (c + s * 0.6, c + s * 0.4)], fill=col)
    elif name == "graine":
        d.line((c - s, c + s * 0.6, c + s, c + s * 0.6), fill=ink, width=5)
        d.line((c, c + s * 0.6, c, c - s * 0.4), fill=col, width=8)
        d.ellipse((c, c - s * 0.7, c + s * 0.8, c - s * 0.2), fill=col)
        d.ellipse((c - s * 0.7, c - s * 0.3, c, c + s * 0.15), fill=col)
    elif name == "priere":
        d.polygon([(c - 6, c + s), (c - 6, c - s * 0.4), (c - s * 0.35, c - s), (c - s * 0.7, c + s * 0.2), (c - s * 0.5, c + s)], fill=col)
        d.polygon([(c + 6, c + s), (c + 6, c - s * 0.4), (c + s * 0.35, c - s), (c + s * 0.7, c + s * 0.2), (c + s * 0.5, c + s)], fill=col)
    else:  # étoile
        pts = [(c + s * (1 if i % 2 == 0 else 0.45) * math.sin(i * math.pi / 5),
                c - s * (1 if i % 2 == 0 else 0.45) * math.cos(i * math.pi / 5)) for i in range(10)]
        d.polygon(pts, fill=col)
    return img


class IconEl:
    def __init__(self, spec, th, acc, variant=0):
        self.th, self.acc, self.spec = th, acc, spec
        names = spec["icone"] if isinstance(spec["icone"], list) else [spec["icone"]]
        self.tiles = []
        for n in names:
            tile = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
            td = ImageDraw.Draw(tile)
            td.rounded_rectangle((5, 5, 214, 214), radius=46, fill=th["card"] + (255,), outline=acc, width=6)
            ic = draw_icon(n, 220, acc, th["ink"])
            tile.paste(ic, (0, 0), ic)
            self.tiles.append(tile)
        self.h = 225

    def setup(self, sync, first):
        ats = self.spec.get("a", [])
        ats = ats if isinstance(ats, list) else [ats]
        self.t0 = [(-1 if first else sync.find(ats[i] if i < len(ats) else "", anywhere=True))
                   for i in range(len(self.tiles))]
        return [x for x in self.t0]

    def draw(self, frame, d, t, top):
        n = len(self.tiles)
        for i, (tile, t0) in enumerate(zip(self.tiles, self.t0)):
            cx = W / 2 + (i - (n - 1) / 2) * 270
            cy = top + 110
            p = 1.0 if t0 < 0 else popv(t, t0, 0.35)
            if p <= 0:
                continue
            paste_center(frame, tile, cx, cy, 0.3 + 0.7 * ease_out_back(p), clamp(p * 3))
            ring = clamp((t - max(t0, 0)) / 0.6)
            if 0 < ring < 1 and t0 >= 0:
                r = 110 + 80 * ease_out(ring)
                col = mix(self.th["bg"], self.acc, 1 - ring)
                d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=col, width=4)


class StepsEl:
    def __init__(self, spec, th, acc, variant=0):
        self.th, self.acc, self.items = th, acc, spec["items"]
        self.fn, self.ft = font("serif_bi", 96), font("bold", 70)
        self.row = 132
        self.h = len(self.items) * self.row

    def setup(self, sync, first):
        self.t0 = []
        for it in self.items:
            self.t0.append(-1 if first else sync.find(it.get("a", it["txt"].split()[0]), anywhere=True))
        return list(self.t0)

    def draw(self, frame, d, t, top):
        widest = max(self.fn.getlength("00") + 30 + self.ft.getlength(it["txt"]) for it in self.items)
        x0 = W / 2 - widest / 2
        for i, (it, t0) in enumerate(zip(self.items, self.t0)):
            p = 1.0 if t0 < 0 else popv(t, t0, 0.3)
            if p <= 0:
                continue
            dx = -60 * (1 - ease_out(p))
            a = clamp(p * 2.5)
            y = top + i * self.row
            d.text((x0 + dx, y), f"{i + 1:02d}", font=self.fn, fill=mix(self.th["bg"], self.acc, a))
            d.text((x0 + dx + self.fn.getlength("00") + 30, y + 22), it["txt"], font=self.ft,
                   fill=mix(self.th["bg"], self.th["ink"], a))


class ImageEl:
    """Illustration (dessin / personnage / photo libre de droits) qui montre ce que dit la voix :
    carte arrondie au cadre rouge de la charte, apparition en pop, zoom lent (effet Ken Burns)."""
    BOX_W, BOX_H = 900, 600

    def __init__(self, spec, th, acc, variant=0):
        self.th, self.acc, self.spec = th, acc, spec
        src = Image.open(spec["fichier"]).convert("RGB")
        self.h = spec.get("h", self.BOX_H)
        bw, bh = self.BOX_W, self.h
        # recadrage « cover » un peu plus grand que la boîte, pour pouvoir zoomer
        sc = max(bw * 1.15 / src.width, bh * 1.15 / src.height)
        self.src = src.resize((int(src.width * sc), int(src.height * sc)), Image.LANCZOS)
        self.mask = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(self.mask).rounded_rectangle((0, 0, bw - 1, bh - 1), radius=44, fill=255)
        self.variant = variant

    def setup(self, sync, first):
        self.ts = sync.last
        if first:
            self.t0 = -1
        elif self.spec.get("a"):
            self.t0 = sync.find(self.spec["a"], anywhere=True)
        else:
            self.t0 = self.ts + 0.05   # dès le début de la scène
        return [self.t0]

    def draw(self, frame, d, t, top):
        bw, bh = self.BOX_W, self.h
        p = 1.0 if self.t0 < 0 else popv(t, self.t0, 0.4)
        if p <= 0:
            return
        r = clamp((t - self.ts) / 8.0)
        z = 1.0 + 0.12 * r          # zoom lent
        iw, ih = int(bw * z), int(bh * z)
        big = self.src.resize((max(iw, bw), max(ih, bh)), Image.BILINEAR) if z > 1.001 else self.src
        dx = (big.width - bw) // 2 + (int(30 * r) if self.variant else -int(30 * r))
        dy = (big.height - bh) // 2
        dx = max(0, min(big.width - bw, dx))
        crop = big.crop((dx, dy, dx + bw, dy + bh))
        card = Image.new("RGBA", (bw + 16, bh + 16), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card)
        cd.rounded_rectangle((0, 0, bw + 15, bh + 15), radius=50, fill=self.acc + (255,))
        card.paste(crop, (8, 8), self.mask)
        paste_center(frame, card, W / 2, top + bh / 2, 0.85 + 0.15 * ease_out_back(p), clamp(p * 3))


ELEMENTS = {"texte": TextEl, "chiffre": NumberEl, "icone": IconEl, "etapes": StepsEl, "image": ImageEl}


# ---------------- scènes ----------------

class KinScene:
    def __init__(self, s, th, acc, first, idx=0):
        self.s, self.th, self.acc = s, th, acc
        self.start, self.end = s["_start"], s["_end"]
        variant = idx % 2
        self.els = [ELEMENTS[e.get("k", "texte")](e, th, acc, variant) for e in s["elements"]]
        total = sum(e.h for e in self.els) + GAP * (len(self.els) - 1)
        self.kicker = s.get("kicker")
        top = max(300, CENTER_Y - total / 2)
        self.tops = []
        for e in self.els:
            self.tops.append(top)
            top += e.h + GAP
        sync = Sync(s["_words"], self.start)
        self.events = []
        for i, e in enumerate(self.els):
            # accroche : tout ce qui suit une illustration d'ouverture est visible dès la 1re image
            is_first = first and (i == 0 or isinstance(self.els[0], ImageEl))
            self.events += [x for x in e.setup(sync, is_first) if x is not None and x >= 0]
        self.first = first
        # si le contenu arrive tard (la voix dit d'abord « Quatrième conseil… »), le titre de la scène occupe
        # le centre de l'écran en grand jusque-là : jamais d'écran vide
        t_first = min(self.events) if self.events else self.start
        self.big = None
        if self.kicker and not first and t_first - self.start > 0.7:
            self.big = TextEl({"txt": f"*{self.kicker}*", "style": "gros"}, th, acc)
            self.big_until = t_first
            for wd in self.big.words:
                wd[5] = self.start

    def draw(self, frame, d, t):
        leave = clamp((self.end - t) / 0.22)
        shift = -150 * (1 - ease_out(leave))
        if self.big and t < self.big_until + 0.25:
            # grand titre au centre, qui s'efface et « monte » quand le contenu arrive
            out = clamp((t - self.big_until) / 0.25)
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            self.big.draw(layer, ImageDraw.Draw(layer), t, CENTER_Y - self.big.h / 2)
            layer = with_alpha(layer, 1 - out)
            frame.paste(layer, (0, int(-120 * ease_out(out))), layer)
        if self.kicker:
            f = font("bold", 40)
            lab = f"—  {self.kicker.upper()}"
            a = 1.0 if self.first else clamp((t - (self.big_until if self.big else self.start)) / 0.25)
            # légère respiration continue une fois affiché : jamais d'image totalement figée
            breathe = 0.88 + 0.12 * math.sin((t - self.start) * 2.1) if a >= 1 else 1.0
            d.text((W / 2 - f.getlength(lab) / 2, self.tops[0] - 90 + shift), lab, font=f,
                   fill=mix(self.th["bg"], self.acc, a * leave * breathe))
        if leave < 1:
            # sortie : tout le contenu glisse vers le haut ; on dessine sur un calque pour pouvoir l'estomper
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            for e, top in zip(self.els, self.tops):
                e.draw(layer, ld, t, top)
            layer = with_alpha(layer, leave)
            frame.paste(layer, (0, int(shift)), layer)
        else:
            for e, top in zip(self.els, self.tops):
                e.draw(frame, d, t, top)


class VerseKin:
    def __init__(self, s, th, acc, first, idx=0):
        self.s, self.th, self.acc = s, th, acc
        self.start, self.end, self.first = s["_start"], s["_end"], first
        self.f = font("serif", 64)
        words, sp, lines, cur, cw = s["texte"].split(), self.f.getlength(" "), [], [], 0
        for w in words:
            ww = self.f.getlength(w)
            if cur and cw + sp + ww > 820:
                lines.append(cur)
                cur, cw = [], 0
            cw += (sp if cur else 0) + ww
            cur.append((w, ww))
        lines.append(cur)
        self.box_h = 210 + 90 * len(lines)
        self.top = CENTER_Y - self.box_h / 2
        self.layout = []
        for i, line in enumerate(lines):
            lw = sum(w[1] for w in line) + sp * (len(line) - 1)
            x = W / 2 - lw / 2
            for w, ww in line:
                self.layout.append((w, x, self.top + 160 + i * 90))
                x += ww + sp
        card = Image.new("RGBA", (920, int(self.box_h) + 30), (0, 0, 0, 0))
        sh = Image.new("RGBA", card.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((10, 18, 910, self.box_h + 8), radius=30, fill=(0, 0, 0, 70))
        card.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
        cd = ImageDraw.Draw(card)
        cd.rounded_rectangle((10, 4, 909, self.box_h), radius=30, fill=th["card"] + (255,), outline=acc, width=4)
        fr, fv = font("bebas", 70), font("semibold", 24)
        ref, ver = s["ref"].upper(), s.get("version", "Louis Segond 1910")
        cd.text((460 - fr.getlength(ref) / 2, 34), ref, font=fr, fill=acc)
        cd.text((460 - fv.getlength(ver) / 2, 110), ver, font=fv, fill=th["muted"])
        self.card = card
        self.events = [self.start]

    def draw(self, frame, d, t):
        local = t - self.start
        enter = 1.0 if self.first else clamp(local / 0.3)
        leave = clamp((self.end - t) / 0.22)
        a = min(enter, leave)
        paste_center(frame, self.card, W / 2, self.top + self.box_h / 2 + 10, 0.9 + 0.1 * ease_out_back(enter), a)
        n = sum(1 for w in self.s["_words"] if w["s"] <= t)
        dim = mix(self.th["card"], self.th["ink"], 0.2)
        for i, (w, x, y) in enumerate(self.layout):
            col = self.th["ink"] if i < n else dim
            d.text((x, y), w, font=self.f, fill=mix(self.th["card"], col, a))


def load_logo(th, width=720):
    """Logo Jeune Chrétien détouré : rouge conservé, gris clair (« JEUNE », « J ») recoloré selon le fond."""
    src = Image.open(LOGO_SRC).convert("RGB")
    a = np.asarray(src).astype(np.int16)
    red = (a[..., 0] - a[..., 1]) > 30
    drop = 255 - a[..., 1]
    alpha = np.where(red, np.clip(drop / 200, 0, 1), np.clip(drop / 11, 0, 1))
    out = np.zeros(a.shape[:2] + (4,), dtype=np.uint8)
    ink = np.array(th["ink"])
    out[..., :3] = np.where(red[..., None], a[..., :3], ink)
    out[..., 3] = (alpha * 255).astype(np.uint8)
    img = Image.fromarray(out, "RGBA")
    img = img.crop(img.getbbox())
    return img.resize((width, int(img.height * width / img.width)), Image.LANCZOS)


class LogoScene:
    def __init__(self, s, th, acc, first, idx=0):
        self.s, self.th, self.acc = s, th, acc
        self.start, self.end = s["_start"], s["_end"]
        self.logo = load_logo(th)
        f = font("black", 52)
        pill = Image.new("RGBA", (int(f.getlength("ABONNE-TOI")) + 150, 124), (0, 0, 0, 0))
        pd = ImageDraw.Draw(pill)
        pd.rounded_rectangle((0, 0, pill.width - 1, 123), radius=62, fill=acc)
        pd.text((75, 28), "ABONNE-TOI", font=f, fill=(255, 255, 255))
        self.pill = pill
        self.tag = s.get("tagline", "Un message d'espoir chaque jour")
        sync = Sync(s["_words"], self.start)
        self.t_pill = sync.find("abonne")
        self.events = [self.start, self.t_pill]

    def draw(self, frame, d, t):
        local = t - self.start
        cy = 720
        p = clamp(local / 0.5)
        for k in range(2):  # anneaux qui pulsent derrière le logo
            ph = ((local + k * 0.8) % 1.6) / 1.6
            r = 260 + 260 * ph
            d.ellipse((W / 2 - r, cy - r, W / 2 + r, cy + r), outline=mix(self.th["bg"], self.acc, (1 - ph) * 0.6), width=5)
        paste_center(frame, self.logo, W / 2, cy, 0.5 + 0.5 * ease_out_back(p), clamp(p * 2))
        ft = font("serif_bi", 52)
        a = clamp((local - 0.4) / 0.4)
        d.text((W / 2 - ft.getlength(self.tag) / 2, cy + self.logo.height / 2 + 60), self.tag, font=ft,
               fill=mix(self.th["bg"], self.th["ink"], a))
        pp = popv(t, self.t_pill, 0.35)
        if pp > 0:
            pulse = 1 + 0.04 * math.sin((t - self.t_pill) * 7) if pp >= 1 else 0.3 + 0.7 * ease_out_back(pp)
            paste_center(frame, self.pill, W / 2, cy + self.logo.height / 2 + 230, pulse, clamp(pp * 3))


SCENES = {"kin": KinScene, "verset": VerseKin, "logo": LogoScene}


def build_scenes(timeline, theme, acc):
    th, acc = THEMES[theme], hex2rgb(acc)
    return [SCENES[s["type"]](s, th, acc, i == 0, i) for i, s in enumerate(timeline)], th, acc


def make_background(th):
    bg = Image.new("RGB", (W, H + 60), th["bg"])
    d = ImageDraw.Draw(bg)
    for x in range(0, W + 1, 60):
        d.line((x, 0, x, H + 60), fill=th["grid"], width=2)
    for y in range(0, H + 61, 60):
        d.line((0, y, W, y), fill=th["grid"], width=2)
    # petites croix discrètes à certaines intersections (motif de la marque)
    cross = mix(th["grid"], th["muted"], 0.25)
    for y in range(120, H + 60, 240):
        for x in range((y // 240 % 2) * 120 + 60, W, 240):
            d.line((x - 9, y, x + 9, y), fill=cross, width=3)
            d.line((x, y - 13, x, y + 9), fill=cross, width=3)
    return bg


def render(scenes, th, acc, audio_path, out_path, total, log=print):
    bg = make_background(th)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", str(audio_path), "-map", "0:v", "-map", "1:a",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(total * FPS)
    fb = font("bold", 26)
    try:
        for i in range(n):
            t = i / FPS
            off = int((t * 26) % 60)
            frame = bg.crop((0, off, W, off + H))
            d = ImageDraw.Draw(frame)
            for sc in scenes:
                if sc.start <= t < sc.end:
                    sc.draw(frame, d, t)
            d.rectangle((44, 62, 58, 76), fill=acc)
            d.text((72, 56), "JEUNE CHRÉTIEN", font=fb, fill=th["ink"])
            d.rectangle((0, 0, int(W * t / total), 8), fill=acc)
            proc.stdin.write(frame.tobytes())
            if i % (FPS * 5) == 0:
                log(f"  image {i}/{n}")
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg a échoué pendant l'encodage")
