"""Scènes 3D animées 100 % gratuites (sans compte) :
image 3D style film d'animation (FLUX.1-schnell, Hugging Face) -> animation IA (Wan 2.2, Hugging Face).

Usage : python scripts/anim3d.py scripts/scenes_<id>.json rendus/animations/<id>
JSON : {"style": "...", "personnage": "...", "scenes": [{"nom": "01_annee", "image": "...", "mouvement": "..."}]}
Une scène déjà faite (mp4 présent) est sautée : on peut relancer sans tout refaire.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

from gradio_client import Client, handle_file

STYLE = ("3D animated movie still, Pixar style, cinematic lighting, soft depth of field, "
         "rich warm colors, highly detailed, vertical composition")


class QuotaEpuise(Exception):
    pass


def essayer(fn, n=3, pause=20):
    for k in range(n):
        try:
            return fn()
        except Exception as e:  # quota, file d'attente… on retente calmement
            if "ZeroGPU" in str(e) and "limit" in str(e):
                raise QuotaEpuise(str(e)[:160])
            print(f"   tentative {k + 1} échouée : {str(e)[:160]}", flush=True)
            time.sleep(pause * (k + 1))
    return None


def main(cfg_path, sortie):
    cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8"))
    out = Path(sortie)
    out.mkdir(parents=True, exist_ok=True)
    style = cfg.get("style", STYLE)
    perso = cfg.get("personnage", "")
    jeton = os.environ.get("HF_TOKEN") or None  # compte Hugging Face gratuit = plus de quota
    flux = Client("black-forest-labs/FLUX.1-schnell", token=jeton, verbose=False)
    wan = Client("zerogpu-aoti/wan2-2-fp8da-aoti-faster", token=jeton, verbose=False)
    ok = 0
    try:
        ok = boucle(cfg, out, style, perso, flux, wan)
    except QuotaEpuise as e:
        print("Quota Hugging Face épuisé, on s'arrête (relancer plus tard) :", e, flush=True)
        ok = len(list(out.glob("*.mp4")))
    print(f"{ok}/{len(cfg['scenes'])} scènes prêtes", flush=True)


def boucle(cfg, out, style, perso, flux, wan):
    ok = 0
    for sc in cfg["scenes"]:
        mp4 = out / f"{sc['nom']}.mp4"
        if mp4.exists():
            ok += 1
            continue
        print(f"-> {sc['nom']}", flush=True)
        img = out / f"{sc['nom']}.webp"
        if not img.exists():
            prompt = f"{style}, {sc['image']}" + (f", {perso}" if sc.get("perso") else "")
            r = essayer(lambda: flux.predict(prompt, sc.get("graine", 7), False, 576, 1024, 4, api_name="/infer"))
            if not r:
                continue
            shutil.copy(r[0], img)
        v = essayer(lambda: wan.predict(handle_file(str(img)),
                                        sc["mouvement"] + ", smooth cinematic 3D animation, stable, no text",
                                        api_name="/generate_video"))
        if not v:
            continue
        shutil.copy(v[0]["video"] if isinstance(v[0], dict) else v[0], mp4)
        ok += 1
        print(f"   OK {mp4}", flush=True)
    return ok


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
