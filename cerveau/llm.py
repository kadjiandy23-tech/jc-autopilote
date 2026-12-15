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
dernier_modele = None  # le modèle qui a donné la dernière réponse (pour en changer si elle est illisible)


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


def _gemini(messages, modele=None, json_attendu=False):
    cle = os.environ.get("GEMINI_API_KEY")
    if not cle:
        raise RuntimeError("pas de clé Gemini")
    texte = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
    modele = modele or etat.config().get("ia", {}).get("gemini_modele", "gemini-flash-latest")
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{modele}:generateContent",
                      params={"key": cle}, json={"contents": [{"parts": [{"text": texte}]}],
                                                 "generationConfig": {"temperature": 0.3, "maxOutputTokens": 16384,
                                                                      **({"responseMimeType": "application/json"} if json_attendu else {})}},
                      timeout=120)
    if r.status_code == 429:
        raise RuntimeError("Gemini 429 : trop de demandes, il faut patienter")
    if r.status_code >= 400:
        raise RuntimeError(f"{modele} → {r.status_code} {r.text[:300]}")
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def demander(systeme, utilisateur, sauter=(), json_attendu=False):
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
    global _dernier, dernier_modele
    geminis = [m for m in geminis if m not in sauter] or geminis
    githubs = [m for m in githubs if m not in sauter] or githubs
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
                    rep = _gemini(messages, modele, json_attendu)
                    dernier_modele = modele
                    return rep
                except Exception as e:
                    erreurs.append(f"{modele}: {str(e)[:120]}")
        if os.environ.get("GITHUB_TOKEN"):
            for modele in githubs:
                if time.time() > fin:
                    break
                try:
                    rep = _github(messages, modele)
                    dernier_modele = modele
                    return rep
                except Exception as e:
                    erreurs.append(f"{modele}: {str(e)[:120]}")
        if time.time() + 75 > fin:
            break
        time.sleep(60)  # tout est saturé : on laisse passer la minute de quota, puis dernier tour
    erreurs = list(dict.fromkeys(erreurs))
    raise RuntimeError(" | ".join(erreurs[:2] + erreurs[-2:]) or "aucune IA disponible (clés manquantes)")


def lire_json(rep):
    """Lit une réponse JSON en tolérant les défauts courants : bloc ```json```, texte autour, virgule finale."""
    m = re.search(r"```(?:json)?\s*(.*?)```", rep or "", re.S)
    texte = (m.group(1) if m else rep or "").strip()
    try:
        return json.loads(texte)
    except ValueError:
        pass
    debut = min([i for i in (texte.find("{"), texte.find("[")) if i >= 0] or [0])
    fin = max(texte.rfind("}"), texte.rfind("]"))
    texte = re.sub(r",\s*([}\]])", r"\1", texte[debut:fin + 1])
    return json.loads(texte)


def demander_json(systeme, utilisateur, essais=4):
    """Réponse attendue en JSON. Si la réponse est vide, coupée ou mal formée, on redemande à un AUTRE modèle
    (jusqu'à 4 fois) au lieu d'abandonner : une réponse illisible n'arrête plus jamais le travail."""
    sauter, erreurs = [], []
    for _ in range(essais):
        rep = demander(systeme + "\nRéponds uniquement avec du JSON valide et complet, sans texte autour.",
                       utilisateur, sauter=sauter, json_attendu=True)
        try:
            return lire_json(rep)
        except ValueError as e:
            erreurs.append(f"{dernier_modele}: {str(e)[:80]}")
            print(f"Réponse illisible de {dernier_modele} ({str(e)[:80]}) → autre modèle", flush=True)
            if dernier_modele:
                sauter.append(dernier_modele)
    raise RuntimeError("réponses illisibles : " + " | ".join(erreurs))
