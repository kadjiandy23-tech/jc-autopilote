"""Moteur vidéo « récit-motivation » (29/12/2026), inspiré du rythme des vidéos type MARA :
images texturées plein écran (roman graphique sombre), coupes rapides (une image toutes les 3 à 4 s),
zoom lent, grain de film et vignette, chiffres-clés en jaune qui claquent, sous-titres discrets au centre,
nappe sombre + pulsation, whoosh à chaque coupe, impacts et montées. 30 s à 1 min.

Usage : py -3.14 studio/mara.py contenus/<id>.json
JSON : {"id", "titre", "voix_fichier", "legende", "hashtags", "miniature": {"image", "haut", "bas"},
        "plans": [{"voix": "...", "images": ["a.webp", "b.webp"], "jaune": ["mot"], "chiffre": "13 ANS",
                   "chiffre_mot": "treize", "impact": true, "montee": true, "fin": true}]}
"""
import json
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).parent))
import build  # noqa: E402
import music  # noqa: E402
import tts  # noqa: E402
from kinetic import THEMES, load_logo  # noqa: E402
from plein_ecran import aligner, chunks, cover, end_card, nrm, wrap  # noqa: E402
from render import FPS, H, W, clamp, ease_out, ease_out_back, font  # noqa: E402

JAUNE = (255, 212, 0)
SR = build.SR
SUB_Y = 1330  # bas de l'écran, juste au-dessus de la zone réservée aux boutons Facebook/TikTok
MARGE = 1.16


def logo_transparent(width):
    """Logo sans fond blanc (demande du 29/12) : lettres blanches, rouge éclairci pour ressortir sur les images
    sombres, ombre douce derrière pour rester lisible sur n'importe quel fond."""
    lg = load_logo(THEMES["sombre"], width)
    a = np.asarray(lg).astype(np.float32)
    rouge = (a[..., 0] - a[..., 1]) > 60
    a[..., 0] = np.where(rouge, np.minimum(255, a[..., 0] * 1.15 + 20), a[..., 0])
    a[..., 1] = np.where(rouge, a[..., 1] + 25, a[..., 1])
    a[..., 2] = np.where(rouge, a[..., 2] + 30, a[..., 2])
    lg = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "RGBA")
    m = 24
    out = Image.new("RGBA", (lg.width + 2 * m, lg.height + 2 * m), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    sh.putalpha(Image.new("L", out.size, 0))
    alpha = Image.new("L", out.size, 0)
    alpha.paste(lg.getchannel("A"), (m, m))
    sh.putalpha(alpha.filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * 0.85)))
    out.alpha_composite(sh)
    out.alpha_composite(lg, (m, m))
    return out


def preparer(path):
    """Étalonnage sombre et contrasté, vignette, image un peu plus grande que l'écran pour le mouvement."""
    src = Image.open(path).convert("RGB")
    big = cover(src, int(W * MARGE), int(H * MARGE))
    a = np.asarray(big).astype(np.float32) / 255
    a = np.clip((a - 0.5) * 1.18 + 0.47, 0, 1)                       # contraste, un peu plus sombre
    gris = a.mean(axis=2, keepdims=True)
    a = gris + (a - gris) * 0.85                                       # légère désaturation
    a *= np.array([1.04, 0.99, 0.9])                                   # teinte ambre
    hh, ww = a.shape[:2]
    yy, xx = np.mgrid[0:hh, 0:ww]
    d = np.sqrt(((xx - ww / 2) / (ww / 2)) ** 2 + ((yy - hh / 2) / (hh / 2)) ** 2)
    a *= np.clip(1.15 - 0.55 * d ** 2, 0.25, 1)[..., None]            # vignette
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def mouvement(img, k, p, secousse=0.0):
    """Zoom lent avant/arrière + glissement, différent à chaque image ; secousse brève sur les impacts."""
    z = [1.0 + 0.13 * p, 1.13 - 0.13 * p, 1.05 + 0.05 * p, 1.08][k % 4]
    bw, bh = img.size
    cw, ch = bw / MARGE / z, bh / MARGE / z
    cx, cy = bw / 2, bh / 2
    if k % 4 == 3:
        cx += (p - 0.5) * (bw - cw) * 0.85
    if k % 4 == 2:
        cy += (0.5 - p) * (bh - ch) * 0.6
    if secousse > 0:
        cx += np.sin(p * 900) * 14 * secousse
        cy += np.cos(p * 700) * 10 * secousse
    box = (int(cx - cw / 2), int(cy - ch / 2), int(cx + cw / 2), int(cy + ch / 2))
    return img.crop(box).resize((W, H), Image.BILINEAR)


def grains(n=6, seed=7):
    rng = np.random.default_rng(seed)
    return [rng.normal(0, 9, (H // 2, W // 2, 1)).astype(np.float32).repeat(2, 0).repeat(2, 1) for _ in range(n)]


def ombre(d, xy, txt, f, fill, r=4):
    x, y = xy
    d.text((x + r, y + r), txt, font=f, fill=(0, 0, 0))
    d.text((x, y), txt, font=f, fill=fill, stroke_width=3, stroke_fill=(0, 0, 0))


def sous_titre(frame, chunk, t, jaunes):
    d = ImageDraw.Draw(frame)
    toks = [w["w"].strip().upper() for w in chunk]
    size = 78
    while True:
        f = font("black", size)
        sp = f.getlength(" ")
        larg = [f.getlength(x) for x in toks]
        if sum(larg) + sp * (len(toks) - 1) <= W - 160 or size <= 48:
            break
        size -= 4
    x = W / 2 - (sum(larg) + sp * (len(toks) - 1)) / 2
    actif = max((i for i, w in enumerate(chunk) if w["s"] - 0.05 <= t), default=0)
    pop = ease_out_back(clamp((t - chunk[0]["s"] + 0.05) / 0.18))
    y = SUB_Y + (1 - pop) * 30
    for i, (w, tok, lw) in enumerate(zip(chunk, toks, larg)):
        if i == actif:  # le mot prononcé est surligné en rouge Jeune Chrétien (sous-titres dynamiques)
            d.rounded_rectangle((x - 12, y - 6, x + lw + 12, y + size * 1.12), radius=14, fill=(200, 16, 30))
            ombre(d, (x, y), tok, f, (255, 255, 255))
        else:
            col = JAUNE if nrm(w["w"]) in jaunes else (255, 255, 255)
            ombre(d, (x, y), tok, f, col)
        x += lw + sp


def bandeau(frame, txt):
    d = ImageDraw.Draw(frame)
    f = font("black", 46)
    tw = f.getlength(txt.upper())
    x, y = W / 2 - tw / 2, 300
    d.rounded_rectangle((x - 26, y - 14, x + tw + 26, y + 62), radius=16, fill=(0, 0, 0))
    d.text((x, y), txt.upper(), font=f, fill=JAUNE)


def accroche(frame, txt, jaunes):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    size = 96
    while size > 56:
        f = font("black", size)
        lines = wrap(txt.upper(), f, W - 150)
        if len(lines) <= 4:
            break
        size -= 6
    y = 640 - len(lines) * size * 0.55
    for line in lines:
        x = W / 2 - f.getlength(line) / 2
        for tok in line.split():
            col = JAUNE if nrm(tok) in jaunes else (255, 255, 255)
            d.text((x + 5, y + 5), tok, font=f, fill=(0, 0, 0, 200))
            d.text((x, y), tok, font=f, fill=col, stroke_width=4, stroke_fill=(0, 0, 0))
            x += f.getlength(tok + " ")
        y += size * 1.12
    frame.paste(layer, (0, 0), layer)


def titre(frame, txt, age):
    """Carte-titre MARA : gros titre en capitales, jaune bordé de noir, dans le tiers inférieur (hors zone UI)."""
    if not txt:
        return
    pop = ease_out_back(clamp(age / 0.25))
    size = 150
    while size > 80:
        f = font("black", size)
        lines = wrap(txt.upper(), f, W - 140)
        if len(lines) <= 2 and max(f.getlength(x) for x in lines) <= W - 100:
            break
        size -= 10
    f = font("black", int(size * (0.75 + 0.25 * pop)))
    lines = wrap(txt.upper(), f, W - 140)
    d = ImageDraw.Draw(frame)
    y = 1240 - len(lines) * size * 0.98
    for line in lines:
        x = W / 2 - f.getlength(line) / 2
        d.text((x + 7, y + 7), line, font=f, fill=(0, 0, 0))
        d.text((x, y), line, font=f, fill=JAUNE, stroke_width=6, stroke_fill=(0, 0, 0))
        y += size * 0.98


def chiffre(frame, txt, age):
    """Chiffre-clé jaune qui claque au centre (1,6 s)."""
    if age < 0 or age > 1.6:
        return
    pop = ease_out_back(clamp(age / 0.22))
    a = clamp((1.6 - age) / 0.25)
    f = font("black", int(190 * (0.6 + 0.4 * pop)))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    lw = f.getlength(txt)
    d.text((W / 2 - lw / 2 + 8, 760 + 8), txt, font=f, fill=(0, 0, 0, 220))
    d.text((W / 2 - lw / 2, 760), txt, font=f, fill=JAUNE, stroke_width=6, stroke_fill=(0, 0, 0))
    if a < 1:
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * a)))
    frame.paste(layer, (0, 0), layer)


def coupes(plan, ws, debut, fin):
    """Instants où l'on passe d'une image à la suivante dans un plan (de préférence en fin de phrase)."""
    n = len(plan.get("images", []))
    if n <= 1:
        return [debut]
    fins_phrase = [ws[i + 1]["s"] - 0.05 for i in range(len(ws) - 1) if re.search(r"[.?!…]$", ws[i]["w"])]
    res = [debut]
    for j in range(1, n):
        cible = debut + (fin - debut) * j / n
        cands = [c for c in fins_phrase if c > res[-1] + 1.2] or [cible]
        res.append(min(cands, key=lambda c: abs(c - cible)) if abs(min(cands, key=lambda c: abs(c - cible)) - cible) < 2.5 else cible)
    return res


def main(path):
    t0 = time.time()
    script = json.loads(Path(path).read_text(encoding="utf-8"))
    vid, plans = script["id"], script["plans"]
    out = build.ROOT / "sorties" / vid
    work = out / "_travail"
    work.mkdir(parents=True, exist_ok=True)

    print("1/4 synchronisation de la voix (Whisper)…", flush=True)
    voix = tts.from_file([p["voix"] for p in plans], script["voix_fichier"], work)
    total = voix["dur"] + 0.4
    lignes = aligner(plans, [w for ws in voix["lines"] for w in ws])
    starts = [0.0] + [(ws[0]["s"] - 0.06 if ws else 0) for ws in lignes[1:]]
    for i in range(1, len(starts)):
        starts[i] = max(starts[i], starts[i - 1] + 0.5)
    ends = starts[1:] + [total]
    # Ouverture MARA (analyse du 29/12) : rafale d'images (0,25 s chacune) pendant la phrase d'accroche,
    # carte-titre, puis 1,2 s d'écran noir avec le logo (respiration), puis le récit.
    intro = script.get("intro", True) and len(plans) > 1
    gap = float(script.get("noir_s", 1.2)) if intro else 0.0
    t_noir = starts[1] if intro else 0.0
    if intro:
        for k in range(1, len(plans)):
            starts[k] += gap
            for w in lignes[k]:
                w["s"] += gap
                w["e"] += gap
        total += gap
        ends = starts[1:] + [total]
    # toutes les coupes (plan, image) avec leur instant
    cuts = []
    for k, p in enumerate(plans):
        if p.get("fin"):
            cuts.append((starts[k], k, -1))
            continue
        for j, c in enumerate(coupes(p, lignes[k], starts[k], ends[k])):
            cuts.append((c, k, j))
    if script.get("carte_fin") and not any(p.get("fin") for p in plans):  # MARA finit sur l'image : carte optionnelle
        cuts.append((total, len(plans) - 1, -1))
        total += float(script.get("fin_s", 1.6))
        ends[-1] = total
    elif not any(p.get("fin") for p in plans):  # fin moins brusque : la musique continue ~2,5 s sur la dernière image
        total += float(script.get("outro_s", 2.5))
        ends[-1] = total
    cuts.sort()

    print("2/4 audio (voix + nappe sombre + effets)…", flush=True)
    vtmp = work / "voix_eq.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", voix["mp3"], "-af",
                    "afftdn=nf=-35,highpass=f=70,lowpass=f=11000,equalizer=f=120:t=q:w=1:g=1.5,equalizer=f=3000:t=q:w=1.2:g=2,"
                    "deesser=i=0.4,acompressor=threshold=-22dB:ratio=2.5:attack=5:release=120:makeup=2",
                    "-ac", "1", "-ar", str(SR), str(vtmp)], check=True)
    voice = build.load_mono(str(vtmp))
    n = int(total * SR)
    if gap:  # silence de l'écran noir inséré après l'accroche
        i = int(t_noir * SR)
        voice = np.concatenate([voice[:i], np.zeros(int(gap * SR), dtype=voice.dtype), voice[i:]])
    voice = np.pad(voice, (0, max(0, n - len(voice))))[:n]

    def ajuste(x):
        return np.pad(x, (0, max(0, n - len(x))))[:n]
    nappe = ajuste(music.pad_array(total + 1, "sombre"))
    grave = ajuste(music.drone(total + 1))
    pouls = ajuste(music.battement(total + 1, bpm=script.get("bpm", 70)))
    pouls[: int(starts[1] * SR)] = 0
    env = np.clip(np.convolve(np.abs(voice), np.ones(int(0.12 * SR)) / int(0.12 * SR), mode="same") / 0.05, 0, 1)
    sfx = np.zeros(n, dtype=np.float32)

    def poser(son, t, g):
        i = int(max(0, t) * SR)
        sfx[i:i + len(son)] += son[: max(0, n - i)] * g
    wh, hk, rs = music.whoosh(0.45), music.impact(), music.riser()
    for c, k, j in cuts[1:]:
        if j == 0:  # whoosh seulement au changement de phrase, pas à chaque image
            poser(wh, c - 0.18, 0.22)
    poser(hk, 0.0, 1.0)
    RAF = 0.25
    seq = []
    for k, p in enumerate(plans):
        for j in range(len(p.get("images", []))):
            seq.append((k, j))
    raf_end = min(len(seq) * RAF, t_noir * 0.65) if intro else 0.0
    if intro:
        tic = music.whoosh(0.18)
        for i in range(1, int(raf_end / RAF)):
            poser(tic, i * RAF - 0.05, 0.10)
        poser(hk, raf_end - 0.03, 0.7)      # la carte-titre claque
        poser(hk, t_noir, 0.9)              # signature sur l'écran noir
        poser(wh, t_noir + gap - 0.2, 0.25)
    chiffres_t = {}
    for k, p in enumerate(plans):
        if p.get("impact") and k > 0:
            poser(hk, starts[k] - 0.04, 0.8)
        if p.get("montee") and k > 0:
            poser(rs, starts[k] - len(rs) / SR, 0.6)
        if p.get("chiffre"):
            tc = starts[k] + 0.15
            if p.get("chiffre_mot"):
                m = [w for w in lignes[k] if nrm(w["w"]).startswith(nrm(p["chiffre_mot"]))]
                if m:
                    tc = m[0]["s"]
            chiffres_t[k] = tc
            poser(hk, tc - 0.03, 0.75)
    duck = 1 - 0.75 * env
    fondu = np.ones(n, dtype=np.float32)
    k2 = int(2.0 * SR)
    fondu[-k2:] = np.linspace(1, 0, k2)
    duck = duck * fondu  # la musique s'éteint doucement à la fin
    mixed = voice * 2.2 + (nappe * 0.09 + grave * 0.07 + pouls * 0.05) * duck + sfx * 0.38
    mu = script.get("musique")
    if mu:  # chanson de fond libre de droits, téléchargée à la volée (jamais stockée dans le dépôt public)
        raw_mu = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(mu.get("debut", 0)), "-i", mu["url"], "-f", "s16le",
                                 "-ac", "1", "-ar", str(SR), "-"], capture_output=True, check=True).stdout
        ch = np.frombuffer(raw_mu, dtype=np.int16).astype(np.float32) / 32768
        if len(ch) < n:
            ch = np.tile(ch, n // max(1, len(ch)) + 1)
        ch = ch[:n]
        ch = ch / (np.sqrt(np.mean(ch ** 2)) + 1e-6) * float(mu.get("niveau", 0.08))
        sous_voix = 1 - float(mu.get("baisse", 0.7)) * env  # la musique s'efface sous la voix
        mixed = voice * 2.2 + ch * sous_voix * fondu + grave * 0.04 * duck + sfx * 0.38
    raw = work / "mix.wav"
    with wave.open(str(raw), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(mixed, -1, 1) * 32767).astype(np.int16).tobytes())
    audio = work / "audio.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-af",
                    "loudnorm=I=-10:TP=-1.0:LRA=8,"
                    "alimiter=limit=0.95", "-ar", str(SR), "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(audio)],
                   check=True)

    print("3/4 images…", flush=True)
    imgs = {}
    for k, p in enumerate(plans):
        for j, im in enumerate(p.get("images", [])):
            imgs[(k, j)] = preparer(im)
    logo = logo_transparent(190)
    logo_grand = logo_transparent(520)
    fin_img = end_card(load_logo(THEMES["clair"], 640))
    jaunes = [{nrm(x) for x in p.get("jaune", [])} for p in plans]
    subs = [chunks(ws, max_words=4, max_chars=24) for ws in lignes]
    gr = grains()

    print(f"4/4 montage ({total:.1f} s)…", flush=True)
    mp4 = out / f"{vid}.mp4"
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-i", str(audio), "-c:v", "libx264", "-preset", "medium",
                           "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", "-movflags", "+faststart",
                           str(mp4)], stdin=subprocess.PIPE)
    impacts = [starts[k] for k, p in enumerate(plans) if p.get("impact")] + list(chiffres_t.values())

    def vue(ci, t):
        c, k, j = cuts[ci]
        if j < 0:
            return fin_img.copy()
        fin_c = cuts[ci + 1][0] if ci + 1 < len(cuts) else total
        p = clamp((t - c) / max(0.5, fin_c - c + 0.3))
        sec = max((clamp(1 - (t - ti) / 0.35) for ti in impacts if 0 <= t - ti < 0.35), default=0)
        return mouvement(imgs[(k, j)], ci, p, sec)

    cadre = script.get("cadre", "dore")
    if cadre:  # liseré doré fin (choix du 29/12) : image réduite, coins arrondis, fond noir autour
        ech = 0.9
        cw, chh = int(W * ech), int(H * ech)
        ox, oy = (W - cw) // 2, (H - chh) // 2
        masque = Image.new("L", (cw, chh), 0)
        ImageDraw.Draw(masque).rounded_rectangle((0, 0, cw - 1, chh - 1), radius=38, fill=255)
        fond_cadre = Image.new("RGB", (W, H), (6, 4, 3))
        bord = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        db = ImageDraw.Draw(bord)
        db.rounded_rectangle((ox - 9, oy - 9, ox + cw + 8, oy + chh + 8), radius=46, outline=(120, 90, 30, 255), width=3)
        db.rounded_rectangle((ox - 5, oy - 5, ox + cw + 4, oy + chh + 4), radius=42, outline=(226, 186, 92, 255), width=4)

    def encadrer(fr):
        if not cadre:
            return fr
        out = fond_cadre.copy()
        out.paste(fr.resize((cw, chh), Image.BILINEAR), (ox, oy), masque)
        out.paste(bord, (0, 0), bord)
        return out

    if intro:
        titre_src = preparer(script["miniature"]["image"]) if script.get("miniature") else imgs[seq[0]]
        noir = Image.new("RGB", (W, H), (0, 0, 0))
        noir.paste(logo_grand, (W // 2 - logo_grand.width // 2, H // 2 - logo_grand.height // 2), logo_grand)
    for fi in range(int(total * FPS)):
        t = fi / FPS
        if intro and t < t_noir + gap:
            if t >= t_noir:
                frame = noir
            else:
                if t < raf_end:
                    i = min(int(t / RAF), len(seq) - 1)
                    frame = mouvement(imgs[seq[i]], i, clamp((t - i * RAF) / RAF) * 0.4)
                else:
                    frame = mouvement(titre_src, 0, clamp((t - raf_end) / max(0.5, t_noir - raf_end)))
                a = np.asarray(frame).astype(np.float32) + gr[fi % len(gr)]
                frame = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
                if t >= raf_end:
                    titre(frame, script.get("titre_ecran") or script.get("theme") or script.get("titre", ""),
                          t - raf_end)
            ff.stdin.write(encadrer(frame).tobytes())
            continue
        ci =max(i for i, (c, _, _) in enumerate(cuts) if c <= t or i == 0)
        c, k, j = cuts[ci]
        frame = vue(ci, t)
        if ci > 0 and t - c < 0.12 and j >= 0:  # coupe sèche avec mini fondu
            frame = Image.blend(vue(ci - 1, t), frame, clamp((t - c) / 0.12))
        if j >= 0:
            a = np.asarray(frame).astype(np.float32) + gr[fi % len(gr)]
            if any(0 <= t - ti < 0.08 for ti in impacts):  # flash blanc bref sur les impacts
                a = a * 0.6 + 255 * 0.4
            frame = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
            if k == 0:
                accroche(frame, plans[0]["voix"], jaunes[0])
            else:
                cur = [s for s in subs[k] if s and s[0]["s"] - 0.05 <= t]
                if script.get("sous_titres", True) and cur and not (k in chiffres_t and 0 <= t - chiffres_t[k] <= 1.6):
                    sous_titre(frame, cur[-1], t, jaunes[k])  # MARA n'en met pas : optionnel
                if k in chiffres_t:
                    chiffre(frame, plans[k]["chiffre"], t - chiffres_t[k])
            if k > 0 and script.get("bandeau") and script.get("theme"):
                bandeau(frame, script["theme"])
            if script.get("logo_coin", True):
                frame.paste(logo, (40, 50), logo)
        ff.stdin.write(encadrer(frame).tobytes())
        if fi % (FPS * 10) == 0:
            print(f"   {t:.0f} s", flush=True)
    ff.stdin.close()
    ff.wait()

    print("miniature…", flush=True)
    mini = script.get("miniature")
    if mini:
        miniature(mini, out / "miniature.jpg", logo)

    print("contrôle qualité…", flush=True)
    rapport = build.qc(mp4, total, out)
    rapport.update({"id": vid, "titre": script.get("titre"), "moteur": "mara",
                    "temps_de_rendu_s": round(time.time() - t0)})
    (out / "rapport.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "legende.txt").write_text(script.get("legende", "") + "\n\n" + " ".join(script.get("hashtags", [])),
                                     encoding="utf-8")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-vf",
                    "select='not(mod(n\\,90))',scale=270:480,tile=8x3", "-frames:v", "1", str(out / "planche.jpg")])
    print(json.dumps(rapport, ensure_ascii=False))


def miniature(cfg, dest, logo):
    """Miniature accrocheuse 1080x1920 : image dramatique, gros texte jaune + blanc dans la zone centrale."""
    img = preparer(cfg["image"]).resize((int(W * MARGE), int(H * MARGE)))
    img = cover(img, W, H)
    a = np.asarray(img).astype(np.float32)
    yy = np.linspace(0, 1, H)[:, None, None]
    a *= 1 - 0.55 * np.clip((yy - 0.45) / 0.4, 0, 1) * np.clip((0.95 - yy) / 0.1, 0, 1) ** 0
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    y = 980
    for txt, col, size in ((cfg["haut"], JAUNE, 190), (cfg["bas"], (255, 255, 255), 96)):
        while True:
            f = font("black", size)
            lines = wrap(txt.upper(), f, W - 120)
            if (len(lines) <= 2 and max(f.getlength(x) for x in lines) <= W - 100) or size < 60:
                break
            size -= 8
        for line in lines:
            lw = f.getlength(line)
            d.text((W / 2 - lw / 2 + 8, y + 8), line, font=f, fill=(0, 0, 0))
            d.text((W / 2 - lw / 2, y), line, font=f, fill=col, stroke_width=7, stroke_fill=(0, 0, 0))
            y += size * 1.08
        y += 20
    img.paste(logo, (56, 66), logo)
    img.save(dest, quality=92)


if __name__ == "__main__":
    main(sys.argv[1])
