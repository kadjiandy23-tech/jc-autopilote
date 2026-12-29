"""Voix de synthèse (edge-tts) avec horodatage mot à mot."""
import asyncio
import json
import subprocess
import unicodedata
from pathlib import Path

try:
    import edge_tts
except ImportError:  # inutile pour une voix déjà enregistrée
    edge_tts = None


async def _say(text, voice, rate, mp3_path, pitch="+0Hz"):
    com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    words = []
    with open(mp3_path, "wb") as f:
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                # offset et duration sont en unités de 100 ns
                words.append({"w": chunk["text"],
                              "s": chunk["offset"] / 1e7,
                              "e": (chunk["offset"] + chunk["duration"]) / 1e7})
    return words


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def _nrm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if c.isalnum())


def synthesize_joined(lines, voice, rate, pitch, workdir, retries=3):
    """Lit tout le script d'un seul tenant, puis répartit les mots horodatés entre les phrases.

    Une voix « multilingue » devine la langue d'après le texte : une phrase courte lue seule
    (« Tu pleures en silence ? ») peut être prononcée avec un accent étranger. Lu en entier, le
    script donne assez de contexte pour que tout soit en français, avec des enchaînements naturels.
    """
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    mp3, meta = workdir / "voix_complete.mp3", workdir / "voix_complete.json"
    key = {"lines": lines, "voice": voice, "rate": rate, "pitch": pitch}
    if mp3.exists() and meta.exists():
        cached = json.loads(meta.read_text(encoding="utf-8"))
        if cached.get("key") == key:
            return cached
    for attempt in range(retries):
        try:
            words = asyncio.run(_say(" ".join(lines), voice, rate, mp3, pitch))
            break
        except Exception:
            if attempt == retries - 1:
                raise
    # répartition : chaque phrase « consomme » des mots jusqu'à couvrir ses lettres
    per_line, i = [], 0
    for line in lines:
        need, got, cur = len(_nrm(line)), 0, []
        while i < len(words) and got < need:
            cur.append(words[i])
            got += len(_nrm(words[i]["w"]))
            i += 1
        per_line.append(cur)
    per_line[-1] += words[i:]
    item = {"key": key, "mp3": str(mp3), "lines": per_line, "dur": duration(mp3)}
    meta.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    return item


def synthesize(lines, voice, rate, workdir, retries=3):
    """Génère un mp3 + les mots horodatés pour chaque ligne. Réutilise le cache si le texte n'a pas changé."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    result = []
    for i, text in enumerate(lines):
        mp3, meta = workdir / f"voix_{i:02d}.mp3", workdir / f"voix_{i:02d}.json"
        key = {"text": text, "voice": voice, "rate": rate}
        if mp3.exists() and meta.exists():
            cached = json.loads(meta.read_text(encoding="utf-8"))
            if cached.get("key") == key:
                result.append(cached)
                continue
        for attempt in range(retries):
            try:
                words = asyncio.run(_say(text, voice, rate, mp3))
                break
            except Exception:
                if attempt == retries - 1:
                    raise
        item = {"key": key, "mp3": str(mp3), "words": words, "dur": duration(mp3)}
        meta.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
        result.append(item)
    return result

def from_file(lines, src_mp3, workdir):
    """Voix déjà enregistrée (ex. voix clonée ElevenLabs) : horodatage des mots par Whisper, puis même
    répartition entre les phrases que synthesize_joined."""
    import shutil, subprocess
    workdir = Path(workdir); workdir.mkdir(parents=True, exist_ok=True)
    mp3, wj = workdir / "voix_fichier.mp3", workdir / "voix_fichier_mots.json"
    shutil.copyfile(src_mp3, mp3)
    import sys
    subprocess.run([sys.executable, str(Path(__file__).with_name("mots_audio.py")), str(mp3), str(wj)], check=True)
    words = json.loads(wj.read_text(encoding="utf-8"))
    per_line, i = [], 0
    for line in lines:
        need, got, cur = len(_nrm(line)), 0, []
        while i < len(words) and got < need:
            cur.append(words[i]); got += len(_nrm(words[i]["w"])); i += 1
        per_line.append(cur)
    per_line[-1] += words[i:]
    return {"mp3": str(mp3), "lines": per_line, "dur": duration(mp3)}
