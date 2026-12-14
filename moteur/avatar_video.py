"""Format « personnage qui explique » : voix d'un extrait de prédication + texte cinétique en haut
+ découpe de l'animateur (poses IA de l'utilisateur) en bas, aux couleurs Jeune Chrétien.

Usage : py -3.14 studio/avatar_video.py contenus/JC-A01_xxx.json
"""
import json
import math
import os
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(__file__))
import kinetic  # noqa: E402
import music  # noqa: E402
from render import FPS, H, W, clamp, ease_out, ease_out_back, font, hex2rgb, mix, paste_center  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
AVATAR_DIR = Path(__file__).resolve().parent / "avatar"
kinetic.CENTER_Y = 660          # le texte occupe le haut, le personnage le bas
TEXT_BOTTOM = 950               # le texte ne descend jamais sur la tête du personnage
TEXT_TOP = 420                  # sous la barre d'état du téléphone et les boutons Facebook (retour, recherche)
HEADER_Y = 236                  # bandeau « JEUNE CHRÉTIEN / VOIX : … » : visible une fois publié
AV_H = 900                      # hauteur affichée de la découpe (tête → taille)
AV_TOP = H - AV_H + 40          # le bas du corps sort légèrement de l'écran
OUTRO = 3.2
HOOK_GAP = 0.6                  # silence entre l'ouverture choc et le début de l'extrait


def load_pose(name):
    im = Image.open(AVATAR_DIR / f"{name}.png").convert("RGBA")
    im = im.crop(im.getbbox())
    # poses en pied : on garde de la tête jusqu'à la taille, comme un buste
    max_h = int(im.width * (0.95 if name == "louange" else 1.25))
    if im.height > max_h:
        im = im.crop((0, 0, im.width, max_h))
    k = AV_H / im.height
    im = im.resize((int(im.width * k), AV_H), Image.LANCZOS)
    if im.width > 940:
        k = 940 / im.width
        im = im.resize((940, int(im.height * k)), Image.LANCZOS)
    sh = Image.new("RGBA", (im.width + 80, im.height + 80), (0, 0, 0, 0))
    sh.paste((0, 0, 0, 90), (40, 52), im.split()[3])
    sh = sh.filter(ImageFilter.GaussianBlur(18))
    sh.alpha_composite(im, (40, 40))
    return sh


def envelope(wav_path, n_frames):
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        a = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        if wf.getnchannels() == 2:
            a = a.reshape(-1, 2).mean(axis=1)
    hop = sr // FPS
    env = np.array([np.sqrt(np.mean(a[i * hop:(i + 1) * hop] ** 2)) if i * hop < len(a) else 0 for i in range(n_frames)])
    env = env / (np.percentile(env, 95) + 1e-6)
    out, v = np.zeros_like(env), 0.0
    for i, x in enumerate(env):
        v = v + (x - v) * (0.55 if x > v else 0.18)
        out[i] = min(v, 1.2)
    return out


class Avatar:
    def __init__(self, scenes, acc):
        self.acc = acc
        self.slots = [(s["_start"], s["pose"]) for s in scenes if s.get("pose")]
        self.imgs = {p: load_pose(p) for _, p in self.slots}

    def pose_at(self, t):
        cur, t0 = self.slots[0][1], 0.0
        for st, p in self.slots:
            if st <= t:
                cur, t0 = p, st
        return cur, t0

    def draw(self, frame, t, level):
        p, t0 = self.pose_at(t)
        img = self.imgs[p]
        k = clamp((t - t0) / 0.3) if t0 > 0 else 1.0
        s = (0.9 + 0.1 * ease_out_back(k)) * (1 + 0.012 * level)
        dy = 4 * math.sin(t * 2.2) + 26 * (1 - ease_out(k))
        cx = W / 2
        cy = AV_TOP + img.height / 2 - 40 + dy
        paste_center(frame, img, cx, cy, s, 1.0)


def draw_halo(frame, d, t, acc, level):
    """Grand disque rouge Jeune Chrétien derrière le personnage, avec anneau qui pulse sur la voix."""
    cx, cy = W / 2, AV_TOP + 380
    r = 400
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=acc)
    stripe = mix(acc, (255, 255, 255), 0.12)
    for k in range(-3, 4):
        x = cx + k * 150 + (t * 30) % 150
        d.polygon([(x - 30, cy + r), (x + 30, cy + r), (x + 230, cy - r), (x + 170, cy - r)], fill=stripe)
    # on remasque les bandes hors du disque
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    return m


def credit_pill(acc):
    f = font("bold", 30)
    txt = "VOIX : PASTEUR MOHAMMED SANOGO"
    pill = Image.new("RGBA", (int(f.getlength(txt)) + 70, 64), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pill)
    pd.rounded_rectangle((0, 0, pill.width - 1, 63), radius=32, fill=acc)
    pd.text((35, 13), txt, font=f, fill=(255, 255, 255))
    return pill


def impact(sr):
    """Boom grave + claquement : le « hook sonore » de la toute première image."""
    t = np.arange(int(1.4 * sr)) / sr
    boom = np.sin(2 * np.pi * (38 * t + 90 * (1 - np.exp(-t * 18)) / 18)) * np.exp(-t * 3.2)
    rng = np.random.default_rng(7)
    snap = rng.standard_normal(len(t)) * np.exp(-t * 40) * 0.5
    return (boom + snap) * 0.9


def riser(sr, sec):
    """Souffle montant qui annonce la transition vers l'extrait."""
    n = int(sec * sr)
    rng = np.random.default_rng(3)
    x = rng.standard_normal(n)
    x = np.convolve(x, np.ones(6) / 6, mode="same")
    env = np.linspace(0, 1, n) ** 2
    return x * env * 0.35


def mix_audio(voice_path, out_path, timeline, h0, dur, total, mood):
    with wave.open(str(voice_path), "rb") as wf:
        sr = wf.getframerate()
        v = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    n = int(total * sr)
    v = np.pad(v, (0, max(0, n - len(v))))[:n]
    fx = np.zeros(n, dtype=np.float32)

    def add(sig, at, gain):
        i = int(at * sr)
        if i >= n:
            return
        k = min(len(sig), n - i)
        fx[i:i + k] += sig[:k] * gain

    if h0 > 0:
        add(impact(sr), 0.0, 0.85)
        add(riser(sr, 0.9), max(0.0, h0 - 0.9), 0.7)
        add(music.whoosh(), max(0.0, h0 - 0.12), 0.9)
        add(impact(sr)[: int(0.6 * sr)], h0, 0.35)
    last = None
    for s in timeline:
        p = s.get("pose")
        if p and last and p != last and s["_start"] > h0 + 0.2 and s["_start"] < dur:
            add(music.pop(), s["_start"], 0.25)
        last = p or last
    bed = music.pad_array(total + 1, mood)
    if len(bed) and sr != music.SR:
        bed = np.interp(np.arange(n) * music.SR / sr, np.arange(len(bed)), bed)
    bed = np.pad(bed, (0, max(0, n - len(bed))))[:n] * 0.075
    # la musique s'efface derrière la voix (ducking) et reprend dans les silences / à la fin
    win = int(0.25 * sr)
    lvl = np.sqrt(np.convolve(v ** 2, np.ones(win) / win, mode="same"))
    duck = 1 - 0.55 * np.clip(lvl / 0.08, 0, 1)
    out = np.clip(v + fx + bed * duck, -0.98, 0.98)
    st = (np.stack([out, out], axis=1) * 32767).astype(np.int16)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(st.tobytes())


SMALLER = {"gros": "moyen", "italique": "moyen", "moyen": "petit"}


def fit_text(timeline, accent):
    """Réduit le style des éléments d'une scène tant que le bloc ne tient pas entre le bandeau et le personnage."""
    th, acc = kinetic.THEMES["clair"], hex2rgb(accent)
    limit = TEXT_BOTTOM - TEXT_TOP - 70   # marge pour le petit titre (kicker) au-dessus du bloc
    for s in timeline:
        if s.get("type", "kin") != "kin":
            continue
        for _ in range(6):
            els = [kinetic.ELEMENTS[e.get("k", "texte")](e, th, acc) for e in s["elements"]]
            h = sum(e.h for e in els) + kinetic.GAP * (len(els) - 1)
            if h <= limit:
                break
            texts = [e for e in s["elements"] if e.get("k", "texte") == "texte" and e.get("style", "gros") in SMALLER]
            if not texts:
                break
            big = max(texts, key=lambda e: ["petit", "moyen", "italique", "gros"].index(e.get("style", "gros")))
            big["style"] = SMALLER[big.get("style", "gros")]


def build(cfg_path):
    cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8"))
    out_dir = ROOT / "sorties" / cfg["id"]
    tmp = out_dir / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    src = ROOT / cfg["source"]
    segs = [list(s) for s in cfg["segments"]]
    hook = cfg.get("hook")
    h0 = (hook["src"][1] - hook["src"][0] + HOOK_GAP) if hook else 0.0
    offs, acc_t = [], h0
    for sa, sb in segs:
        offs.append(acc_t)
        acc_t += sb - sa
    dur = acc_t
    total = dur + OUTRO

    def remap(x):
        for (sa, sb), o in zip(segs, offs):
            if sa - 0.05 <= x < sb + 0.05:
                return o + max(0.0, x - sa)
        return None

    wav = tmp / "voix.wav"
    clips = ([hook["src"]] if hook else []) + segs
    parts = "".join(f"[0:a]atrim={sa}:{sb},asetpts=PTS-STARTPTS,afade=t=in:d=0.04,"
                    f"afade=t=out:st={sb - sa - 0.06}:d=0.06[s{i}];" for i, (sa, sb) in enumerate(clips))
    chain = "".join(f"[s{i}]" for i in range(len(clips)))
    if hook:  # silence entre l'ouverture choc et le début de l'extrait (place du « whoosh »)
        parts += f"anullsrc=r=44100:cl=mono,atrim=0:{HOOK_GAP}[gap];"
        chain = "[s0][gap]" + "".join(f"[s{i}]" for i in range(1, len(clips)))
    n_in = len(clips) + (1 if hook else 0)
    fc = (parts + chain + f"concat=n={n_in}:v=0:a=1,aresample=44100,"
          f"loudnorm=I=-15:TP=-1.5,afade=t=out:st={dur - 0.6}:d=0.6,apad=pad_dur={OUTRO}[a]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter_complex", fc, "-map", "[a]",
                    "-ar", "44100", "-ac", "1", "-t", str(total), str(tmp / "voix_seule.wav")], check=True)

    words = json.loads((ROOT / cfg["mots"]).read_text(encoding="utf-8"))
    allw, hookw = [], []
    for seg in words:
        for w in seg["words"]:
            s0 = remap(w["s"])
            if s0 is not None:
                allw.append(dict(w=w["w"], s=s0, e=s0 + (w["e"] - w["s"])))
            if hook and hook["src"][0] - 0.05 <= w["s"] < hook["src"][1]:
                hs = max(0.0, w["s"] - hook["src"][0])
                hookw.append(dict(w=w["w"], s=hs, e=hs + (w["e"] - w["s"])))
    timeline = []
    if hook:
        timeline.append(dict(hook, type="kin", _start=0.0, _end=h0, _words=hookw))
    sc = cfg["scenes"]
    for i, s in enumerate(sc):
        st = remap(s["de"])
        en = remap(sc[i + 1]["de"]) if i + 1 < len(sc) else dur
        s = dict(s, type=s.get("type", "kin"), _start=max(0.0, st), _end=en)
        s["_words"] = [w for w in allw if st - 0.05 <= w["s"] < en]
        timeline.append(s)
    timeline.append({"type": "logo", "_start": dur, "_end": total, "_words": [], "pose": "pouce",
                     "tagline": cfg.get("tagline", "Une parole forte chaque jour")})

    fit_text(timeline, cfg.get("accent", "#c8101e"))
    scenes, th, acc = kinetic.build_scenes(timeline, "clair", cfg.get("accent", "#c8101e"))
    for s in scenes:
        if isinstance(s, kinetic.KinScene):
            bottom = s.tops[-1] + s.els[-1].h
            if bottom > TEXT_BOTTOM:
                dy = max(TEXT_BOTTOM - bottom, TEXT_TOP - s.tops[0])
                s.tops = [x + dy for x in s.tops]
            if s.tops[0] < TEXT_TOP:
                s.tops = [x + TEXT_TOP - s.tops[0] for x in s.tops]
            if s.tops[-1] + s.els[-1].h > TEXT_BOTTOM + 15:
                print(f"  ATTENTION texte trop haut à {s.start:.1f}s (déborde sur le personnage) : raccourcir", flush=True)
        if isinstance(s, kinetic.LogoScene):
            s.t_pill = s.start + 0.6
            s.events = [s.start, s.t_pill]
            s.logo = s.logo.resize((520, int(s.logo.height * 520 / s.logo.width)), Image.LANCZOS)
    if os.environ.get("VERIF"):
        print("VERIF OK", cfg["id"], f"durée {total:.1f}s")
        return None
    mix_audio(tmp / "voix_seule.wav", wav, timeline, h0, dur, total, cfg.get("ambiance", "solennel"))
    avatar = Avatar(timeline, acc)
    bg = kinetic.make_background(th)
    n = int(total * FPS)
    env = envelope(wav, n)
    pill = credit_pill(acc)
    fb = font("bold", 26)
    out = out_dir / f"{cfg['id']}.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-t", str(total),
           "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(n):
            t = i / FPS
            off = int((t * 26) % 60)
            frame = bg.crop((0, off, W, off + H)).convert("RGBA")
            lvl = float(env[i])
            outro = t >= dur
            if not outro:
                layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                ld = ImageDraw.Draw(layer)
                mask = draw_halo(layer, ld, t, acc, lvl)
                halo = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                halo.paste(layer, (0, 0), mask)
                frame.alpha_composite(halo)
                avatar.draw(frame, t, lvl)
            d = ImageDraw.Draw(frame)
            for s in scenes:
                if s.start <= t < s.end:
                    s.draw(frame, d, t)
            d.rectangle((60, HEADER_Y + 25, 76, HEADER_Y + 41), fill=acc)
            d.text((90, HEADER_Y + 18), "JEUNE CHRÉTIEN", font=fb, fill=th["ink"])
            if not outro:
                frame.alpha_composite(pill, (W - pill.width - 60, HEADER_Y))
            d.rectangle((0, 0, int(W * t / total), 8), fill=acc)
            if h0 > 0:  # flash blanc sur l'impact d'ouverture et sur la transition
                fl = max(1 - t / 0.25, 1 - abs(t - h0) / 0.18) if t < h0 + 0.18 else 0
                if fl > 0:
                    frame = Image.blend(frame, Image.new("RGBA", (W, H), (255, 255, 255, 255)), min(fl, 1) * 0.85)
            proc.stdin.write(frame.convert("RGB").tobytes())
            if i % (FPS * 10) == 0:
                print(f"  image {i}/{n}", flush=True)
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode:
        raise RuntimeError("ffmpeg a échoué")
    print("OK", out)
    return out


if __name__ == "__main__":
    build(sys.argv[1])
