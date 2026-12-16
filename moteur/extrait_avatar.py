"""Format hybride (16/11/2026) : vraie vidéo de prédication dans le cadre rouge Jeune Chrétien
+ personnage animé de l'utilisateur qui « réagit » en bas à droite + sous-titres mot à mot
+ accroche choc (phrase la plus forte en ouverture, bandeau-question, boom). Voix d'accroche de
l'utilisateur en option (« voix_hook » : fichier audio joué avant la phrase du pasteur).

Usage : py -3.14 studio/extrait_avatar.py contenus/JC-C01_xxx.json
Config : id, source (mp4), hook {src:[a,b], txt}, segments [[a,b],...], mots (mots.json en temps source),
         titre (bandeau permanent), poses (liste, change toutes les ~6 s), ambiance, voix_hook (optionnel).
"""
import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(__file__))
import music  # noqa: E402
from avatar_video import envelope, impact, load_pose, riser  # noqa: E402
from extrait import CROPS, OUTRO, OUTRO_DUREE, planche, resolution  # noqa: E402
from render import FPS, H, W, clamp, ease_out, ease_out_back, font, paste_center  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HAB = Path(__file__).resolve().parent / "ressources"
RED = (200, 16, 30)
YELLOW = (255, 214, 0)
FRAME = (95, 310, 985, 1280)        # fenêtre vidéo du cadre rouge
AV_SCALE = 0.62                     # personnage en buste, réduit, qui chevauche le coin bas-droit
AV_CX, AV_BOTTOM = 870, 1478        # au-dessus de la zone recouverte par l'interface Reels (~1480+)
SUB_CX, SUB_Y, SUB_W = 340, 1300, 560


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def overlay_haut():
    """Bandeau JEUNE CHRÉTIEN + logo de l'habillage rouge, sans « PAROLE FORTE / Source » du bas."""
    p = ROOT / "sorties" / "_overlay_haut.png"
    if not p.exists():
        ov = Image.open(HAB / "overlay_rouge.png").convert("RGBA")
        a = ov.split()[3]
        ImageDraw.Draw(a).rectangle((0, FRAME[3] - 5, W, H), fill=0)
        ov.putalpha(a)
        ov.save(p)
    return p


def mots_groupes(words):
    """Groupes de 2 à 4 mots pour les sous-titres (coupure sur ponctuation ou silence)."""
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) >= 4 or w["s"] - cur[-1]["e"] > 0.35):
            groups.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.,!?;:]$", w["w"]) and len(cur) >= 2:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    out = []
    for i, g in enumerate(groups):
        end = groups[i + 1][0]["s"] if i + 1 < len(groups) else g[-1]["e"] + 0.4
        out.append((g[0]["s"], min(end, g[-1]["e"] + 0.8), g))
    return out


def _norm(s):
    return re.sub(r"[^\w']", "", s.lower().replace("’", "'"))


def apply_corrections(words, corrections):
    """Corrige les erreurs de transcription : [[« ancienne suite de mots », « nouvelle »], ...].
    Les nouveaux mots se répartissent sur la durée des anciens (synchronisation conservée)."""
    # Whisper sépare les traits d'union (« envoie -moi ») : on recolle au mot précédent, avant et après
    def _merge(ws):
        out = []
        for w in ws:
            if out and len(w["w"]) > 1 and w["w"].startswith("-"):
                out[-1] = dict(out[-1], w=out[-1]["w"] + w["w"], e=w["e"])
            else:
                out.append(w)
        return out
    words = _merge(words)
    for old, new in corrections:
        o = [_norm(x) for x in old.replace(" -", "-").split()]
        i = 0
        while i <= len(words) - len(o):
            if [_norm(w["w"]) for w in words[i:i + len(o)]] == o:
                s, e = words[i]["s"], words[i + len(o) - 1]["e"]
                nw = new.split()
                step = (e - s) / max(1, len(nw))
                words[i:i + len(o)] = [dict(w=x, s=s + k * step, e=s + (k + 1) * step) for k, x in enumerate(nw)]
                i += len(nw)
            else:
                i += 1
    return _merge(words)


def wrap(words, f, maxw):
    lines, cur = [], []
    for w in words:
        test = " ".join(x for x, _ in cur + [w])
        if cur and f.getlength(test) > maxw:
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def draw_subs(frame, groups, t):
    for s, e, g in groups:
        if s <= t < e:
            f = font("black", 62)
            items = [(re.sub(r"[^\w'’\-?!À-ÿ]", "", w["w"]).upper(), w) for w in g]
            items = [(x, w) for x, w in items if x]
            if not items:
                return
            lines = wrap(items, f, SUB_W)[-2:]
            k = ease_out_back(clamp((t - s) / 0.18))
            d = ImageDraw.Draw(frame)
            y = SUB_Y + (1 - k) * 18
            for line in lines:
                tw = f.getlength(" ".join(x for x, _ in line))
                x = SUB_CX - tw / 2
                for txt, w in line:
                    col = YELLOW if w["s"] <= t < max(w["e"], w["s"] + 0.15) else (255, 255, 255)
                    d.text((x, y), txt, font=f, fill=col, stroke_width=7, stroke_fill=(20, 0, 0))
                    x += f.getlength(txt + " ")
                y += 74
            return


def banner(txt, maxw=800):
    """Bandeau-question d'ouverture : boîte blanche, texte noir, mots *entre étoiles* en rouge."""
    f = font("black", 70)
    # Mots *entre étoiles* en rouge, même collés à une apostrophe (« L'*ARGENT* ») ; les étoiles ne s'affichent jamais.
    words, rouge = [], False
    for p in txt.replace('"', "").split():
        n = p.count("*")
        red = rouge or n > 0
        if n % 2:
            rouge = not rouge
        mot = p.replace("*", "")
        if mot:
            words.append((mot.upper(), red))
    lines = wrap(words, f, maxw)
    lh = 84
    box = Image.new("RGBA", (maxw + 80, len(lines) * lh + 60), (0, 0, 0, 0))
    d = ImageDraw.Draw(box)
    d.rounded_rectangle((0, 0, box.width - 1, box.height - 1), radius=34, fill=(255, 255, 255, 245))
    y = 30
    for line in lines:
        tw = f.getlength(" ".join(x for x, _ in line))
        x = (box.width - tw) / 2
        for x_txt, red in line:
            d.text((x, y), x_txt, font=f, fill=RED if red else (15, 15, 15))
            x += f.getlength(x_txt + " ")
        y += lh
    return box


def title_pill(txt):
    f = font("black", 40)
    txt = txt.upper()
    pill = Image.new("RGBA", (int(f.getlength(txt)) + 60, 74), (0, 0, 0, 0))
    d = ImageDraw.Draw(pill)
    d.rounded_rectangle((0, 0, pill.width - 1, 73), radius=37, fill=RED + (255,), outline=(255, 255, 255), width=4)
    d.text((30, 14), txt, font=f, fill=(255, 255, 255))
    return pill


def crop_ratio(w, h, r):
    """Recadrage au rapport r (largeur/hauteur) ; pour une source horizontale, on garde le haut (82 %)
    pour éviter les bandeaux-titres incrustés en bas par les chaînes YouTube."""
    if w / h > r:
        hu = (int(h * 0.82) if w > h else h) // 2 * 2
        cw = int(hu * r) // 2 * 2
        return f"crop={cw}:{hu}:{(w - cw) // 2}:0"
    ch = int(w / r) // 2 * 2
    return f"crop={w}:{ch}:0:0"


def build(cfg_path):
    global SUB_CX, SUB_Y, SUB_W
    cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8"))
    plein = True   # 16/12, décision de l'utilisateur : TOUTES les vidéos en plein écran (pasteur en grand, logo + avatar), plus de cadre rouge
    if plein:
        SUB_CX, SUB_Y, SUB_W = 400, 1290, 640  # à gauche de l'avatar (coin bas-droit), au-dessus de l'interface
    ident = cfg["id"]
    out_dir = ROOT / "sorties" / ident
    tmp = out_dir / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    src = str(ROOT / cfg["source"])
    hook = cfg.get("hook")
    clips = ([hook["src"]] if hook else []) + [list(s) for s in cfg["segments"]]
    offs, acc = [], 0.0
    for a, b in clips:
        offs.append(acc)
        acc += b - a
    dur = acc
    h0 = (hook["src"][1] - hook["src"][0]) if hook else 0.0

    # 1) vidéo de base : extraits concaténés dans le cadre rouge
    parts = []
    w_src, h_src = resolution(src)
    for i, (a, b) in enumerate(clips):
        p = tmp / f"c{i}.mp4"
        # Montage vivant (comme les clips de Sanogo qui marchent, filmés à plusieurs caméras) : une phrase sur deux
        # est cadrée plus serrée (zoom 1,2x sur le visage) → chaque coupe change de plan.
        vf = "fps=30"
        if i % 2 == 1:
            vf = (f"crop=trunc(iw/1.2/2)*2:trunc(ih/1.2/2)*2:(iw-ow)/2:(ih-oh)*0.25,"
                  f"scale={w_src}:{h_src}:flags=lanczos,setsar=1,fps=30")
        ff("-ss", str(a), "-i", src, "-t", f"{b - a:.3f}", "-vf", vf, "-c:v", "libx264", "-preset", "fast",
           "-crf", "18", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "1", str(p))
        parts.append(p)
    ins = sum((["-i", str(p)] for p in parts), [])
    chain = "".join(f"[{i}:v][{i}:a]" for i in range(len(parts)))
    crop = CROPS[resolution(src)]
    n_p = len(parts)
    fc = (f"{chain}concat=n={n_p}:v=1:a=1[cv][ca];"
          f"[cv]{crop},scale=890:970,setsar=1,fps=30[c];[c][{n_p + 2}:v]alphamerge[m];"
          f"[{n_p}:v]scale=1080:1920,setsar=1[bg];[bg][m]overlay={FRAME[0]}:{FRAME[1]}:shortest=1[s1];"
          f"[{n_p + 1}:v]scale=1080:1920,setsar=1[ov];[s1][ov]overlay=0:0:shortest=1,fps={FPS},format=rgb24[v];"  # fps : sinon base à 25 i/s lue à 30 (image 1,2x trop rapide)
          f"[ca]loudnorm=I=-15:TP=-1.5[a]")
    base = tmp / "base.mp4"
    if plein:
        w0, h0s = resolution(src)
        fc = (f"{chain}concat=n={n_p}:v=1:a=1[cv][ca];[cv]split[c1][c2];"
              f"[c1]{crop_ratio(w0, h0s, 1080 / 1350)},scale=1080:1350,setsar=1[fg];"
              f"[c2]{crop_ratio(w0, h0s, 1080 / 1920)},scale=1080:1920,setsar=1,boxblur=28:2,eq=brightness=-0.18[fond];"
              f"[fond][fg]overlay=0:250,fps={FPS},format=rgb24[v];[ca]loudnorm=I=-15:TP=-1.5[a]")
        ff(*ins, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}", "-c:v", "libx264",
           "-preset", "fast", "-crf", "16", "-c:a", "pcm_s16le", str(base.with_suffix(".mkv")))
    else:
        ff(*ins, "-loop", "1", "-i", str(HAB / "bg_rouge.png"), "-loop", "1", "-i", str(overlay_haut()),
           "-loop", "1", "-i", str(HAB / "mask_rouge.png"), "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
           "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-c:a", "pcm_s16le", str(base.with_suffix(".mkv")))
    base = base.with_suffix(".mkv")
    voix = tmp / "voix_seule.wav"
    ff("-i", str(base), "-vn", "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", str(voix))

    # option : voix d'accroche de l'utilisateur, jouée par-dessus l'ouverture (le pasteur est baissé)
    # (gérée au mixage)

    # 2) sous-titres : mots remis sur la ligne de temps de sortie
    words = json.loads((ROOT / cfg["mots"]).read_text(encoding="utf-8"))
    for a, b, txt in cfg.get("ajouts", []):  # phrases que la transcription a sautées : [début, fin, texte]
        toks = txt.split()
        st = (b - a) / len(toks)
        words.append({"words": [dict(w=x, s=a + k * st, e=a + (k + 1) * st) for k, x in enumerate(toks)]})
    allw = []
    for seg in words:
        for w in seg["words"]:
            for (a, b), o in zip(clips, offs):
                if a - 0.02 <= w["s"] < b:
                    s0 = o + w["s"] - a
                    allw.append(dict(w=w["w"], s=s0, e=min(o + (b - a), s0 + w["e"] - w["s"])))
    allw.sort(key=lambda x: x["s"])
    merged = []  # Whisper coupe « t » + « 'envoyer » : on recolle les apostrophes
    for w in allw:
        if merged and (w["w"][:1] in "'’" or merged[-1]["w"][-1:] in "'’"):
            merged[-1] = dict(merged[-1], w=merged[-1]["w"] + w["w"], e=w["e"])
        else:
            merged.append(w)
    allw = apply_corrections(merged, cfg.get("corrections", []))
    groups = mots_groupes(allw)

    # 3) audio : voix + boom d'ouverture + whoosh de transition + pops + nappe discrète
    with wave.open(str(voix), "rb") as wf:
        sr = wf.getframerate()
        v = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    n = int(dur * sr)
    v = np.pad(v, (0, max(0, n - len(v))))[:n]
    fx = np.zeros(n, dtype=np.float32)

    def add(sig, at, gain):
        i = int(at * sr)
        if 0 <= i < n:
            k = min(len(sig), n - i)
            fx[i:i + k] += sig[:k] * gain

    add(impact(sr), 0.0, 0.8)
    if h0:
        add(riser(sr, 0.8), max(0.0, h0 - 0.8), 0.5)
        add(music.whoosh(), max(0.0, h0 - 0.1), 0.8)
    poses = cfg.get("poses") or ["pointer", "reflexion", "accueil", "bras_croises", "humilite", "pouce", "priere", "louange"]
    period = 6.0
    slots = [(0.0, "pointer")] + [(h0 + k * period, poses[k % len(poses)]) for k in range(int((dur - h0) / period) + 1)]
    for st, _ in slots[1:]:
        add(music.pop(), st, 0.2)
    bed = music.pad_array(dur + 1, cfg.get("ambiance", "solennel"))
    if len(bed) and sr != music.SR:
        bed = np.interp(np.arange(n) * music.SR / sr, np.arange(len(bed)), bed)
    bed = np.pad(bed, (0, max(0, n - len(bed))))[:n] * 0.06
    win = int(0.25 * sr)
    lvl = np.sqrt(np.convolve(v ** 2, np.ones(win) / win, mode="same"))
    out = np.clip(v + fx + bed * (1 - 0.6 * np.clip(lvl / 0.08, 0, 1)), -0.98, 0.98)
    mix = tmp / "mix.wav"
    with wave.open(str(mix), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.stack([out, out], axis=1) * 32767).astype(np.int16).tobytes())

    # 4) calques animés image par image par-dessus la base
    imgs = {p: load_pose(p) for _, p in slots}
    imgs = {p: im.resize((int(im.width * AV_SCALE), int(im.height * AV_SCALE)), Image.LANCZOS) for p, im in imgs.items()}
    logo = Image.open(HAB / "overlay_rouge.png").convert("RGBA").crop((15, 115, 200, 300))  # pastille du logo
    ban = banner(hook["txt"]) if hook else (banner(cfg["texte_ouverture"]) if cfg.get("texte_ouverture") else None)
    # Algorithme : le texte d'accroche est visible DÈS la 1re image (sans animation d'entrée) et reste ~3 s.
    h_txt = h0 if hook else (3.0 if ban is not None else 0.0)
    abo = title_pill("Abonne-toi à Jeune Chrétien") if cfg.get("structure") == "paroles fortes" else None
    pill = title_pill(cfg["titre"]) if cfg.get("titre") else None
    fcred = font("bold", 26)
    nf = int(dur * FPS)
    env = envelope(mix, nf)
    main = tmp / "main.mp4"
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(base), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          stdout=subprocess.PIPE)
    wr = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-i", str(mix), "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
                           "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                           "-t", f"{dur:.3f}", str(main)], stdin=subprocess.PIPE)
    try:
        for i in range(nf):
            raw = rd.stdout.read(W * H * 3)
            if len(raw) < W * H * 3:
                break
            t = i / FPS
            frame = Image.frombytes("RGB", (W, H), raw).convert("RGBA")
            # personnage : pose courante, petit rebond à chaque changement, respiration sur la voix
            cur, t0 = slots[0][1], 0.0
            for st, p in slots:
                if st <= t:
                    cur, t0 = p, st
            im = imgs[cur]
            k = clamp((t - t0) / 0.3) if t0 > 0 else clamp(t / 0.35)
            s = (0.88 + 0.12 * ease_out_back(k)) * (1 + 0.015 * float(env[i]))
            dy = 5 * math.sin(t * 2.1) + 40 * (1 - ease_out(k))
            paste_center(frame, im, AV_CX, AV_BOTTOM - im.height / 2 + dy, s, 1.0)
            if plein:
                frame.alpha_composite(logo, (24, 60))  # logo Jeune Chrétien en haut à gauche
            d = ImageDraw.Draw(frame)
            # crédit discret
            d.text((40, 1545) if plein else (FRAME[0] + 26, FRAME[3] - 52), "Pasteur Mohammed Sanogo · Jeune Chrétien",
                   font=fcred, fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0))
            if ban is not None and t < h_txt + 0.4:
                kk = ease_out_back(clamp(t / 0.35)) if hook else 1.0
                fade = clamp((h_txt + 0.4 - t) / 0.3)
                b = ban.copy()
                if fade < 1:
                    b.putalpha(b.split()[3].point(lambda a: int(a * fade)))
                paste_center(frame, b, W / 2, FRAME[1] + 40 + ban.height / 2, 0.7 + 0.3 * kk, 1.0)
            elif pill is not None:
                kk = ease_out_back(clamp((t - h_txt - 0.4) / 0.35))
                paste_center(frame, pill, W / 2, FRAME[1] + 10, 0.6 + 0.4 * kk, 1.0)
            # Invitation à s'abonner PENDANT les 3 dernières secondes de parole (pas d'écran de fin : il fait
            # partir les gens avant la fin et casse la boucle).
            draw_subs(frame, groups, t)
            # « Abonne-toi » dessiné APRÈS les sous-titres et au-dessus d'eux : il n'est plus jamais caché (15/12).
            if abo is not None and t > dur - 3.0:
                kk = ease_out_back(clamp((t - dur + 3.0) / 0.35))
                paste_center(frame, abo, 420 if plein else W / 2, 1150 if plein else 1200, 0.6 + 0.4 * kk, 1.0)
            d = ImageDraw.Draw(frame)
            d.rectangle((0, 0, int(W * t / dur), 8), fill=RED)
            fl = (1 - abs(t - h0) / 0.15) if h0 and abs(t - h0) < 0.15 else 0  # flash seulement à la coupe accroche → extrait
            if fl > 0:
                frame = Image.blend(frame, Image.new("RGBA", (W, H), (255, 255, 255, 255)), min(fl, 1) * 0.8)
            wr.stdin.write(frame.convert("RGB").tobytes())
            if i % (FPS * 10) == 0:
                print(f"  image {i}/{nf}", flush=True)
    finally:
        wr.stdin.close()
        wr.wait()
        rd.stdout.close()
        rd.wait()

    # 5) écran de fin, compression, planche
    final = out_dir / f"{ident}.mp4"
    outro = cfg.get("structure") != "paroles fortes"
    tot = dur + (OUTRO_DUREE if outro else 0)
    if not outro:
        ff("-i", str(main), "-c", "copy", "-movflags", "+faststart", str(final))
    else:
      ff("-i", str(main), "-i", OUTRO, "-filter_complex",
       "[0:v]fps=30,setsar=1[v0];[1:v]fps=30,setsar=1[v1];[0:a]aresample=48000,aformat=channel_layouts=stereo[a0];"
       "[1:a]aresample=48000,aformat=channel_layouts=stereo[a1];[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]",
       "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-b:a", "128k",
       "-t", f"{tot:.3f}", "-movflags", "+faststart", str(final))
    comp = out_dir / f"{ident}_compresse.mp4"
    # Qualité d'abord (14/12) : Make transmet un lien, Facebook/Instagram récupèrent le fichier eux-mêmes — plus de
    # limite de 10 Mo. Haute qualité (CRF 19, jusqu'à 8 Mbit/s), comme les Reels qui marchent.
    # 15/12 : en CRF, une source qui bouge peu donnait 1,2 Mbit/s → montage refusé au contrôle (« image trop
    # compressée »). Débit moyen visé de 4 Mbit/s (jamais sous ~2), plafond 8 Mbit/s : qualité constante.
    ff("-i", str(final), "-c:v", "libx264", "-preset", "slow", "-b:v", "4000k", "-minrate", "2500k", "-maxrate", "8000k", "-bufsize", "16000k",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-t", f"{tot:.3f}", "-movflags", "+faststart", str(comp))
    planche(str(comp), str(out_dir / "planche.jpg"))
    print(f"OK {ident} : {tot:.1f} s, {comp.stat().st_size / 1e6:.1f} Mo")


if __name__ == "__main__":
    build(sys.argv[1])
