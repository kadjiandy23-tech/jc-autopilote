"""Nappe musicale originale générée (libre de droits), pour accompagner la voix."""
import wave

import numpy as np

SR = 44100
NOTES = {"A": 220.00, "B": 246.94, "C": 261.63, "D": 293.66, "E": 329.63, "F": 349.23, "G": 392.00}
# Progressions par ambiance : chaque accord = 3 notes (nom + octave relative)
PROGRESSIONS = {
    "espoir": [("C", "E", "G"), ("A", "C", "E"), ("F", "A", "C"), ("G", "B", "D")],
    "solennel": [("A", "C", "E"), ("F", "A", "C"), ("C", "E", "G"), ("G", "B", "D")],
    "doux": [("F", "A", "C"), ("C", "E", "G"), ("D", "F", "A"), ("A", "C", "E")],
    "sombre": [("A", "C", "E"), ("F", "A", "C"), ("D", "F", "A"), ("E", "G", "B")],
}


def battement(seconds, bpm=68, seed=5):
    """Pulsation grave de tension (style récit-enquête) : double battement sourd, comme un cœur."""
    n = int(seconds * SR)
    out = np.zeros(n, dtype=np.float32)
    kl = int(0.4 * SR)
    t = np.arange(kl) / SR
    coup = np.sin(2 * np.pi * np.cumsum(42 + 40 * np.exp(-t * 25)) / SR) * np.exp(-t * 11)
    step = 60 / bpm
    b = 0
    while b * step < seconds:
        for dt, g in ((0.0, 1.0), (0.24, 0.6)):
            i = int((b * step + dt) * SR)
            if i < n:
                out[i:i + kl] += coup[: n - i] * g
        b += 1
    return out


def drone(seconds, seed=6):
    """Nappe sombre continue (grave + souffle filtré) sous tout le récit."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    base = sum(a * np.sin(2 * np.pi * f * t + p) for f, a, p in ((55, 1.0, 0), (82.4, 0.5, 1), (110.3, 0.3, 2)))
    base *= 0.75 + 0.25 * np.sin(2 * np.pi * 0.07 * t)
    rng = np.random.default_rng(seed)
    x, y, souffle = rng.standard_normal(n), 0.0, np.zeros(n)
    for i in range(0, n):
        y += 0.02 * (x[i] - y)
        souffle[i] = y
    out = base * 0.5 + souffle * 0.0  # plus de souffle : il sonnait comme un bruit parasite
    fade = int(1.5 * SR)
    out[:fade] *= np.linspace(0, 1, fade)
    out[-fade:] *= np.linspace(1, 0, fade)
    return (out / (np.max(np.abs(out)) + 1e-9) * 0.5).astype(np.float32)


def _pad(freq, n):
    t = np.arange(n) / SR
    # sinus + harmoniques douces + léger désaccord pour un son « chaud »
    s = sum(a * np.sin(2 * np.pi * freq * h * t + h) for h, a in ((1, 1.0), (2, 0.25), (3, 0.08)))
    s += 0.6 * np.sin(2 * np.pi * freq * 1.003 * t)
    return s


def beat(seconds, bpm=96, seed=1):
    """Rythme doux original : grosse caisse sur chaque temps, charleston sur les contretemps (mono, float)."""
    n = int(seconds * SR)
    out = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(seed)
    step = 60 / bpm
    kl = int(0.35 * SR)
    tk = np.arange(kl) / SR
    kick = np.sin(2 * np.pi * (48 * tk + 60 * (1 - np.exp(-tk * 30)) / 30)) * np.exp(-tk * 9)
    hl = int(0.06 * SR)
    hat = rng.standard_normal(hl) * np.exp(-np.arange(hl) / SR * 70)
    hat = np.diff(hat, prepend=0)  # passe-haut grossier
    b = 0
    while b * step < seconds:
        i = int(b * step * SR)
        out[i:i + kl] += kick[: n - i] * (0.9 if b % 4 == 0 else 0.65)
        j = int((b + 0.5) * step * SR)
        if j < n:
            out[j:j + hl] += hat[: n - j] * 0.12
        b += 1
    return out


def pop(seconds=0.09):
    t = np.arange(int(seconds * SR)) / SR
    f = 1100 - 4000 * t
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 45)).astype(np.float32)


def whoosh(seconds=0.32, seed=2):
    n = int(seconds * SR)
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(n)
    # bruit filtré dont la « brillance » monte puis retombe
    out, y, env = np.zeros(n), 0.0, np.sin(np.linspace(0, np.pi, n)) ** 2
    for i in range(n):
        k = 0.05 + 0.5 * env[i]
        y += k * (x[i] - y)
        out[i] = y
    return (out * env * 0.8).astype(np.float32)


def pad_array(seconds, mood="espoir"):
    import tempfile
    import os
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "pad.wav")
        make_pad(p, seconds, mood)
        with wave.open(p) as w:
            return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2)[:, 0].astype(np.float32) / 32768


def make_pad(path, seconds, mood="espoir", chord_len=4.0):
    prog = PROGRESSIONS.get(mood, PROGRESSIONS["espoir"])
    n_chord = int(chord_len * SR)
    total = int(seconds * SR) + n_chord
    out = np.zeros(total)
    env = np.ones(n_chord + SR)  # chaque accord déborde d'1 s sur le suivant (fondu croisé)
    att = int(1.2 * SR)
    env[:att] = np.linspace(0, 1, att)
    env[-int(1.6 * SR):] = np.linspace(1, 0, int(1.6 * SR))
    i = 0
    while i * n_chord < total:
        chord = prog[i % len(prog)]
        seg = sum(_pad(NOTES[n] / 2, len(env)) for n in chord) + 0.5 * _pad(NOTES[chord[0]] / 4, len(env))
        a, b = i * n_chord, min(total, i * n_chord + len(env))
        out[a:b] += (seg * env)[: b - a]
        i += 1
    out = out[: int(seconds * SR)]
    fade = int(2 * SR)
    out[:fade] *= np.linspace(0, 1, fade)
    out[-fade:] *= np.linspace(1, 0, fade)
    out = out / np.max(np.abs(out)) * 0.5
    stereo = np.stack([out, np.roll(out, 300)], axis=1)  # léger élargissement stéréo
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((stereo * 32767).astype(np.int16).tobytes())


def impact(seconds=1.6, seed=3):
    """Hook sonore : coup grave cinématique (sous-grave qui descend + claquement filtré + queue)."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    boom = np.sin(2 * np.pi * np.cumsum(38 + 90 * np.exp(-t * 14)) / SR) * np.exp(-t * 3.2)
    rng = np.random.default_rng(seed)
    hit = rng.standard_normal(n) * np.exp(-t * 38)
    y, low = 0.0, np.zeros(n)
    for i in range(int(0.25 * SR)):
        y += 0.18 * (hit[i] - y)
        low[i] = y
    return (np.tanh(1.6 * boom) * 0.9 + low * 0.9).astype(np.float32)


def riser(seconds=1.4, seed=4):
    """Montée de tension (bruit qui s'éclaircit + note qui monte) jusqu'au moment fort."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    env = (t / seconds) ** 2
    tone = np.sin(2 * np.pi * np.cumsum(180 + 520 * (t / seconds) ** 2) / SR) * 0.35
    rng = np.random.default_rng(seed)
    x, y, out = rng.standard_normal(n), 0.0, np.zeros(n)
    for i in range(n):
        y += (0.02 + 0.5 * env[i]) * (x[i] - y)
        out[i] = y
    return ((out * 0.7 + tone) * env).astype(np.float32)
