"""Voix clonée GRATUITE (sans ElevenLabs) : Chatterbox Multilingual (Resemble AI, licence MIT, usage
commercial autorisé), langue forcée en français. Référence : quelques secondes de la voix de l'admin.
Usage : python voix_gratuite.py texte.txt reference.wav sortie.wav"""
import os, re, sys
import torch, torchaudio as ta
import soundfile as sf


def sauver(chemin, wav, sr):  # sans torchcodec (absent sous Windows)
    sf.write(chemin, wav.squeeze(0).cpu().numpy(), sr)
from chatterbox.mtl_tts import ChatterboxMultilingualTTS

texte = open(sys.argv[1], encoding="utf-8").read().strip()
# le modèle lit mal les chiffres : on les écrit en toutes lettres (« 2027 » -> « deux mille vingt-sept »)
from num2words import num2words
texte = re.sub(r"\b1er\b", "premier", texte)
texte = re.sub(r"\d+", lambda m: num2words(int(m.group()), lang="fr"), texte)
ref, sortie = sys.argv[2], sys.argv[3]
model = ChatterboxMultilingualTTS.from_pretrained(device="cuda" if torch.cuda.is_available() else "cpu")
torch.manual_seed(int(os.environ.get("GRAINE", "11")))
# une phrase à la fois (le modèle prononce mieux les phrases courtes) ; « : » et « ; » coupent aussi
if os.environ.get("PAR_LIGNE") == "1":  # une ligne du fichier = une phrase, chacune gardée à part
    brutes = None
    phrases = [l.strip() for l in texte.splitlines() if l.strip()]
else:
    brutes = [p.strip() for p in re.split(r"(?<=[.!?:;])\s+", texte) if p.strip()]
    # les phrases très courtes sont mal prononcées seules : on les colle à la suivante
    phrases, cur = [], ""
    for p in brutes:
        cur = (cur + " " + p).strip()
        if len(cur) >= 45:
            phrases.append(cur)
            cur = ""
    if cur:
        if phrases and len(cur) < 45:
            phrases[-1] += " " + cur
        else:
            phrases.append(cur)

# juge : Whisper réécoute chaque essai, on garde celui qui dit le plus exactement le texte
import difflib, unicodedata
import numpy as np
from faster_whisper import WhisperModel
juge = WhisperModel("small", device="cpu", compute_type="int8")


def mots(t):
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", t)


def score(wav, sr, attendu):
    a = wav[0].numpy().astype(np.float32)
    idx = np.linspace(0, len(a) - 1, int(len(a) * 16000 / sr)).astype(int)
    segs, _ = juge.transcribe(a[idx], language="fr", beam_size=1, word_timestamps=True)
    segs = list(segs)
    entendu = " ".join(s.text for s in segs)
    fins = [w.end for s in segs for w in (s.words or [])]
    fin = max(fins) if fins else None
    entendu = re.sub(r"(\d+)(er|ère)?", lambda m: "premier" if m.group(2) and m.group(1) == "1"
                     else num2words(int(m.group(1)), lang="fr"), entendu)
    return difflib.SequenceMatcher(None, mots(attendu), mots(entendu)).ratio(), entendu, fin


def nettoyer(wav, sr):
    """Coupe le bruit qui traîne après le dernier mot (le « rrrr » de fin) et le silence du début."""
    a = wav[0]
    env = torch.nn.functional.avg_pool1d(a.abs()[None, None], int(sr * 0.03), stride=int(sr * 0.01))[0, 0]
    seuil = env.max() * 0.06
    voix = (env > seuil).nonzero()
    if len(voix):
        debut = max(0, int(voix[0]) * int(sr * 0.01) - int(sr * 0.03))
        fin = min(len(a), int(voix[-1]) * int(sr * 0.01) + int(sr * 0.06))
        a = a[debut:fin].clone()
    n = int(sr * 0.04)
    a[-n:] *= torch.linspace(1, 0, n)
    return a[None]


morceaux, scores = [], []
for i, p in enumerate(phrases):
    print(f"{i+1}/{len(phrases)} : {p[:60]}", flush=True)
    meilleur = None
    for essai in range(int(os.environ.get("ESSAIS", "3"))):
        w = model.generate(p, language_id="fr", audio_prompt_path=ref, exaggeration=float(os.environ.get("EXAG", "0.5")),
                           cfg_weight=float(os.environ.get("CFG", "0.5")))
        w = nettoyer(w, model.sr)
        sc, entendu, fin = score(w, model.sr, p)
        if fin is not None and w.shape[1] > int((fin + 0.45) * model.sr):  # bruit/parasites après le dernier mot
            w = w[:, : int((fin + 0.35) * model.sr)].clone()
            n = int(model.sr * 0.05)
            w[0, -n:] *= torch.linspace(1, 0, n)
        print(f"   essai {essai + 1} : {sc:.2f} « {entendu.strip()[:70]} »", flush=True)
        if meilleur is None or sc > meilleur[0]:
            meilleur = (sc, w)
        if sc >= float(os.environ.get("SEUIL", "0.97")):
            break
    wav = meilleur[1]
    if os.environ.get("PAR_LIGNE") == "1":
        os.makedirs(sortie + "_phrases", exist_ok=True)
        sauver(f"{sortie}_phrases/{i + 1:02d}.wav", wav, model.sr)
        scores.append({"phrase": p, "score": round(meilleur[0], 3)})
    pause = float(os.environ.get("PAUSE_VIRG", "0.3")) if p.endswith((",", ":", ";")) else float(os.environ.get("PAUSE_POINT", "0.6"))
    morceaux += [wav, torch.zeros(1, int(model.sr * pause))]
brut = sortie + ".brut.wav"
sauver(brut, torch.cat(morceaux, dim=1), model.sr)
# plus percutant : débit légèrement accéléré (sans changer la hauteur de la voix) et volume homogène
import subprocess
vitesse = os.environ.get("VITESSE", "1.07")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", brut, "-af",
                f"atempo={vitesse},acompressor=threshold=-22dB:ratio=3:attack=4:release=90,loudnorm=I=-16:TP=-1.5",
                "-ar", "24000", sortie], check=True)
os.remove(brut)
if scores:
    import json
    open(sortie + "_phrases/scores.json", "w", encoding="utf-8").write(json.dumps(scores, ensure_ascii=False, indent=1))
print("OK", sortie)
