"""Le cerveau IA, en version gratuite et sans limite.

Ordre (si une méthode échoue ou est saturée, on passe à la suivante, sans jamais s'arrêter) :
1) Google Gemini (offre gratuite, secret GEMINI_API_KEY) ;
2) GitHub Models (OpenAI, Meta Llama, Mistral, Microsoft Phi), inclus avec GitHub ;
3) IA open source gratuites en ligne, activées dès que leur clé est ajoutée dans les secrets GitHub :
   GROQ_API_KEY, CEREBRAS_API_KEY, MISTRAL_API_KEY, OPENROUTER_API_KEY, NVIDIA_API_KEY ;
4) en dernier recours, une IA open source (Qwen 2.5) qui tourne SUR la machine GitHub elle-même (Ollama) :
   aucune clé, aucun quota, aucune limite — plus lente, mais elle répond toujours.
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
    if taille(messages) > 7500:  # offre gratuite GitHub Models : ~8 000 jetons maximum par demande
        raise RuntimeError(f"demande trop longue pour GitHub Models ({taille(messages)} jetons)")
    r = requests.post("https://models.github.ai/inference/chat/completions",
                      headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                               "Content-Type": "application/json"},
                      json={"model": modele, "messages": messages, "temperature": 0.3}, timeout=120)
    if r.status_code == 429:
        raise RuntimeError("quota")
    if r.status_code >= 400:
        raise requests.RequestException(f"GitHub Models {modele} → {r.status_code} {r.text[:300]}")
    try:
        return r.json()["choices"][0]["message"]["content"]
    except ValueError:
        _BLOQUES.add("github")  # service hors d'usage (répond « OK » depuis déc. 2026) : on ne le réessaie plus
        raise RuntimeError(f"GitHub Models {modele} : réponse non JSON ({r.status_code} {r.headers.get('content-type')} "
                           f"{r.text[:120]!r})")


# Fournisseurs « compatibles OpenAI » d'IA open source (Llama, Qwen, DeepSeek, Mistral, GPT-OSS), offres gratuites.
# Un fournisseur n'est utilisé que si sa clé existe ; un modèle retiré par le fournisseur est simplement sauté.
OUVERTS = [
    ("GROQ_API_KEY", "https://api.groq.com/openai/v1",
     ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "moonshotai/kimi-k2-instruct", "qwen/qwen3-32b"]),
    ("CEREBRAS_API_KEY", "https://api.cerebras.ai/v1",
     ["llama-3.3-70b", "qwen-3-235b-a22b-instruct-2507", "gpt-oss-120b"]),
    ("MISTRAL_API_KEY", "https://api.mistral.ai/v1",
     ["mistral-small-latest", "open-mistral-nemo", "mistral-medium-latest"]),
    ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1",
     ["meta-llama/llama-3.3-70b-instruct:free", "deepseek/deepseek-chat-v3-0324:free", "qwen/qwen3-235b-a22b:free"]),
    ("NVIDIA_API_KEY", "https://integrate.api.nvidia.com/v1",
     ["meta/llama-3.3-70b-instruct", "qwen/qwen2.5-coder-32b-instruct", "mistralai/mistral-small-24b-instruct"]),
]
LOCAL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODELE_LOCAL = os.environ.get("OLLAMA_MODELE", "qwen2.5:7b")


# Offres gratuites à petite fenêtre (jetons par minute) : on n'y envoie pas une demande trop grosse pour elles.
LIMITES = {"https://api.groq.com/openai/v1": 7000}
_DISPO = {}
_BLOQUES = set()
# Disjoncteur (15/12) : un modèle saturé (429/503/délai dépassé) est mis en pause au lieu d'être réessayé à
# chaque demande — c'est ce qui faisait durer le cerveau 45 min. Quota du jour épuisé → pause de 3 h.
_PAUSE = {}
STATS = {}


# Mémoire de santé des IA (15/12) : chaque réussite / échec / durée est retenu d'une fabrication à l'autre
# (donnees/ia_sante.json). Les IA sont essayées de la plus fiable et rapide à la moins bonne, et une IA qui
# échoue sans arrêt est mise « sur le banc » 6 h. Le cerveau n'attend donc plus jamais derrière une IA lente.
SANTE = etat.lire("ia_sante.json", {})


def _note(modele):
    h = SANTE.get(modele)
    if not h:
        return 0.5  # inconnue : on lui laisse sa chance, au milieu du classement
    essais = h.get("ok", 0) + h.get("ko", 0)
    reussite = (h.get("ok", 0) + 1) / (essais + 2)
    lenteur = min(1.0, h.get("temps", 30) / 300)  # 5 min ou plus = très lent
    return reussite - 0.5 * lenteur


def _sur_le_banc(modele):
    h = SANTE.get(modele) or {}
    return h.get("ko_suite", 0) >= 3 and time.time() - h.get("dernier_ko", 0) < 6 * 3600


def classer(modeles):
    return sorted(modeles, key=lambda m: -_note(m))


def _retenir(modele, ok, duree=None):
    h = SANTE.setdefault(modele, {"ok": 0, "ko": 0, "temps": 30, "ko_suite": 0})
    if ok:
        h["ok"] = h.get("ok", 0) * 0.9 + 1  # mémoire qui s'efface doucement : les IA changent vite
        h["ko"] = h.get("ko", 0) * 0.9
        h["temps"] = round(0.7 * h.get("temps", duree) + 0.3 * duree, 1)
        h["ko_suite"] = 0
    else:
        h["ko"] = h.get("ko", 0) * 0.9 + 1
        h["ok"] = h.get("ok", 0) * 0.9
        h["ko_suite"] = h.get("ko_suite", 0) + 1
        h["dernier_ko"] = time.time()


def sauver_sante():
    try:
        etat.ecrire("ia_sante.json", SANTE)
    except Exception as e:
        print("Santé des IA non enregistrée :", e)


def _en_pause(modele):
    return _PAUSE.get(modele, 0) > time.time() or _sur_le_banc(modele)


def _echec(modele, e):
    t = str(e)
    if "trop longue" not in t:  # « trop longue » n'est pas la faute de l'IA
        _retenir(modele, False)
    if "404" in t or "not found" in t.lower():
        _PAUSE[modele] = time.time() + 24 * 3600  # modèle retiré par le fournisseur
        return
    if "réponse vide" in t:
        _PAUSE[modele] = time.time() + 300
        return
    if any(k in t for k in ("429", "quota", "503", "502", "504", "Timeout", "timed out", "overloaded")):
        # Quota PAR MINUTE (cas le plus fréquent, Groq/OpenRouter) : il se libère en ~1 min → courte pause.
        # Une pause de 10 min (version du matin) mettait Groq hors jeu toute la fabrication : c'était l'erreur.
        jour = "PerDay" in t or "per day" in t.lower() or "per-day" in t.lower() or "free-models-per-day" in t
        _PAUSE[modele] = time.time() + (3 * 3600 if jour else 70)


def _succes(modele, debut):
    d = time.time() - debut
    n, total = STATS.get(modele, (0, 0.0))
    STATS[modele] = (n + 1, total + d)
    _retenir(modele, True, d)
    print(f"IA : {modele} a répondu en {d:.0f} s")


def resume_stats():
    return ", ".join(f"{m} ×{n} ({t / n:.0f} s)" for m, (n, t) in sorted(STATS.items(), key=lambda x: -x[1][0])) or "aucune"
EXCLUS = ("whisper", "tts", "guard", "embed", "moderation", "vision", "audio", "ocr", "playai", "compound", "orpheus",
          "omni", "nano", "reasoning")  # 15/12 : nemotron-nano-omni-reasoning = 4 à 8 min par réponse, illisible


def modeles_disponibles(base, cle, preferes):
    """Les modèles changent souvent de nom : on demande au fournisseur sa liste, on garde nos préférés qui
    existent encore, puis on complète avec ses autres grands modèles de texte (découverte automatique)."""
    if base not in _DISPO:
        try:
            r = requests.get(f"{base}/models", headers={"Authorization": f"Bearer {cle}"}, timeout=30)
            ids = [m["id"] for m in r.json().get("data", [])] if r.ok else []
        except Exception:
            ids = []
        if "openrouter" in base:  # OpenRouter vend aussi des modèles payants : on ne garde QUE les gratuits (« :free »)
            ids = [m for m in ids if m.endswith(":free")]
            preferes = [m for m in preferes if m.endswith(":free")]
        if not ids:
            _DISPO[base] = list(preferes)
        else:
            gardes = [m for m in preferes if m in ids]
            autres = [m for m in ids if m not in gardes and not any(x in m.lower() for x in EXCLUS)]
            def milliards(m):
                return max([float(n) for n in re.findall(r"(\d+(?:\.\d+)?)b", m.lower())] or [0])
            # Qualité : jamais de petit modèle (< 20 milliards de paramètres) pour choisir nos passages.
            autres = [m for m in autres if milliards(m) == 0 or milliards(m) >= 20]
            autres.sort(key=lambda m: -milliards(m))
            _DISPO[base] = gardes + autres[:4]
    return _DISPO[base]


def taille(messages):
    return sum(len(m["content"]) for m in messages) // 3  # estimation prudente en jetons (français)


def _ouvert(messages, base, cle, modele, json_attendu=False):
    limite = LIMITES.get(base)
    if limite and taille(messages) + 1500 > limite:
        raise RuntimeError(f"demande trop longue pour {modele} ({taille(messages)} jetons)")
    sortie = min(8192, limite - taille(messages)) if limite else 8192
    extras = {}
    if "groq" in base and "gpt-oss" in modele:
        extras = {"reasoning_effort": "low", "include_reasoning": False}  # sinon la réflexion mange la réponse
    elif "groq" in base and "qwen" in modele:
        extras = {"reasoning_format": "hidden"}
    r = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {cle}", "Content-Type": "application/json"},
                      json={"model": modele, "messages": messages, "temperature": 0.3, "max_tokens": sortie, **extras,
                            **({"response_format": {"type": "json_object"}} if json_attendu else {})}, timeout=120)
    if r.status_code == 400 and extras:  # paramètre refusé par ce modèle : on redemande sans
        r = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {cle}", "Content-Type": "application/json"},
                          json={"model": modele, "messages": messages, "temperature": 0.3, "max_tokens": sortie,
                                **({"response_format": {"type": "json_object"}} if json_attendu else {})}, timeout=120)
    if r.status_code == 400 and json_attendu:  # certains modèles refusent le mode JSON : on redemande sans
        return _ouvert(messages, base, cle, modele, False)
    if r.status_code in (401, 402, 403):  # clé refusée ou abonnement requis : tout le fournisseur est sauté
        _BLOQUES.add(base)
    if r.status_code >= 400:
        raise RuntimeError(f"{modele} → {r.status_code} {r.text[:200]}")
    texte = (r.json()["choices"][0]["message"].get("content") or "").strip()
    if not texte:
        raise RuntimeError(f"{modele} : réponse vide (réponse coupée)")
    return texte


def _local(messages, json_attendu=False):
    """IA open source sur la machine elle-même (Ollama). Démarrée en arrière-plan par le workflow."""
    for _ in range(60):  # le téléchargement du modèle peut être en train de finir
        try:
            noms = [m["name"] for m in requests.get(f"{LOCAL}/api/tags", timeout=5).json().get("models", [])]
            if any(n.startswith(MODELE_LOCAL) for n in noms):
                break
        except requests.RequestException:
            pass
        time.sleep(10)
    else:
        raise RuntimeError("IA locale pas disponible (Ollama non démarré)")
    r = requests.post(f"{LOCAL}/api/chat", json={"model": MODELE_LOCAL, "messages": messages, "stream": False,
                                                 **({"format": "json"} if json_attendu else {}),
                                                 "options": {"temperature": 0.3, "num_ctx": 32768}}, timeout=1800)
    r.raise_for_status()
    return r.json()["message"]["content"]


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


def demander(systeme, utilisateur, sauter=(), json_attendu=False):  # noqa: C901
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
    geminis = classer([m for m in geminis if m not in sauter] or geminis)
    githubs = [m for m in githubs if m not in sauter] or githubs
    for tour in range(2):
        if os.environ.get("GEMINI_API_KEY"):
            for modele in geminis:
                if time.time() > fin:
                    break
                if _en_pause(modele):
                    continue
                attente = _INTERVALLE - (time.time() - _dernier)
                if attente > 0:
                    time.sleep(attente)  # offre gratuite : quelques demandes par minute seulement
                try:
                    _dernier = debut = time.time()
                    rep = _gemini(messages, modele, json_attendu)
                    dernier_modele = modele
                    _succes(modele, debut)
                    return rep
                except Exception as e:
                    _echec(modele, e)
                    erreurs.append(f"{modele}: {str(e)[:120]}")
        if os.environ.get("GITHUB_TOKEN") and "github" not in _BLOQUES:
            for modele in githubs:
                if time.time() > fin or "github" in _BLOQUES:
                    break
                try:
                    rep = _github(messages, modele)
                    dernier_modele = modele
                    return rep
                except Exception as e:
                    erreurs.append(f"{modele}: {str(e)[:120]}")
        for nom_cle, base, modeles in OUVERTS:
            cle = os.environ.get(nom_cle, "").strip()
            for modele in classer(modeles_disponibles(base, cle, modeles)) if cle else []:
                if time.time() > fin or modele in sauter or base in _BLOQUES or _en_pause(modele):
                    continue
                try:
                    debut = time.time()
                    rep = _ouvert(messages, base, cle, modele, json_attendu)
                    dernier_modele = modele
                    _succes(modele, debut)
                    return rep
                except Exception as e:
                    _echec(modele, e)
                    erreurs.append(f"{modele}: {str(e)[:120]}")
        if time.time() + 75 > fin:
            break
        time.sleep(60)  # tout est saturé : on laisse passer la minute de quota, puis dernier tour
    # Dernier recours, sans limite : l'IA open source installée sur la machine GitHub.
    # (seulement pour une demande courte : sur une prédication entière, elle met 15 min sans résultat)
    if "local" not in sauter and os.environ.get("CI") and taille(messages) < 6000:
        try:
            rep = _local(messages, json_attendu)
            dernier_modele = "local"
            return rep
        except Exception as e:
            erreurs.append(f"IA locale: {str(e)[:120]}")
    erreurs = list(dict.fromkeys(erreurs))
    familles = {}
    for e in erreurs:  # une erreur par fournisseur, pour que le journal dise vraiment ce qui bloque
        familles.setdefault(e.split("/")[0].split("-")[0].split(":")[0], e)
    raise RuntimeError(" | ".join(familles.values()) or "aucune IA disponible (clés manquantes)")


def lire_json(rep):
    """Lit une réponse JSON en tolérant les défauts courants : bloc ```json```, texte autour, virgule finale."""
    rep = re.sub(r"<think>.*?</think>", "", rep or "", flags=re.S)  # modèles qui écrivent leur réflexion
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


def demander_json(systeme, utilisateur, essais=6):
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
                _retenir(dernier_modele, False)  # une réponse inutilisable compte comme un échec
            if dernier_modele:
                sauter.append(dernier_modele)
    raise RuntimeError("réponses illisibles : " + " | ".join(erreurs))
