# Jeune Chrétien — Autopilote

Le community manager automatique de la Page **Jeune Chrétien** (Facebook + Instagram ; TikTok plus tard).
Tout tourne gratuitement : **GitHub Actions** fait le travail, **Render** affiche le site.

## Ce que fait le système, chaque jour, sans intervention

| Agent | Quand | Rôle |
|---|---|---|
| `sources` | 1×/jour | récupère les nouvelles prédications (liste dans `donnees/config.json`) |
| `transcription` | après sources | transcrit mot à mot (faster-whisper) → `donnees/transcriptions/` |
| `selection` (cerveau IA) | 1×/jour | choisit les passages (sens complet, Jésus au centre, charte), écrit la fiche : accroche, coupes, corrections des sous-titres, légende, hashtags |
| `controle` | avant montage | refuse une fiche dont une correction ne s'applique pas ou qui sort de la charte |
| `montage` | 1×/jour | monte la vidéo (cadre rouge, avatar, sous-titres) ; vérifie durée image = durée son ; met la vidéo en ligne (release GitHub) |
| `publication` | toutes les heures | publie aux créneaux 08h, 12h, 16h, 20h (heure d'Abidjan) sur Facebook (Reel + playlist) et Instagram (Reel) |
| `analyse` | 1×/jour | lit les statistiques Meta, classe ce qui marche, met à jour `donnees/lecons.json` ; le cerveau en tient compte le lendemain |
| `partage` | après chaque publication | prépare le **kit de partage groupes** (messages différents + lien) affiché sur le site |
| `rapport` | dimanche | rapport hebdomadaire (actions, résultats, abonnés, gagnants, décisions) |

## Le site (tableau de bord)

- **Connecter Facebook / Instagram** (bouton officiel Meta, aucun mot de passe stocké).
- Calendrier des publications, vidéos prêtes (aperçu), statistiques, leçons apprises.
- Kit de partage du jour.
- Bouton **Pause** (arrête toutes les publications immédiatement) et alertes en cas d'échec.

## Ce qui n'est pas automatisé, et pourquoi

- **Partage dans les groupes** : Meta a fermé l'accès automatique aux groupes (2024). Un robot qui se ferait
  passer pour l'utilisateur viole les règles de Facebook et conduit au blocage du compte qui gère la Page.
  Le site prépare donc le kit ; le partage reste un geste humain.
- **TikTok** : nécessite la validation de l'application par TikTok (avant validation, publication en privé seulement).

## Organisation des dossiers

```
moteur/      montage vidéo (Python + FFmpeg), polices et habillage inclus
cerveau/     les agents ci-dessus + accès Meta (Graph API) + IA (GitHub Models)
donnees/     configuration, file d'attente, calendrier, statistiques, leçons, charte
contenus/    fiches des vidéos (une par Reel)
site/        tableau de bord + connexion des comptes (Render)
.github/     les tâches automatiques (GitHub Actions)
```

Les vidéos sources et les montages (`sources_externes/`, `sorties/`) ne sont jamais mis dans le dépôt.
