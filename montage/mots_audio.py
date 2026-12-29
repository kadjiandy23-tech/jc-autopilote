"""Mots horodatés d'un fichier audio (voix clonée) via faster-whisper. Lancé sous Python 3.13.
Usage : py -3.13 mots_audio.py voix.mp3 sortie.json"""
import json, subprocess, sys
import numpy as np
from faster_whisper import WhisperModel

src, out = sys.argv[1], sys.argv[2]
pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                     capture_output=True, check=True).stdout
audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=4)
segs, _ = model.transcribe(audio, language="fr", beam_size=5, word_timestamps=True)
words = [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)} for s in segs for w in s.words]
json.dump(words, open(out, "w", encoding="utf-8"), ensure_ascii=False)
print(len(words), "mots")
