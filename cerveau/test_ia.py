"""Teste chaque IA une par une et affiche lesquelles répondent (Actions > « Test du cerveau IA »)."""
import os
import time

import llm

msg = [{"role": "user", "content": 'Réponds en JSON : {"ok": true, "phrase": "<une phrase sur Jésus>"}'}]
if os.environ.get("GITHUB_TOKEN"):
    for m in ["openai/gpt-4.1", "openai/gpt-4o-mini", "meta/Llama-3.3-70B-Instruct"]:
        try:
            print("OK  GitHub", m, llm._github(msg, m)[:80])
        except Exception as e:
            print("NON GitHub", m, str(e)[:250])
import requests
for url, m in [("https://models.inference.ai.azure.com/chat/completions", "gpt-4o-mini"),
               ("https://models.inference.ai.azure.com/chat/completions", "gpt-4.1"),
               ("https://models.github.ai/inference/chat/completions?api-version=2024-05-01-preview", "openai/gpt-4o-mini"),
               ("https://models.github.ai/orgs/kadjiandy23-tech/inference/chat/completions", "openai/gpt-4o-mini")]:
    try:
        r = requests.post(url, headers={"Authorization": f"Bearer {os.environ.get('GITHUB_TOKEN','')}", "Content-Type": "application/json",
                                        "Accept": "application/json"},
                          json={"model": m, "messages": msg}, timeout=60)
        print("URL", r.status_code, r.headers.get("content-type"), url, m, r.text[:150].replace("\n", " "))
    except Exception as e:
        print("URL erreur", url, e)
print("Gemini :", "clé présente" if os.environ.get("GEMINI_API_KEY") else "pas de clé")
for nom_cle, base, modeles in llm.OUVERTS:
    cle = os.environ.get(nom_cle, "").strip()
    if not cle:
        print(f"{nom_cle} : pas de clé (fournisseur inactif)")
        continue
    modeles = llm.modeles_disponibles(base, cle, modeles)
    print(nom_cle, 'modèles :', modeles)
    for m in modeles:
        try:
            print("OK ", m, llm.lire_json(llm._ouvert(msg, base, cle, m, True)))
        except Exception as e:
            print("NON", m, str(e)[:150])
t = time.time()
try:
    print("OK  IA locale", llm.MODELE_LOCAL, llm.lire_json(llm._local(msg, True)), f"({time.time() - t:.0f} s)")
except Exception as e:
    print("NON IA locale", e)

# Vrai travail : choisir des passages dans une prédication entière, avec l'IA locale seule (mesure du temps).
if os.environ.get("TEST_LONG"):
    import json
    import experiences
    import selection
    vid = "4T9_c-EDgek"
    mots = json.loads((selection.etat.DONNEES / "transcriptions" / f"{vid}.json").read_text(encoding="utf-8"))
    mode = os.environ["TEST_LONG"]
    if mode != "groq":
        llm.OUVERTS = []
    if mode != "local":
        os.environ.pop("CI", None)
    if mode != "github":
        os.environ.pop("GITHUB_TOKEN", None)
    os.environ.pop("GEMINI_API_KEY", None)
    t = time.time()
    try:
        props = selection.proposer(vid, mots, [], {}, experiences.plan(2))
        print(f"OK  {llm.dernier_modele}, travail réel : {len(props)} extrait(s) en {time.time() - t:.0f} s")
        for p in props:
            print("   ", p.get("titre"), p.get("segments"))
    except Exception as e:
        print(f"NON IA locale, travail réel ({time.time() - t:.0f} s) :", e)
