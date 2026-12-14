"""Transcription mot à mot (faster-whisper small) d'une liste de passages, pour le format avatar.

Usage : py -3.13 studio/mots_lot.py lot.json   où lot.json = [{"id": "JC-A02", "source": "...mp4", "de": 330, "a": 405}, ...]
Sortie : sorties/<id>/tmp/mots.json (horodatage absolu dans la source).
"""
import json
import os
import subprocess
import sys
import wave

import numpy as np
from faster_whisper import WhisperModel

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
model = WhisperModel(os.environ.get("JC_WHISPER", "small"), device="cpu", compute_type="int8")
for job in json.load(open(sys.argv[1], encoding="utf-8")):
    out_dir = os.path.join(ROOT, "sorties", job["id"], "tmp")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "mots.json")
    if os.path.exists(dst):
        continue
    wav = os.path.join(out_dir, "zone.wav")
    a, b = job["de"], job["a"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(a), "-i", os.path.join(ROOT, job["source"]),
                    "-t", str(b - a), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav], check=True)
    with wave.open(wav, "rb") as wf:
        audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    segs, _ = model.transcribe(audio, language="fr", vad_filter=True, word_timestamps=True)
    res = [{"start": round(s.start + a, 2), "end": round(s.end + a, 2), "text": s.text.strip(),
            "words": [{"w": w.word.strip(), "s": round(w.start + a, 2), "e": round(w.end + a, 2)} for w in s.words]}
           for s in segs]
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("OK", job["id"], len(res), flush=True)
