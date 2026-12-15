"""Le cerveau IA, en version gratuite.

1er choix : Google Gemini (offre gratuite, clé GEMINI_API_KEY dans les secrets GitHub).
Secours : GitHub Models (plusieurs familles de modèles), puis un second tour après une minute.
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
    """Plusieurs méthodes en cascade : si l'une échoue, on passe à la suivante, sans jamais bloquer.
    1) les modèles Gemini gratuits (chacun a son propre quota) ;
    2) GitHub Models : plusieurs familles de modèles (OpenAI, Meta, Mistral…), chacune avec son quota ;
    3) si tout est saturé, on attend un peu et on refait UN tour complet (les quotas « par minute » se libèrent).
    Durée maximale : ~10 min par demande, pour ne jamais bloquer toute la production."""
    ia = etat.config().get("ia", {})
    messages = [{"role": "system", "content": systeme}, {"role": "user", "content": utilisateur}]
    erreurs = []
    fin = time.time() + 600
    geminis = ia.get("gemini_modeles", ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash",
                                         "gemini-2.5-flash-lite", "gemini-2.0-flash"])
    githubs = ia.get("modeles_secours_liste", [ia.get("modele", "openai/gpt-4.1"), ia.get("modele_secours", "openai/gpt-4.1-mini"),
                      "openai/gpt-4o-mini", "openai/gpt-4o", "meta/Llama-3.3-70B-Instruct",
                      "mistral-ai/mistral-small-2503", "microsoft/Phi-4"])
    global _dernier
    for tour in range(2):
        if os.environ.get("GEMINI_API_KEY"):
            for modele in geminis:
                if time.time() > fin:
                    break
                attente = _INTERVALLE - (time.time() - _dernier)
                if attente > 0:
                    time.sleep(attente)  # offre gratuite : quelques demandes par minute seulement
                try:
                    _dernier = time.time()
                    return _gemini(messages, modele)
                except Exception as e:
                    erreurs.append(f"{modele}: {str(e)[:120]}")
        if os.environ.get("GITHUB_TOKEN"):
            for modele in githubs:
                if time.time() > fin:
                    break
                try:
                    return _github(messages, modele)
                except Exception as e:
                    erreurs.append(f"{modele}: {str(e)[:120]}")
        if time.time() + 75 > fin:
            break
        time.sleep(60)  # tout est saturé : on laisse passer la minute de quota, puis dernier tour
    erreurs = list(dict.fromkeys(erreurs))
    raise RuntimeError(" | ".join(erreurs[:2] + erreurs[-2:]) or "aucune IA disponible (clés manquantes)")


def demander_json(systeme, utilisateur):
    """Réponse attendue en JSON ; tolère un bloc ```json … ```."""
    rep = demander(systeme + "\nRéponds uniquement avec du JSON valide, sans texte autour.", utilisateur)
    m = re.search(r"```(?:json)?\s*(.*?)```", rep, re.S)
    return json.loads(m.group(1) if m else rep)
