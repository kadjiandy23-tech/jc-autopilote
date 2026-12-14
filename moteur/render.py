"""Rendu motion design 1080x1920 image par image (Pillow) envoyé directement à FFmpeg."""
import math
import os
import random
import re
import subprocess

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30
# Polices livrées avec le projet (moteur/polices) : le moteur tourne pareil sous Windows et sous Linux (GitHub Actions).
_FD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "polices")
FONTS = {
    "black": os.path.join(_FD, "Montserrat-Black.otf"),
    "extrabold": os.path.join(_FD, "Montserrat-ExtraBold.otf"),
    "serif_bi": os.path.join(_FD, "PlayfairDisplay-BoldItalic.ttf"),
    "bold": os.path.join(_FD, "Montserrat-Bold.otf"),
    "semibold": os.path.join(_FD, "Montserrat-SemiBold.otf"),
    "serif": os.path.join(_FD, "PlayfairDisplay-Italic.ttf"),
    "bebas": os.path.join(_FD, "BebasNeue-Regular.otf"),
}
_font_cache = {}


def font(name, size):
    key = (name, size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(FONTS[name], size)
    return _font_cache[key]


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, k):
    return tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))


def ease_out_back(x):
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def ease_out(x):
    return 1 - (1 - x) ** 3


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


# ---------- texte enrichi : les mots entre *étoiles* prennent la couleur d'accent ----------

def parse_rich(text):
    words = []
    for part in re.split(r"(\*[^*]+\*)", text):
        accent = part.startswith("*") and part.endswith("*")
        for w in part.strip("*").split():
            # « . » ou « , » collés au mot précédent (sans espace), en gardant sa couleur
            if words and re.fullmatch(r"[.,…]+", w):
                words[-1] = (words[-1][0] + w, words[-1][1])
            else:
                words.append((w, accent))
    return words


def wrap_rich(words, fnt, maxw, space):
    lines, cur, curw = [], [], 0
    for w, acc in words:
        ww = fnt.getlength(w)
        if cur and curw + space + ww > maxw:
            lines.append(cur)
            cur, curw = [], 0
        curw += (space if cur else 0) + ww
        cur.append((w, acc, ww))
    if cur:
        lines.append(cur)
    return lines


def render_rich_block(text, fname, maxw, colors, start_size=130, max_lines=3, line_gap=1.05):
    """Image RGBA d'un titre centré, taille ajustée automatiquement pour tenir dans maxw et max_lines."""
    words = parse_rich(text.upper())
    size = start_size
    while True:
        fnt = font(fname, size)
        space = fnt.getlength(" ")
        lines = wrap_rich(words, fnt, maxw, space)
        if len(lines) <= max_lines and all(sum(w[2] for w in l) + space * (len(l) - 1) <= maxw for l in lines):
            break
        size -= 6
    asc, desc = fnt.getmetrics()
    lh = int((asc + desc) * line_gap)
    img = Image.new("RGBA", (maxw + 40, lh * len(lines) + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        lw = sum(w[2] for w in line) + space * (len(line) - 1)
        x = (img.width - lw) / 2
        for w, acc, ww in line:
            d.text((x, 10 + i * lh), w, font=fnt, fill=colors["accent"] if acc else colors["text"])
            x += ww + space
    return img


def with_alpha(img, k):
    if k >= 0.999:
        return img
    a = img.getchannel("A").point(lambda v: int(v * k))
    out = img.copy()
    out.putalpha(a)
    return out


def paste_center(frame, layer, cx, cy, scale=1.0, alpha=1.0):
    if alpha <= 0.01:
        return
    if abs(scale - 1) > 0.005:
        layer = layer.resize((max(1, int(layer.width * scale)), max(1, int(layer.height * scale))), Image.BILINEAR)
    layer = with_alpha(layer, alpha)
    frame.paste(layer, (int(cx - layer.width / 2), int(cy - layer.height / 2)), layer)


# ---------- éléments fixes ----------

def make_background(colors):
    bg, acc = hex2rgb(colors["bg"]), hex2rgb(colors["accent"])
    small = Image.new("RGB", (W // 8, H // 8))
    px = small.load()
    for y in range(small.height):
        for x in range(small.width):
            # lueur radiale chaude en bas, vignette sur les bords
            dx, dy = (x - small.width / 2) / small.width, (y - small.height * 0.62) / small.height
            glow = math.exp(-(dx * dx * 6 + dy * dy * 5)) * 0.32
            vig = clamp(1 - ((x / small.width - 0.5) ** 2 + (y / small.height - 0.5) ** 2) * 1.4)
            px[x, y] = mix(mix(bg, acc, glow), (0, 0, 0), 1 - vig)
    return small.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(6))


def make_brand(colors, serie):
    img = Image.new("RGBA", (W, 90), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    acc = hex2rgb(colors["accent"])
    d.rectangle((44, 42, 58, 56), fill=acc)
    d.text((72, 36), "JEUNE CHRÉTIEN", font=font("bold", 26), fill=(255, 255, 255))
    if serie:
        f = font("semibold", 22)
        d.text((W - 44 - f.getlength(serie), 39), serie, font=f, fill=(170, 170, 170))
    return img


class Embers:
    def __init__(self, n=55, seed=7):
        r = random.Random(seed)
        self.p = [(r.uniform(0, W), r.uniform(0, H), r.uniform(25, 90), r.uniform(1.5, 4.5),
                   r.uniform(0, 6.28), r.uniform(0.25, 0.9)) for _ in range(n)]

    def draw(self, d, t, bg, acc):
        for x0, y0, speed, rad, ph, br in self.p:
            y = (y0 - speed * t) % H
            x = x0 + 18 * math.sin(t * 0.7 + ph)
            k = br * (0.6 + 0.4 * math.sin(t * 2 + ph))
            d.ellipse((x - rad, y - rad, x + rad, y + rad), fill=mix(bg, acc, k))


# ---------- scènes ----------

class Scene:
    def __init__(self, data, start, end, colors):
        self.d, self.start, self.end, self.colors = data, start, end, colors
        self.acc, self.txt = hex2rgb(colors["accent"]), hex2rgb(colors["text"])
        self.prepare()

    def prepare(self):
        pass

    def env(self, t, first=False):
        """Facteurs d'entrée (0→1) et de sortie (1→0) de la scène."""
        local = t - self.start
        enter = 1.0 if first else clamp(local / 0.35)
        leave = clamp((self.end - t) / 0.18)
        return local, enter, leave


class TitleScene(Scene):
    def prepare(self):
        cols = {"accent": self.acc, "text": self.txt}
        self.title = render_rich_block(self.d["titre"], "black", 900, cols)
        k = self.d.get("kicker")
        self.kicker = None
        if k:
            f = font("bold", 30)
            label = f"—  {k.upper()}  —"
            self.kicker = Image.new("RGBA", (int(f.getlength(label)) + 10, 50), (0, 0, 0, 0))
            ImageDraw.Draw(self.kicker).text((5, 5), label, font=f, fill=self.acc)

    def draw(self, frame, d, t, first):
        local, enter, leave = self.env(t, first)
        a = min(enter, leave)
        cy = self.d.get("y", 800)
        if first:
            scale = 1.06 - 0.06 * ease_out(clamp(local / 1.2))   # léger zoom arrière, lisible dès l'image 0
        else:
            scale = 0.82 + 0.18 * ease_out_back(enter)
        if self.kicker:
            paste_center(frame, self.kicker, W / 2, cy - self.title.height / 2 - 50, 1.0, a)
        paste_center(frame, self.title, W / 2, cy, scale, a)
        # trait d'accent qui se dessine sous le titre
        lw = 260 * ease_out(clamp((local - 0.2) / 0.5)) * leave
        if lw > 2:
            y = cy + self.title.height / 2 + 26
            d.rectangle((W / 2 - lw / 2, y, W / 2 + lw / 2, y + 7), fill=self.acc)


class VerseScene(Scene):
    def prepare(self):
        self.f = font("serif", 54)
        words = self.d["texte"].split()
        space = self.f.getlength(" ")
        maxw = 800
        lines, cur, cw = [], [], 0
        for w in words:
            ww = self.f.getlength(w)
            if cur and cw + space + ww > maxw:
                lines.append(cur)
                cur, cw = [], 0
            cw += (space if cur else 0) + ww
            cur.append((w, ww))
        lines.append(cur)
        lh = 78
        self.box_h = 200 + lh * len(lines)
        self.top = 960 - self.box_h / 2
        self.layout = []  # (mot, x, y)
        for i, line in enumerate(lines):
            lw = sum(w[1] for w in line) + space * (len(line) - 1)
            x = W / 2 - lw / 2
            for w, ww in line:
                self.layout.append((w, x, self.top + 150 + i * lh))
                x += ww + space
        card = Image.new("RGBA", (900, int(self.box_h)), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card)
        cd.rounded_rectangle((0, 0, 899, self.box_h - 1), radius=28, fill=(10, 6, 7, 215), outline=self.acc, width=4)
        ref = self.d["ref"].upper()
        fr = font("bebas", 64)
        cd.text((450 - fr.getlength(ref) / 2, 30), ref, font=fr, fill=self.acc)
        fv = font("semibold", 22)
        ver = self.d.get("version", "Louis Segond 1910")
        cd.text((450 - fv.getlength(ver) / 2, 100), ver, font=fv, fill=(160, 160, 160))
        self.card = card

    def draw(self, frame, d, t, first):
        local, enter, leave = self.env(t, first)
        a = min(enter, leave)
        paste_center(frame, self.card, W / 2, self.top + self.box_h / 2, 0.94 + 0.06 * ease_out(enter), a)
        # mots révélés au rythme de la voix (le texte lu commence par le verset, mot pour mot)
        spoken = [w for w in self.d["_words"] if w["s"] <= t]
        n = len(spoken)
        dim = mix((10, 6, 7), self.txt, 0.22)
        for i, (w, x, y) in enumerate(self.layout):
            if a < 0.05:
                break
            col = self.txt if i < n else dim
            if a < 1:
                col = mix((10, 6, 7), col, a)
            d.text((x, y), w, font=self.f, fill=col)


class SeedScene(TitleScene):
    """Titre en haut + graine qui germe : la tige pousse, les racines descendent."""

    def draw(self, frame, d, t, first):
        self.d.setdefault("y", 560)
        super().draw(frame, d, t, first)
        local, enter, leave = self.env(t, first)
        dur = max(0.5, self.end - self.start)
        g = ease_out(clamp(local / (dur * 0.8))) * leave
        gy = 1180
        col_ground = mix((0, 0, 0), self.txt, 0.35 * leave)
        d.line((140, gy, W - 140, gy), fill=col_ground, width=3)
        # racines (sous terre)
        r = random.Random(3)
        for k in range(7):
            ang = -1.2 + k * 0.4 + r.uniform(-0.1, 0.1)
            length = (120 + r.uniform(0, 140)) * g
            pts, x, y = [], W / 2, gy
            for s in range(12):
                x += math.sin(ang + math.sin(s * 0.8 + k) * 0.35) * length / 12
                y += math.cos(ang * 0.3) * length / 12
                pts.append((x, y))
            if len(pts) > 1 and length > 4:
                d.line([(W / 2, gy)] + pts, fill=mix((0, 0, 0), self.acc, 0.85 * leave), width=4)
        # tige
        stem_h = 300 * g
        if stem_h > 4:
            pts = [(W / 2 + 14 * math.sin(i / 10 * 3), gy - stem_h * i / 10) for i in range(11)]
            d.line(pts, fill=mix((0, 0, 0), (120, 200, 120), leave), width=9)
            for frac, side in ((0.55, -1), (0.85, 1)):
                lg = clamp((g - frac) / 0.15)
                if lg > 0:
                    x, y = W / 2 + 14 * math.sin(frac * 3), gy - stem_h * frac
                    lw, lh = 90 * lg, 38 * lg
                    box = (x, y - lh / 2, x + lw * side, y + lh / 2) if side > 0 else (x + lw * side, y - lh / 2, x, y + lh / 2)
                    d.ellipse(box, fill=mix((0, 0, 0), (120, 200, 120), leave))


class CtaScene(Scene):
    def prepare(self):
        self.logo = render_rich_block("Jeune *Chrétien*", "black", 860, {"accent": self.acc, "text": self.txt}, 120, 2)
        self.tag = render_rich_block(self.d.get("tagline", "Un message d'espoir chaque jour"), "semibold", 820,
                                     {"accent": self.acc, "text": (200, 200, 200)}, 40, 2)
        f = font("black", 50)
        label = "ABONNE-TOI"
        pill = Image.new("RGBA", (int(f.getlength(label)) + 140, 120), (0, 0, 0, 0))
        pd = ImageDraw.Draw(pill)
        pd.rounded_rectangle((0, 0, pill.width - 1, 119), radius=60, fill=self.acc)
        pd.text((70, 26), label, font=f, fill=(255, 255, 255))
        self.pill = pill

    def draw(self, frame, d, t, first):
        local, enter, leave = self.env(t, first)
        d.rectangle((0, 0, W, H), fill=mix(hex2rgb(self.colors["bg"]), (0, 0, 0), 0.6 + 0.4 * enter))
        paste_center(frame, self.logo, W / 2, 660, 0.85 + 0.15 * ease_out_back(enter), enter)
        paste_center(frame, self.tag, W / 2, 660 + self.logo.height / 2 + self.tag.height / 2 + 20, 1.0,
                     clamp((local - 0.3) / 0.4))
        pulse = 1 + 0.05 * math.sin(local * 6) if local > 0.8 else ease_out_back(clamp((local - 0.4) / 0.4))
        paste_center(frame, self.pill, W / 2, 1000, max(0.01, pulse), clamp((local - 0.4) / 0.3))
        # cœur et partage
        k = clamp((local - 0.9) / 0.4)
        if k > 0:
            cx, cy, s = W / 2 - 110, 1200, 34 * ease_out_back(k)
            d.ellipse((cx - s, cy - s, cx, cy), fill=self.acc)
            d.ellipse((cx, cy - s, cx + s, cy), fill=self.acc)
            d.polygon([(cx - s, cy - s / 2.2), (cx + s, cy - s / 2.2), (cx, cy + s)], fill=self.acc)
            px, py = W / 2 + 110, 1185
            d.line((px - s * 0.9, py + s * 0.6, px - s * 0.3, py - s * 0.2, px + s * 0.8, py - s * 0.2), fill=self.txt, width=8)
            d.polygon([(px + s * 0.8, py - s * 0.75), (px + s * 1.3, py - s * 0.2), (px + s * 0.8, py + s * 0.35)], fill=self.txt)


SCENES = {"titre": TitleScene, "verset": VerseScene, "graine": SeedScene, "cta": CtaScene}


# ---------- sous-titres mot à mot ----------

def chunk_words(words, max_words=3, max_chars=20):
    chunks, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(x["w"] for x in cur + [w])) > max_chars):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def draw_subtitle(d, chunk, t, acc, y=1450):
    f = font("black", 64)
    words = [w["w"].upper() for w in chunk]
    space = f.getlength(" ")
    total = sum(f.getlength(w) for w in words) + space * (len(words) - 1)
    x = W / 2 - total / 2
    for i, (w, info) in enumerate(zip(words, chunk)):
        # un seul mot actif à la fois : jusqu'au début du mot suivant
        nxt = chunk[i + 1]["s"] if i + 1 < len(chunk) else info["e"] + 0.15
        active = info["s"] <= t < nxt
        lift = -6 if active else 0
        d.text((x, y + lift), w, font=f, fill=acc if active else (255, 255, 255),
               stroke_width=6, stroke_fill=(0, 0, 0))
        x += f.getlength(w) + space


# ---------- rendu ----------

def render(timeline, colors, serie, audio_path, out_path, total, log=print):
    bg_img = make_background(colors)
    brand = make_brand(colors, serie)
    embers = Embers()
    bg_rgb, acc = hex2rgb(colors["bg"]), hex2rgb(colors["accent"])
    scenes = [SCENES[s["type"]](s, s["_start"], s["_end"], colors) for s in timeline]
    subs = []  # (début, fin, mots)
    for s in timeline:
        if s["type"] == "verset":
            continue
        ch = chunk_words(s["_words"])
        for i, c in enumerate(ch):
            end = ch[i + 1][0]["s"] if i + 1 < len(ch) else min(s["_end"], c[-1]["e"] + 0.4)
            subs.append((c[0]["s"], end, c))

    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", str(audio_path), "-map", "0:v", "-map", "1:a",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(total * FPS)
    try:
        for i in range(n):
            t = i / FPS
            frame = bg_img.copy()
            d = ImageDraw.Draw(frame)
            embers.draw(d, t, bg_rgb, acc)
            for k, sc in enumerate(scenes):
                if sc.start <= t < sc.end:
                    sc.draw(frame, d, t, first=(k == 0))
            for a, b, c in subs:
                if a <= t < b:
                    draw_subtitle(d, c, t, acc)
            frame.paste(brand, (0, 20), brand)
            d.rectangle((0, 0, int(W * t / total), 8), fill=acc)
            proc.stdin.write(frame.tobytes())
            if i % (FPS * 5) == 0:
                log(f"  image {i}/{n}")
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg a échoué pendant l'encodage")
