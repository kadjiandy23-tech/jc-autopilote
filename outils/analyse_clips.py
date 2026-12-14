"""Analyse des clips Facebook de Sanogo qui ont le mieux marché : durée, 20 premières secondes, texte complet,
planche d'images (1 image toutes les 3 s) pour étudier ses accroches et son montage."""
import json, subprocess, sys
import numpy as np
from faster_whisper import WhisperModel
ids = sys.argv[1:]
m = WhisperModel("small", compute_type="int8")
for i in ids:
    url = f"https://www.facebook.com/PasteurMohammedSanogo/posts/{i}/"
    subprocess.run([sys.executable, "-m", "yt_dlp", "-f", "b[height<=1080]/bv*+ba", "--merge-output-format", "mp4",
                    "-o", f"{i}.mp4", url], check=False)
    try:
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  f"{i}.mp4"], capture_output=True, text=True).stdout)
    except ValueError:
        print("ECHEC", i); continue
    brut = subprocess.run(["ffmpeg", "-v", "error", "-i", f"{i}.mp4", "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le",
                           "-"], capture_output=True).stdout
    seg, _ = m.transcribe(np.frombuffer(brut, dtype=np.int16).astype(np.float32) / 32768, language="fr")
    seg = list(seg)
    print(f"\n===== {i} | {d:.0f} s")
    for s in seg:
        print(f"[{s.start:5.1f}-{s.end:5.1f}] {s.text.strip()}")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f"{i}.mp4", "-vf",
                    "fps=1/3,scale=240:-2,tile=6x3", "-frames:v", "1", f"planche_{i}.jpg"])
