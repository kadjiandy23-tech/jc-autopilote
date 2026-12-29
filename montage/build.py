"""Fabrique une vidéo Jeune Chrétien à partir d'un script JSON.

Usage : py -3.14 studio/build.py contenus/<fichier>.json
Sortie : sorties/<id>/<id>.mp4 + legende.txt + planche.jpg + rapport.json
"""
import difflib
import json
import re
import subprocess
import sys
import time
import unicodedata
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import kinetic  # noqa: E402
import music  # noqa: E402
import render  # noqa: E402
import tts  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SR = 44100
GAP = 0.22        # silence entre deux phrases
CTA_TAIL = 1.4    # temps laissé sur l'écran final après la voix


class CharteError(Exception):
    pass


def norm(s):
    return re.sub(r"\s+", " ", s.replace("’", "'").replace(" ;", ";").strip())


def _mots(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9']+", s)


def mots_mal_prononces(attendu, entendu, min_len=6):
    """Mots longs (noms propres, mots rares) qu'on ne retrouve pas dans ce que Whisper a entendu :
    signe que la voix de synthèse les a mal prononcés (souvent avec un accent étranger), même quand
    la phrase entière est quand même classée « français » avec une bonne probabilité."""
    a, b = _mots(attendu), _mots(entendu)
    sm = difflib.SequenceMatcher(None, a, b)
    bad = []
    for tag, i1, i2, _j1, _j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            bad += [w for w in a[i1:i2] if len(w) >= min_len]
    return bad


def check(script):
    """Contrôles automatiques de la charte (CHARTE_CONTENUS.md). Lève CharteError au premier problème."""
    vf = ROOT / "studio" / "versets_verifies.json"
    vf = vf if vf.exists() else ROOT / "moteur" / "versets_verifies.json"
    verses = json.loads(vf.read_text(encoding="utf-8"))
    engine = kinetic.SCENES if script.get("moteur") == "dynamique" else render.SCENES
    for s in script["scenes"]:
        if s["type"] not in engine:
            raise CharteError(f"type de scène inconnu : {s['type']}")
        if s["type"] == "verset":
            ref = s["ref"]
            if ref not in verses:
                raise CharteError(f"verset non vérifié : {ref} (l'ajouter à versets_verifies.json après vérification)")
            if norm(s["texte"]) != norm(verses[ref]["texte"]):
                raise CharteError(f"le texte de {ref} ne correspond pas à la Louis Segond 1910 vérifiée")
            if not norm(s["voix"]).startswith(norm(s["texte"]).rstrip(".")):
                raise CharteError(f"la voix de {ref} doit commencer par le verset mot pour mot")
    if script["scenes"][0]["type"] in ("cta", "logo"):
        raise CharteError("la vidéo ne peut pas commencer par l'appel à l'action")
    if script["scenes"][-1]["type"] not in ("cta", "logo"):
        raise CharteError("la vidéo doit finir par l'écran d'appel à l'action")
    leg = script["legende"]
    tags = script.get("hashtags", [])
    if re.search(r"https?://|www\.", leg):
        raise CharteError("pas de lien dans la légende")
    if len(tags) > 5:
        raise CharteError("5 hashtags maximum")
    caps = sum(c.isupper() for c in leg) / max(1, sum(c.isalpha() for c in leg))
    if caps > 0.2:
        raise CharteError("trop de majuscules dans la légende")
    if re.search(r"(?i)(tape|écris|ecris|commente)\s+amen|partage.{0,30}(béni|recevr)", leg):
        raise CharteError("appât à l'engagement interdit dans la légende")


PY313 = r"C:\Users\TOSHIBA\AppData\Local\Programs\Python\Python313\python.exe"


def check_language(track, timeline, work):
    """Assemble la voix seule, puis fait détecter la langue de chaque phrase par Whisper (Python 3.13)."""
    end = max(s["_end"] for s in timeline) + 1
    voice = np.zeros(int(end * SR), dtype=np.float32)
    for start, mp3 in track:
        a = load_mono(mp3)
        i = int(start * SR)
        voice[i:i + len(a)] += a[: len(voice) - i]
    wav = work / "voix_seule.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(voice, -1, 1) * 32767).astype(np.int16).tobytes())
    segs = [[s["_words"][0]["s"], s["_words"][-1]["e"]] for s in timeline if s["_words"]]
    seg_file = work / "segments.json"
    seg_file.write_text(json.dumps(segs), encoding="utf-8")
    res = subprocess.run([PY313, str(ROOT / "studio" / "langcheck.py"), str(wav), str(seg_file)],
                         capture_output=True, text=True, encoding="utf-8", check=True)
    out = json.loads(res.stdout.strip().splitlines()[-1])
    (work / "langue.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def load_mono(mp3):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", mp3, "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768


def build(script_path, log=print):
    script = json.loads(Path(script_path).read_text(encoding="utf-8"))
    check(script)
    vid = script["id"]
    out = ROOT / "sorties" / vid
    work = out / "_travail"
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    log("1/5 voix…")
    lines = [s["voix"] for s in script["scenes"]]
    voice_name = script.get("voix", "fr-FR-RemyMultilingualNeural")
    timeline, track = [], []
    if script.get("voix_mode", "continu" if script.get("moteur") == "dynamique" else "phrases") == "continu":
        # tout le script lu d'un seul tenant ; chaque scène commence juste avant son premier mot
        if script.get("voix_fichier"):
            v = tts.from_file(lines, script["voix_fichier"], work)
        else:
            v = tts.synthesize_joined(lines, voice_name, script.get("debit", "+4%"), script.get("hauteur", "+0Hz"), work)
        track.append((0.0, v["mp3"]))
        starts = [0.0] + [max(0.0, ws[0]["s"] - 0.12) if ws else 0.0 for ws in v["lines"][1:]]
        for k in range(1, len(starts)):
            starts[k] = max(starts[k], starts[k - 1] + 0.4)
        total = v["dur"] + (CTA_TAIL if script["scenes"][-1]["type"] in ("cta", "logo") else 0.3)
        for k, (s, ws) in enumerate(zip(script["scenes"], v["lines"])):
            s = dict(s, _start=starts[k], _end=starts[k + 1] if k + 1 < len(starts) else total, _words=ws)
            timeline.append(s)
    else:
        voices = tts.synthesize(lines, voice_name, script.get("debit", "+4%"), work)
        # chaque scène dure le temps de sa phrase + un court silence ;
        # la 1re scène démarre à 0 : l'accroche doit être visible dès la toute première image
        t = 0.0
        for s, v in zip(script["scenes"], voices):
            s = dict(s)
            s["_start"] = t
            s["_words"] = [dict(w, s=w["s"] + t, e=w["e"] + t) for w in v["words"]]
            track.append((t, v["mp3"]))
            t += v["dur"] + script.get("pause", GAP)
            if s["type"] in ("cta", "logo"):
                t += CTA_TAIL
            s["_end"] = t
            timeline.append(s)
        total = t

    log("2/5 vérification de la langue de chaque phrase (Whisper)…")
    lang = check_language(track, timeline, work)
    bad = [x for x in lang if x["langue"] != "fr" or x["proba"] < 0.8]
    if bad:
        raise CharteError("phrase(s) mal prononcée(s) : " + "; ".join(
            f"n°{x['phrase'] + 1} entendue en « {x['langue']} » ({x['proba']}) : {x['entendu']}" for x in bad))
    # Signal (pas un blocage) : même quand la phrase entière passe pour du français, un mot long (nom
    # propre, mot rare) peut être prononcé avec un accent étranger par la voix multilingue sans que le
    # classement de langue de la phrase entière le détecte. La comparaison mot à mot avec ce que Whisper
    # a entendu donne aussi de faux positifs (bruit normal de reconnaissance vocale) : à vérifier à
    # l'oreille avant de publier, ne bloque pas le rendu automatiquement.
    mots_suspects = []
    for x, sc in zip(lang, script["scenes"]):
        for w in mots_mal_prononces(sc["voix"], x["entendu"]):
            mots_suspects.append(f"« {w} » (phrase n°{x['phrase'] + 1} : « {x['entendu']} »)")
    if mots_suspects:
        log("   ATTENTION, à vérifier à l'oreille avant de publier : " + "; ".join(mots_suspects))

    log("3/5 audio (voix + musique originale)…")
    n = int(total * SR) + SR
    voice = np.zeros(n, dtype=np.float32)
    for start, mp3 in track:
        a = load_mono(mp3)
        i = int(start * SR)
        voice[i:i + len(a)] += a[: n - i]
    pad = music.pad_array(total + 1, script.get("ambiance", "espoir"))
    pad = np.pad(pad, (0, max(0, n - len(pad))))[:n]
    dynamic = script.get("moteur") == "dynamique"
    if dynamic:
        scenes, th, acc = kinetic.build_scenes(timeline, script.get("theme", "clair"), script["couleurs"]["accent"])
        beat = music.beat(total + 1, script.get("bpm", 100))[:n]
        bed = pad * 0.55 + beat * 0.6
        # la musique baisse automatiquement quand la voix parle (ducking)
        env = np.convolve(np.abs(voice), np.ones(int(0.12 * SR)) / int(0.12 * SR), mode="same")
        env = np.clip(env / 0.05, 0, 1)
        sfx = np.zeros(n, dtype=np.float32)
        p, wh = music.pop(), music.whoosh()
        for sc in scenes:
            i = int(max(0, sc.start - 0.12) * SR)
            if sc.start > 0:
                sfx[i:i + len(wh)] += wh[: n - i] * 0.35
            for ev in sc.events:
                j = int(ev * SR)
                sfx[j:j + len(p)] += p[: n - j] * 0.10
        mixed = voice + bed * (0.30 - 0.20 * env) + sfx
    else:
        mixed = voice + pad * 0.10
    mixed = mixed[: int(total * SR)]
    raw_wav = work / "mix.wav"
    with wave.open(str(raw_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(mixed, -1, 1) * 32767).astype(np.int16).tobytes())
    final_audio = work / "audio.m4a"
    # compresseur léger (les pics de la voix empêchent sinon d'atteindre -14 LUFS), puis loudnorm en 2 passes
    comp = "acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2"
    target = "I=-14:TP=-1.5:LRA=11"
    meas = subprocess.run(["ffmpeg", "-i", str(raw_wav), "-af", f"{comp},loudnorm={target}:print_format=json",
                           "-f", "null", "-"], capture_output=True, text=True).stderr
    m = json.loads(meas[meas.rindex("{"):meas.rindex("}") + 1])
    af = (f"{comp},loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}"
          f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}")
    norm_wav = work / "mix_norm.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw_wav), "-af", af, "-ar", str(SR), str(norm_wav)],
                   check=True)
    # loudnorm reste souvent ~1 dB sous la cible sur les vidéos courtes : correction de gain + limiteur
    gain = -14 - integrated_lufs(norm_wav)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(norm_wav), "-af",
                    f"volume={gain:.2f}dB,alimiter=limit=0.84:level=false", "-ar", str(SR), "-ac", "2",
                    "-c:a", "aac", "-b:a", "192k", str(final_audio)], check=True)

    log(f"4/5 animation ({total:.1f} s, {int(total * render.FPS)} images)…")
    mp4 = out / f"{vid}.mp4"
    if dynamic:
        kinetic.render(scenes, th, acc, final_audio, mp4, total, log)
    else:
        render.render(timeline, script["couleurs"], script.get("serie", ""), final_audio, mp4, total, log)

    log("5/5 contrôle qualité…")
    report = qc(mp4, total, out)
    caption = script["legende"].strip() + "\n\n" + " ".join(script.get("hashtags", []))
    (out / "legende.txt").write_text(caption, encoding="utf-8")
    write_share_kit(script, out)
    report.update({"id": vid, "titre": script["titre"], "duree_prevue": round(total, 2),
                   "temps_de_rendu_s": round(time.time() - t0), "test": script.get("test"),
                   "mots_a_verifier_a_l_oreille": mots_suspects})
    (out / "rapport.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    log(json.dumps(report, ensure_ascii=False))
    return report


def integrated_lufs(path):
    out = subprocess.run(["ffmpeg", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", out)[-1])


def first_frame_has_text(mp4, png):
    """La 1re image doit montrer l'accroche : on compte les pixels très différents du fond (le texte),
    que le fond soit clair ou sombre."""
    from PIL import Image
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-frames:v", "1", str(png)], check=True)
    zone = Image.open(png).convert("L").crop((80, 400, 1000, 1300))
    hist = zone.histogram()
    total = zone.width * zone.height
    acc, fond = 0, 0
    for v, c in enumerate(hist):  # valeur médiane = couleur du fond
        acc += c
        if acc >= total / 2:
            fond = v
            break
    texte = sum(c for v, c in enumerate(hist) if abs(v - fond) > 90)
    return texte / total > 0.02


def write_share_kit(script, out):
    """Kit de partage prêt à copier : messages variés pour les groupes, WhatsApp, canal, commentaire épinglé."""
    p = script.get("partage")
    if not p:
        return
    for m in p.get("groupes", []) + [p.get("whatsapp", ""), p.get("canal", ""), p.get("commentaire", "")]:
        if re.search(r"(?i)(tape|écris|ecris|commente)\s+amen|partage.{0,30}(béni|recevr)", m):
            raise CharteError("appât à l'engagement interdit dans le kit de partage")
    lines = [f"KIT DE PARTAGE – {script['id']} – {script['titre']}", "",
             "RÈGLES : au moins 10 groupes, 15-20 min d'écart, un message différent par groupe,",
             "jamais le même groupe deux fois dans la journée. Revenir répondre aux commentaires.", ""]
    for i, m in enumerate(p.get("groupes", []), 1):
        lines += [f"--- Message groupe {i} ---", m, ""]
    for label, key in (("Statut WhatsApp", "whatsapp"), ("Canal « Jeunesse chrétienne »", "canal"),
                       ("Commentaire à épingler sous la vidéo", "commentaire")):
        if p.get(key):
            lines += [f"--- {label} ---", p[key], ""]
    (out / "partage.txt").write_text("\n".join(lines), encoding="utf-8")


def qc(mp4, expected, out):
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                       "stream=codec_type,codec_name,width,height,r_frame_rate:format=duration,size",
                                       "-of", "json", str(mp4)], capture_output=True, text=True, check=True).stdout)
    v = next(s for s in probe["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in probe["streams"])
    dur = float(probe["format"]["duration"])
    # décodage complet : toute erreur de décodage apparaît sur stderr
    dec = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-f", "null", "-"], capture_output=True, text=True)
    loud = subprocess.run(["ffmpeg", "-i", str(mp4), "-af", "ebur128", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", loud)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-vf",
                    f"fps={10 / max(dur, 1):.4f},scale=216:384,tile=10x1", "-frames:v", "1",
                    str(out / "planche.jpg")], check=True)
    checks = {
        "format_1080x1920": (v["width"], v["height"]) == (1080, 1920),
        "piste_audio": has_audio,
        "duree_ok": abs(dur - expected) < 0.5,
        "decodage_sans_erreur": dec.returncode == 0 and not dec.stderr.strip(),
        "volume_-14_lufs": bool(m) and abs(float(m[-1]) + 14) <= 1.0,
        "accroche_visible_image_0": first_frame_has_text(mp4, out / "_travail" / "image0.png"),
    }
    return {"duree_reelle": round(dur, 2), "taille_mo": round(int(probe["format"]["size"]) / 1e6, 1),
            "loudness_lufs": float(m[-1]) if m else None, "controles": checks, "ok": all(checks.values())}


if __name__ == "__main__":
    try:
        r = build(sys.argv[1])
    except CharteError as e:
        print("REFUSÉ PAR LA CHARTE :", e)
        sys.exit(2)
    sys.exit(0 if r["ok"] else 1)
