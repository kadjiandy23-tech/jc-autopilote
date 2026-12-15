"""Le cerveau IA, en version gratuite.

1er choix : Google Gemini (offre gratuite, clé GEMINI_API_KEY dans les secrets GitHub).
Secours : GitHub Models, s'il redevient disponible.
"""
import json
import os
import re
import time

import requests

import etat

_INTERVALLE = 8  # secondes minimum entre deux demandes à Gemini
_dernier = 0.0


def _github(messages, modele):
    r = requests.post("https://models.github.ai/inference/chat/completions",
                      headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                               "Content-Type": "application/json"},
                      json={"model": modele, "messages": messages, "temperature": 0.3}, timeout=120)
    if r.status_code == 429:
        raise RuntimeError("quota")
    if r.status_code >= 400:
        raise requests.RequestException(f"GitHub Models {modele} → {r.status_code} {r.text[:300]}")
    return r.json()["choices"][0]["message"]["content"]


def _gemini(messages, modele=None):
    cle = os.environ.get("GEMINI_API_KEY")
    if not cle:
        raise RuntimeError("pas de clé Gemini")
    texte = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
    modele = modele or etat.config().get("ia", {}).get("gemini_modele", "gemini-flash-latest")
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{modele}:generateContent",
                      params={"key": cle}, json={"contents": [{"parts": [{"text": texte}]}],
                                                 "generationConfig": {"temperature": 0.3}}, timeout=120)
    if r.status_code == 429:
        raise RuntimeError("Gemini 429 : trop de demandes, il faut patienter")
    if r.status_code >= 400:
        raise RuntimeError(f"{modele} → {r.status_code} {r.text[:300]}")
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def demander(systeme, utilisateur):
    ia = etat.config().get("ia", {})
    messages = [{"role": "system", "content": systeme}, {"role": "user", "content": utilisateur}]
    erreurs = []
    fin = time.time() + 480  # jamais plus de 8 min pour une seule demande (sinon la production entière se bloque)
    if os.environ.get("GEMINI_API_KEY"):
        # Chaque modèle Gemini gratuit a son propre quota : quand l'un est épuisé (429), on passe au suivant.
        modeles = ia.get("gemini_modeles", ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash",
                                             "gemini-2.5-flash-lite"])
        for modele in modeles:
            if time.time() > fin:
                break
            for essai in range(2):
                global _dernier
                attente = _INTERVALLE - (time.time() - _dernier)
                if attente > 0:
                    time.sleep(attente)  # offre gratuite : quelques demandes par minute seulement
                try:
                    _dernier = time.time()
                    return _gemini(messages, modele)
                except Exception as e:
                    erreurs.append(f"{modele}: {e}")
                    if "429" in str(e) or "404" in str(e):
                        break  # quota de ce modèle épuisé → modèle suivant tout de suite
                    time.sleep(20 * (essai + 1))
    for modele in (ia.get("modele", "openai/gpt-4.1"), ia.get("modele_secours", "openai/gpt-4.1-mini")):
        for essai in range(3):
            if time.time() > fin + 240:
                break
            try:
                return _github(messages, modele)
            except RuntimeError:
                erreurs.append(f"{modele}: quota atteint")
                break  # quota atteint pour ce modèle → modèle suivant
            except (requests.RequestException, ValueError, KeyError) as e:
                erreurs.append(f"{modele}: {e}")
                time.sleep(10 * (essai + 1))
    erreurs = list(dict.fromkeys(erreurs))  # garder aussi la vraie erreur de Gemini, pas seulement les secours
    raise RuntimeError(" | ".join(erreurs[:3] + erreurs[-2:]) or "aucune IA disponible (clé GEMINI_API_KEY manquante)")


def demander_json(systeme, utilisateur):
    """Réponse attendue en JSON ; tolère un bloc ```json … ```."""
    rep = demander(systeme + "\nRéponds uniquement avec du JSON valide, sans texte autour.", utilisateur)
    m = re.search(r"```(?:json)?\s*(.*?)```", rep, re.S)
    return json.loads(m.group(1) if m else rep)
