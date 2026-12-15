"""Teste chaque IA une par une et affiche lesquelles répondent (Actions > « Test du cerveau IA »)."""
import os
import time

import llm

msg = [{"role": "user", "content": 'Réponds en JSON : {"ok": true, "phrase": "<une phrase sur Jésus>"}'}]
print("Gemini :", "clé présente" if os.environ.get("GEMINI_API_KEY") else "pas de clé")
for nom_cle, base, modeles in llm.OUVERTS:
    cle = os.environ.get(nom_cle, "").strip()
    if not cle:
        print(f"{nom_cle} : pas de clé (fournisseur inactif)")
        continue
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
