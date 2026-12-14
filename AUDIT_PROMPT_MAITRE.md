# Audit du prompt maître — ce qui existe / ce qui manque (14/12/2026)

Légende : ✅ fait et testé · 🟡 partiel · ❌ pas fait · ⛔ écarté volontairement (raison donnée)

## Déjà en place (on n'y touche plus, on l'améliore seulement)

| Département du prompt | État | Où |
|---|---|---|
| Collecte des données FB + IG (vues, temps moyen regardé, likes, commentaires, partages IG) | ✅ chaque soir | tâche cloud Metricool → `donnees/stats_metricool.json` |
| Analyse par sujet / accroche / durée / légende / format / heure | ✅ | `cerveau/analyse.py`, `STRATEGIE.md` §0 |
| Laboratoire A/B (plusieurs stratégies en parallèle, pas de gagnant sans assez de données) | ✅ | `cerveau/experiences.py` (minimum 3 essais, abandon après 8) |
| Mémoire opérationnelle (leçons, gagnants, erreurs) | ✅ | `donnees/lecons.json`, `experiences.json`, journal |
| Choix des moments forts + accroche (phrase-choc mesurée à l'intensité de la voix) | ✅ depuis le 14/12 | `cerveau/selection.py` |
| Transcription mot à mot, sous-titres corrigés, relecture IA | ✅ | `sources.py`, `selection.py` |
| Montage (cadre rouge ou plein écran, sous-titres animés, sons d'impact, logo final) | ✅ | `moteur/extrait_avatar.py` |
| Contrôle qualité avant export (image = son, durée, taille, nudité) | ✅ | `cerveau/montage.py` |
| Publication FB + IG + premier commentaire de la Page | ✅ | Make (5 modules) |
| Partage dans les groupes (5 agents × 2 groupes, espacés) | ✅ créé le 14/12 | tâches programmées du PC |
| Sources : YouTube + Page Facebook officielle de Sanogo | ✅ | `sources.py`, `donnees/sources_facebook.json` |
| Règles éthiques (versets vérifiés, pas de délivrance/prophétie, pas d'appât) | ✅ | `CHARTE_CONTENUS.md`, prompts |
| Modes d'autonomie (observation / pause) | 🟡 interrupteur `pause` | `donnees/config.json` |

## Manque — à faire, dans cet ordre de priorité

1. **Réponses aux commentaires** (lire, classer question / prière / témoignage / critique, répondre avec chaleur ;
   sujets sensibles → laissés de côté et signalés). Faisable via Make (« Lister les commentaires » + « Créer un
   commentaire ») ou via un agent Chrome du PC.
2. **Note de prévision avant production + journal des décisions** : pour chaque extrait, l'IA donne un score
   (force de l'accroche, potentiel de partage, de rétention…) avec un niveau de confiance et explique son choix ;
   48 h après, on compare la prévision au résultat réel et on corrige le modèle.
3. **Montage plus vivant** : zooms sur les phrases fortes, ruptures visuelles toutes les 3-5 s, suppression des
   silences et des « euh », couleur corrigée. Chaque effet a une fonction (pas de décoration).
4. **Couverture / miniature** choisie (image la plus expressive + texte) au lieu de la première image.
5. **Séries et rendez-vous** (ex. « La question du lundi », « Parole forte du vendredi ») pour fidéliser.
6. **Veille tendances** : sujets qui montent dans la niche chrétienne francophone, questions récurrentes des
   commentaires → idées de vidéos (avec date, source, fraîcheur).
7. **Tableau de bord clair** (vue générale, classement des vidéos, courbes, expériences, calendrier, rapports).
8. **Rapports quotidien / hebdo / mensuel** avec graphiques (aujourd'hui : rapport texte du dimanche).

## Écarté volontairement

- ⛔ **TikTok** : abandonné par décision du responsable le 14/12/2026 (« je ne veux pas me fatiguer pour ça »).
- ⛔ **Next.js + Supabase + base PostgreSQL** pour l'instant : le système actuel (GitHub + fichiers JSON + Make +
  Metricool) coûte 0 € et fonctionne ; une base de données n'apporte rien tant qu'on a moins de quelques milliers
  de vidéos. À réévaluer si le tableau de bord le demande.
- ⛔ **Rétention seconde par seconde, portée non-abonnés, abonnés gagnés par vidéo** : ni Metricool ni Make ne
  les fournissent sans l'API Meta officielle (compte développeur Meta bloqué : SMS jamais reçu). On ne les
  invente pas.
