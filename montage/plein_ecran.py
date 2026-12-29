"""Moteur vidéo « images plein écran » (28/12/2026), nouveau style Jeune Chrétien.

Pour chaque phrase dite, une image choisie selon le texte remplit tout l'écran (zoom et glissement doux, fondu court).
Les sous-titres apparaissent mot à mot, synchronisés sur la voix, avec les mots-clés en rouge #c8101e.
Le petit logo reste en haut, et une carte de fin (logo + « Abonne-toi ») termine la vidéo.
L'accroche est écrite en grand dès l'image 0. Le texte reste hors du bas de l'écran (20 à 25 % réservés à l'interface).

Usage : py -3.14 studio/plein_ecran.py contenus/<id>.json
JSON : {"id", "titre", "voix_fichier", "legende", "hashtags",
        "plans": [{"voix": "...", "image": "chemin.jpg", "rouge": ["mot", ...], "verset": "Galates 6:9" (option),
                   "fin": true (option, carte logo)}]}
"""
import json
import re
import subprocess
import sys
import time
import unicodedata
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).parent))
import build  # noqa: E402
import music  # noqa: E402
import tts  # noqa: E402
from kinetic import THEMES, load_logo  # noqa: E402
from render import FPS, H, W, clamp, ease_out, ease_out_back, font  # noqa: E402

ROUGE = (200, 16, 30)
SR = build.SR
SUB_Y = 1250        # centre des sous-titres (au-dessus de la zone réservée de Facebook)
FONDU = 0.28


def nrm(w):
    w = unicodedata.normalize("NFD", w.lower())
    return "".join(c for c in w if c.isalnum() and unicodedata.category(c) != "Mn")


def cover(img, w, h):
    r = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * r + 1), int(img.height * r + 1)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def prepare_image(path, k):
    """Image recadrée en 9:16, un peu plus grande que l'écran pour le mouvement, dégradés de lisibilité."""
    src = Image.open(path).convert("RGB")
    big = cover(src, int(W * 1.18), int(H * 1.18))
    if src.width > src.height * 0.75:  # image horizontale : fond flou + image entière au centre, plus lisible
        bg = cover(src, int(W * 1.18), int(H * 1.18)).filter(ImageFilter.GaussianBlur(40))
        bg = Image.blend(bg, Image.new("RGB", bg.size, (0, 0, 0)), 0.35)
        fg = cover(src, int(W * 1.18), int(H * 1.18 * 0.74))
        bg.paste(fg, (0, (bg.height - fg.height) // 2 - 60))
        big = bg
    arr = np.asarray(big).astype(np.float32)
    hh = arr.shape[0]
    y = np.linspace(0, 1, hh)[:, None, None]
    shade = 1 - 0.55 * np.clip((y - 0.52) / 0.48, 0, 1) - 0.35 * np.clip((0.16 - y) / 0.16, 0, 1)
    return Image.fromarray(np.clip(arr * shade, 0, 255).astype(np.uint8)), k % 4


def frame_from(img, mode, p):
    """Mouvement doux : zoom avant/arrière et glissement, différent d'un plan à l'autre."""
    p = ease_out(p) * 0.6 + p * 0.4
    z = [1.0 + 0.12 * p, 1.12 - 0.12 * p, 1.06, 1.06][mode]
    bw, bh = img.size
    cw, ch = bw / (1.18 / 1.0) / z * 1.0, bh / 1.18 / z
    cx, cy = bw / 2, bh / 2
    if mode == 2:
        cx += (p - 0.5) * (bw - cw) * 0.9
    if mode == 3:
        cy += (0.5 - p) * (bh - ch) * 0.9
    box = (int(cx - cw / 2), int(cy - ch / 2), int(cx + cw / 2), int(cy + ch / 2))
    return img.crop(box).resize((W, H), Image.BILINEAR)


def lire_clip(path):
    """Décode un clip animé (3D IA) en images PIL à sa taille d'origine."""
    pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                         "stream=width,height,r_frame_rate", "-of", "csv=p=0", str(path)],
                        capture_output=True, text=True, check=True).stdout.strip().split(",")
    w, h = int(pr[0]), int(pr[1])
    a, b = pr[2].split("/")
    fps = float(a) / float(b)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    n = len(raw) // (w * h * 3)
    return [Image.frombuffer("RGB", (w, h), raw[i * w * h * 3:(i + 1) * w * h * 3]) for i in range(n)], fps


def frame_clip(clip, t_local, k):
    """Lecture ralentie (x0,8) en aller-retour pour couvrir tout le plan, + léger zoom vivant."""
    frames, fps = clip
    n = len(frames)
    pos = t_local * 0.8 * fps
    per = max(1, 2 * (n - 1))
    pos = pos % per
    i = int(pos if pos <= n - 1 else per - pos)
    img = frames[max(0, min(n - 1, i))]
    z = 1.0 + 0.05 * min(1.0, t_local / 6)
    w, h = img.size
    cw, ch = w / z, h / z
    if cw / ch > W / H:
        cw = ch * W / H
    else:
        ch = cw * H / W
    cx, cy = w / 2 + (k % 2 - 0.5) * (w - cw) * 0.3 * min(1.0, t_local / 6), h / 2
    box = (int(cx - cw / 2), int(cy - ch / 2), int(cx + cw / 2), int(cy + ch / 2))
    return img.crop(box).resize((W, H), Image.BICUBIC)


def stroke_text(d, xy, txt, f, fill, sw=7):
    d.text(xy, txt, font=f, fill=fill, stroke_width=sw, stroke_fill=(0, 0, 0))


def chunks(words, max_words=4, max_chars=24):
    out, cur = [], []
    for w in words:
        test = " ".join(x["w"] for x in cur + [w])
        if cur and (len(cur) >= max_words or len(test) > max_chars or cur[-1]["w"][-1:] in ".?!,:;"):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def draw_sub(frame, chunk, t, rouges):
    d = ImageDraw.Draw(frame)
    toks = [w["w"].strip().upper() for w in chunk]
    size = 86
    while True:
        f = font("black", size)
        sp = f.getlength(" ")
        widths = [f.getlength(x) for x in toks]
        if sum(widths) + sp * (len(toks) - 1) <= W - 120 or size <= 50:
            break
        size -= 4
    gaps = [0 if (i + 1 < len(toks) and toks[i + 1][:1] in "'’") or toks[i].endswith(("'", "’")) else sp
            for i in range(len(toks))]
    x = W / 2 - (sum(widths) + sp * (len(toks) - 1)) / 2
    x = W / 2 - (sum(widths) + sum(gaps[:-1])) / 2
    for w, tok, ww, gap in zip(chunk, toks, widths, gaps):
        if t >= w["s"] - 0.05:
            pop = clamp((t - w["s"] + 0.05) / 0.12)
            col = ROUGE if nrm(w["w"]) in rouges else (255, 255, 255)
            dy = int(18 * (1 - ease_out_back(pop)))
            stroke_text(d, (x, SUB_Y - 50 + dy), tok, f, col)
        x += ww + gap


def wrap(txt, f, maxw):
    lines, cur = [], ""
    for w in txt.split():
        t = (cur + " " + w).strip()
        if f.getlength(t) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def draw_hook(frame, txt, rouges, a):
    """Accroche en grand, visible dès l'image 0."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    size = 104
    while size > 60:
        f = font("black", size)
        lines = wrap(txt.upper(), f, W - 140)
        if len(lines) <= 4:
            break
        size -= 6
    y = 560 - len(lines) * size * 0.55
    for line in lines:
        x = W / 2 - f.getlength(line) / 2
        for tok in line.split():
            col = ROUGE if nrm(tok) in rouges else (255, 255, 255)
            stroke_text(d, (x, y), tok, f, col, 8)
            x += f.getlength(tok + " ")
        y += size * 1.1
    if a < 1:
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * a)))
    frame.paste(layer, (0, 0), layer)


def verse_card(ref, texte):
    f = font("serif", 50)
    lines = wrap(texte, f, 780)
    hgt = 190 + 72 * len(lines)
    card = Image.new("RGBA", (900, hgt), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, 899, hgt - 1), radius=30, fill=(255, 255, 255, 238))
    fr = font("bebas", 66)
    d.text((450 - fr.getlength(ref.upper()) / 2, 34), ref.upper(), font=fr, fill=ROUGE)
    fv = font("semibold", 22)
    d.text((450 - fv.getlength("Louis Segond 1910") / 2, 104), "Louis Segond 1910", font=fv, fill=(120, 120, 120))
    for i, line in enumerate(lines):
        d.text((450 - f.getlength(line) / 2, 150 + i * 72), line, font=f, fill=(20, 15, 15))
    return card


def end_card(logo):
    img = Image.new("RGB", (W, H), (255, 255, 255))
    img.paste(logo, ((W - logo.width) // 2, 860 - logo.height), logo)
    d = ImageDraw.Draw(img)
    f = font("black", 56)
    lab = "ABONNE-TOI"
    pw = int(f.getlength(lab)) + 160
    d.rounded_rectangle(((W - pw) / 2, 1120, (W + pw) / 2, 1250), radius=65, fill=ROUGE)
    d.text((W / 2 - f.getlength(lab) / 2, 1150), lab, font=f, fill=(255, 255, 255))
    fs = font("serif_bi", 50)
    s = "Des paroles qui relèvent, chaque jour"
    d.text((W / 2 - fs.getlength(s) / 2, 1010), s, font=fs, fill=(30, 25, 25))
    return img


def aligner(plans, mots):
    """Répartit les mots entendus (Whisper) entre les plans en alignant le texte attendu sur le texte entendu
    (et pas seulement au nombre de lettres) : un mot mal prononcé ou ajouté ne décale plus toute la suite."""
    import difflib
    att, plan_de = [], []
    for k, p in enumerate(plans):
        if p.get("silence"):
            continue
        for t in p["voix"].split():
            if nrm(t):
                att.append(nrm(t))
                plan_de.append(k)
    ent = [nrm(w["w"]) for w in mots]
    vers = {}
    for a, b, n in difflib.SequenceMatcher(None, att, ent, autojunk=False).get_matching_blocks():
        for i in range(n):
            vers[a + i] = b + i
    debut = [None] * len(plans)
    for i, k in enumerate(plan_de):
        if debut[k] is None and i in vers:
            # premier mot reconnu du plan, corrigé du nombre de mots attendus avant lui dans le plan
            avant = i - plan_de.index(k)
            debut[k] = max(0, vers[i] - avant)
    debut[0] = 0
    parlants = [k for k in range(len(plans)) if not plans[k].get("silence")]
    for a, k in enumerate(parlants[1:], 1):
        if debut[k] is None or debut[k] < debut[parlants[a - 1]]:
            debut[k] = debut[parlants[a - 1]]
    fins = {}
    for a, k in enumerate(parlants):
        fins[k] = debut[parlants[a + 1]] if a + 1 < len(parlants) else len(mots)
    lignes = []
    for k, p in enumerate(plans):
        if p.get("silence"):
            lignes.append([])
            continue
        ws = mots[debut[k]:fins[k]]
        # sous-titres = le TEXTE ÉCRIT (pas ce que Whisper a cru entendre), calé sur les temps des mots entendus
        toks = [t for t in re.findall(r"[\w’'-]+[.,!?:;]?", p["voix"]) if nrm(t)]
        if ws and toks:
            ws = [{"w": t, "s": ws[min(len(ws) - 1, j * len(ws) // len(toks))]["s"],
                   "e": ws[min(len(ws) - 1, (j + 1) * len(ws) // len(toks) - 1)]["e"]} for j, t in enumerate(toks)]
        lignes.append(ws)
    return lignes


def main(path):
    t0 = time.time()
    script = json.loads(Path(path).read_text(encoding="utf-8"))
    vid, plans = script["id"], script["plans"]
    out = build.ROOT / "sorties" / vid
    work = out / "_travail"
    work.mkdir(parents=True, exist_ok=True)
    versets = json.loads((build.ROOT / "studio" / "versets_verifies.json").read_text(encoding="utf-8"))

    print("1/4 synchronisation de la voix (Whisper)…", flush=True)
    voix = tts.from_file([p["voix"] for p in plans], script["voix_fichier"], work)
    total = voix["dur"] + 0.6
    voix["lines"] = aligner(plans, [w for ws in voix["lines"] for w in ws])
    starts = []
    for i, ws in enumerate(voix["lines"]):
        if i == 0:
            starts.append(0.0)
        elif plans[i].get("silence"):
            prec = next((voix["lines"][j][-1]["e"] for j in range(i - 1, -1, -1) if voix["lines"][j]), 0)
            starts.append(prec + 0.15)
        else:
            starts.append(ws[0]["s"] - 0.08 if ws else starts[-1] + 0.8)
    ends = starts[1:] + [total]

    print("2/4 audio (voix + musique douce, -14 LUFS)…", flush=True)
    # voix qui « porte » : grave chaud, présence 3 kHz, brillance, compression
    vtmp = work / "voix_eq.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", voix["mp3"], "-af",
                    "highpass=f=75,equalizer=f=170:t=q:w=1:g=2.5,equalizer=f=350:t=q:w=1.2:g=-2,"
                    "equalizer=f=3200:t=q:w=1.2:g=4.5,equalizer=f=9500:t=q:w=1:g=2,"
                    "acompressor=threshold=-26dB:ratio=5:attack=3:release=80:makeup=5",
                    "-ac", "1", "-ar", str(SR), str(vtmp)], check=True)
    voice = build.load_mono(str(vtmp))
    n = int(total * SR)
    voice = np.pad(voice, (0, max(0, n - len(voice))))[:n]
    pad = music.pad_array(total + 1, script.get("ambiance", "espoir"))
    pad = np.pad(pad, (0, max(0, n - len(pad))))[:n]
    env = np.clip(np.convolve(np.abs(voice), np.ones(int(0.12 * SR)) / int(0.12 * SR), mode="same") / 0.05, 0, 1)
    wh = music.whoosh()
    sfx = np.zeros(n, dtype=np.float32)
    for s in starts[1:]:
        i = int(max(0, s - 0.1) * SR)
        sfx[i:i + len(wh)] += wh[: n - i] * 0.22
    # musique présente : nappe + rythme qui entre après l'accroche ; baisse auto sous la voix
    rythme = music.beat(total + 1, bpm=script.get("bpm", 92))
    rythme = np.pad(rythme, (0, max(0, n - len(rythme))))[:n]
    entree = int(starts[min(2, len(starts) - 1)] * SR)
    rythme[:entree] = 0
    # hooks sonores : impact au tout début + sur les plans « impact », montée avant les plans « montee »
    hk = music.impact()
    def poser(son, t, g):
        i = int(max(0, t) * SR)
        sfx[i:i + len(son)] += son[: max(0, n - i)] * g
    poser(hk, 0.0, 0.9)
    poser(hk, starts[min(2, len(starts) - 1)] - 0.05, 0.7)
    rs = music.riser()
    for k, p in enumerate(plans):
        if p.get("impact") and k > 0:
            poser(hk, starts[k] - 0.05, 0.7)
        if p.get("montee") and k > 0:
            poser(rs, starts[k] - len(rs) / SR, 0.5)
    duck = 1 - 0.8 * env  # la musique s'efface nettement sous la voix
    mixed = voice * 1.7 + pad * 0.16 * duck + rythme * 0.12 * duck + sfx * 0.6
    raw = work / "mix.wav"
    with wave.open(str(raw), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(mixed, -1, 1) * 32767).astype(np.int16).tobytes())
    audio = work / "audio.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-af",
                    "acompressor=threshold=-24dB:ratio=4:attack=4:release=100:makeup=3,loudnorm=I=-10:TP=-1:LRA=6,alimiter=limit=0.95",
                    "-ar", str(SR), "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(audio)], check=True)

    print("3/4 images…", flush=True)
    lg = load_logo(THEMES["clair"], 200)
    logo_small = Image.new("RGBA", (lg.width + 44, lg.height + 28), (0, 0, 0, 0))
    ImageDraw.Draw(logo_small).rounded_rectangle((0, 0, logo_small.width - 1, logo_small.height - 1), radius=24,
                                                 fill=(255, 255, 255, 225))
    logo_small.paste(lg, (22, 14), lg)
    logo_big = load_logo(THEMES["clair"], 640)
    fin_img = end_card(logo_big)
    imgs, cards = [], []
    for k, p in enumerate(plans):
        imgs.append(prepare_image(p["image"], k) if p.get("image") and not p.get("video") else None)
        cards.append(verse_card(p["verset"], versets[p["verset"]]["texte"]) if p.get("verset") else None)
    rouges = [{nrm(x) for x in p.get("rouge", [])} for p in plans]
    subs = [chunks(ws) for ws in voix["lines"]]

    print(f"4/4 animation ({total:.1f} s)…", flush=True)
    mp4 = out / f"{vid}.mp4"
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-i", str(audio), "-c:v", "libx264", "-preset", "medium",
                           "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", "-movflags", "+faststart",
                           str(mp4)], stdin=subprocess.PIPE)

    clips = {}

    def plan_frame(k, t):
        p = plans[k]
        if p.get("fin"):
            return fin_img.copy()
        if p.get("video"):
            if k not in clips:
                for vieux in [c for c in clips if c < k - 1]:
                    del clips[vieux]
                clips[k] = lire_clip(p["video"])
            return frame_clip(clips[k], t - starts[k], k)
        img, mode = imgs[k]
        prog = clamp((t - starts[k]) / max(0.5, ends[k] - starts[k] + FONDU))
        return frame_from(img, mode, prog)

    for fi in range(int(total * FPS)):
        t = fi / FPS
        k = max(i for i, s in enumerate(starts) if s <= t)
        frame = plan_frame(k, t)
        if k > 0 and t - starts[k] < FONDU and not plans[k].get("fin"):
            prev = plan_frame(k - 1, t)
            frame = Image.blend(prev, frame, ease_out(clamp((t - starts[k]) / FONDU)))
        if not plans[k].get("fin"):
            if k == 0:
                draw_hook(frame, plans[0]["voix"], rouges[0], 1.0)
            else:
                if cards[k] is not None:
                    a = ease_out(clamp((t - starts[k]) / 0.35))
                    c = cards[k]
                    frame.paste(c, ((W - c.width) // 2, int(820 - c.height / 2 + 40 * (1 - a))), c)
                else:
                    cur = [c for c in subs[k] if c and c[0]["s"] - 0.05 <= t]
                    if cur:
                        draw_sub(frame, cur[-1], t, rouges[k])
            frame.paste(logo_small, (60, 70), logo_small)
        ff.stdin.write(frame.tobytes())
        if fi % (FPS * 10) == 0:
            print(f"   {t:.0f} s", flush=True)
    ff.stdin.close()
    ff.wait()

    print("contrôle qualité…", flush=True)
    rapport = build.qc(mp4, total, out)
    rapport.update({"id": vid, "titre": script.get("titre"), "moteur": "plein_ecran",
                    "temps_de_rendu_s": round(time.time() - t0)})
    (out / "rapport.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "legende.txt").write_text(script.get("legende", "") + "\n\n" + " ".join(script.get("hashtags", [])),
                                     encoding="utf-8")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-vf",
                    "select='not(mod(n\\,150))',scale=270:480,tile=8x2", "-frames:v", "1", str(out / "planche.jpg")])
    print(json.dumps(rapport, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
