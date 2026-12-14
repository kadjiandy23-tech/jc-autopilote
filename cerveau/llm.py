"""Le cerveau IA, en version gratuite.

1er choix : GitHub Models (gratuit, quota journalier, utilise le GITHUB_TOKEN fourni automatiquement aux Actions).
Secours : Google Gemini (clé gratuite GEMINI_API_KEY) si le quota GitHub est atteint.
"""
import json
import os
import re
import time

import requests

import etat


def _github(messages, modele):
    r = requests.post("https://models.github.ai/inference/chat/completions",
                      headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                               "Content-Type": "application/json"},
                      json={"model": modele, "messages": messages, "temperature": 0.3}, timeout=300)
    if r.status_code == 429:
        raise RuntimeError("quota")
    if r.status_code >= 400:
        raise requests.RequestException(f"GitHub Models {modele} → {r.status_code} {r.text[:300]}")
    return r.json()["choices"][0]["message"]["content"]


def _gemini(messages):
    cle = os.environ.get("GEMINI_API_KEY")
    if not cle:
        raise RuntimeError("pas de clé Gemini")
    texte = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
    r = requests.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent",
                      params={"key": cle}, json={"contents": [{"parts": [{"text": texte}]}]}, timeout=300)
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def demander(systeme, utilisateur):
    ia = etat.config().get("ia", {})
    messages = [{"role": "system", "content": systeme}, {"role": "user", "content": utilisateur}]
    erreurs = []
    for modele in (ia.get("modele", "openai/gpt-4.1"), ia.get("modele_secours", "openai/gpt-4.1-mini")):
        for essai in range(3):
            try:
                return _github(messages, modele)
            except RuntimeError:
                erreurs.append(f"{modele}: quota atteint")
                break  # quota atteint pour ce modèle → modèle suivant
            except (requests.RequestException, ValueError, KeyError) as e:
                erreurs.append(f"{modele}: {e}")
                time.sleep(10 * (essai + 1))
    try:
        return _gemini(messages)
    except Exception as e:
        raise RuntimeError(" | ".join(erreurs[-3:] + [f"Gemini: {e}"]))


def demander_json(systeme, utilisateur):
    """Réponse attendue en JSON ; tolère un bloc ```json … ```."""
    rep = demander(systeme + "\nRéponds uniquement avec du JSON valide, sans texte autour.", utilisateur)
    m = re.search(r"```(?:json)?\s*(.*?)```", rep, re.S)
    return json.loads(m.group(1) if m else rep)
