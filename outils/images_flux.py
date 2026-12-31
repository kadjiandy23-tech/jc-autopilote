"""Images IA gratuites (FLUX.1-schnell sur Hugging Face, compte gratuit via le secret HF_TOKEN).
Aucune donnée personnelle : uniquement des descriptions de scènes.

Usage : python outils/images_flux.py images/scenes_<id>.json images/<id>
JSON : {"style": "...", "largeur": 720, "hauteur": 1280, "scenes": [{"nom": "00_hook", "image": "...", "graine": 7}]}
Une image déjà faite est sautée : on peut relancer sans tout refaire.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

from gradio_client import Client


def secours(prompt, lw, lh, dest):
    """Si le quota ZeroGPU est épuisé : Inference Providers de Hugging Face (crédits gratuits mensuels du compte)."""
    try:
        from huggingface_hub import InferenceClient
        img = InferenceClient(token=os.environ.get("HF_TOKEN")).text_to_image(
            prompt, model="black-forest-labs/FLUX.1-schnell", width=lw, height=lh)
        img.save(dest, "WEBP", quality=92)
        print("OK (secours)", dest, flush=True)
        return True
    except Exception as e:
        print("   secours impossible :", str(e)[:200], flush=True)
        return False


PERSO_EN = ("Show exactly this scene and action. The young man is a 25-year-old Black Ivorian (West African, dark skin, "
            "short curly hair, light beard, dark brown t-shirt, cargo pants). All people are Black Africans, fully clothed. "
            "Dark cinematic oil painting, chiaroscuro, warm golden light, amber tones. No nudity, no text.")


def proche(cfg_path, heures=36):
    """Pollinations seulement si la vidéo passe bientôt (id JC-JAAMMJJ) : sinon on attend le quota Hugging Face,
    qui donne de meilleures images."""
    import re
    from datetime import datetime, timezone
    m = re.search(r"J(\d{2})(\d{2})(\d{2})", Path(cfg_path).name)
    if not m:
        return True
    quand = datetime(2000 + int(m[1]), int(m[2]), int(m[3]), 18, tzinfo=timezone.utc)
    return (quand - datetime.now(timezone.utc)).total_seconds() < heures * 3600


def secours_pollinations(prompt, lw, lh, dest, graine=7):
    """31/12/2026 — 2e secours gratuit, sans compte ni clé (Pollinations, modèle FLUX) quand le quota gratuit de
    Hugging Face est épuisé. Le service ajoute un petit logo en bas à droite : on le retire en recadrant le bas
    de l'image (10 %), puis on remet au format 9:16 demandé."""
    import io
    import urllib.parse
    import requests
    from PIL import Image
    # Ce modèle comprend mal le français : la description du personnage et du style est donnée en anglais, en tête.
    scene = prompt.split(", peinture à l'huile")[0]  # la scène seule, sans le long style en français
    prompt = ("Scene: " + scene + ". " + PERSO_EN)[:1200]
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
           + f"?width={lw}&height={lh}&model=flux&nologo=true&seed={graine}")
    for k in range(5):
        try:
            time.sleep(12)
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            w, h = img.size
            hc = int(h * 0.90)                      # sans le logo du bas
            wc = min(w, int(hc * lw / lh))          # garde le rapport 9:16
            x = (w - wc) // 2
            img = img.crop((x, 0, x + wc, hc)).resize((lw, lh), Image.LANCZOS)
            img.save(dest, "WEBP", quality=92)
            print("OK (secours Pollinations)", dest, flush=True)
            return True
        except Exception as e:
            print(f"   Pollinations échec {k + 1} : {str(e)[:150]}", flush=True)
            time.sleep(40 * (k + 1))  # service gratuit limité : on espace les demandes
    return False


def main(cfg_path, sortie):
    cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8"))
    out = Path(sortie)
    out.mkdir(parents=True, exist_ok=True)
    flux = Client("black-forest-labs/FLUX.1-schnell", token=os.environ.get("HF_TOKEN") or None, verbose=False)
    lw, lh = cfg.get("largeur", 720), cfg.get("hauteur", 1280)
    ok = 0
    for sc in cfg["scenes"]:
        dest = out / f"{sc['nom']}.webp"
        if dest.exists():
            ok += 1
            continue
        prompt = f"{sc['image']}, {cfg['style']}"
        for k in range(3):
            try:
                r = flux.predict(prompt, sc.get("graine", 7), False, lw, lh, 4, api_name="/infer")
                shutil.copy(r[0], dest)
                ok += 1
                print("OK", dest, flush=True)
                break
            except Exception as e:
                msg = str(e)
                print(f"   échec {k + 1} {sc['nom']} : {msg[:150]}", flush=True)
                if "ZeroGPU" in msg and "limit" in msg:
                    if secours(prompt, lw, lh, dest) or (proche(cfg_path) and secours_pollinations(sc.get("image_en") or prompt, lw, lh, dest, sc.get("graine", 7))):
                        ok += 1
                        break
                    print(f"Quota épuisé et secours indisponibles. {ok}/{len(cfg['scenes'])} images prêtes", flush=True)
                    return
                time.sleep(15 * (k + 1))
    print(f"{ok}/{len(cfg['scenes'])} images prêtes", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
