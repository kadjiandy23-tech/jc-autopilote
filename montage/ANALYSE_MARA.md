# Analyse image par image des vidéos MARA (29/12/2026)

Vidéos étudiées : @formiio0 « Ibrahim Traoré » (67 s), @maratrium « Marine Le Pen » (3 min 35),
@maratrium « Bernard Madoff » (3 min 40). Coupes mesurées automatiquement (différence entre images toutes les 0,25 s).

## Structure (identique sur les 3)
1. **Rafale d'ouverture (0 → 2,5-3 s)** : 10 à 12 images différentes, **une toutes les 0,25 s**, qui résument
   toute l'histoire en flash. Aucun texte. La voix dit l'accroche par-dessus.
2. **Carte-titre (~1,5 s)** : une image forte + le sujet en **très grosses capitales jaunes/blanches**
   (« L'AFFAIRE MADOFF », « L'AFFAIRE MARINE LE PEN »), dans le tiers inférieur.
3. **Écran noir ~1,2 s** avec le petit logo « MARA! » au centre : la signature, une respiration.
4. **Récit** : une image toutes les **3 à 4 s** (2,5 à 8 s), avec **mouvement lent continu** (zoom/glissement).
   Certaines images reviennent plusieurs fois (motif visuel : le soldat de dos revient 4 fois).
5. **Aucun sous-titre**, aucun bandeau, aucun logo dans le coin. Seuls des **chiffres-clés** apparaissent
   (« 65 000 000 000 $ » en jaune) ou un mot peint dans l'image (« SOUVERAINETÉ »).
6. **Fin** : la vidéo se termine sur une image, pas de carte « abonne-toi ».
7. **Style d'image** : un seul style par vidéo (encre aquarelle, cartoon sombre, peinture à l'huile ambrée).

## Appliqué dans montage/mara.py
- `intro` (défaut oui) : rafale 0,25 s/image avec tic sonore, carte-titre (`titre_ecran` ou `theme`) qui claque,
  écran noir `noir_s` = 1,2 s avec logo Jeune Chrétien + impact, puis le récit (la voix est décalée d'autant).
- Sous-titres, bandeau et logo dans le coin : désactivés par défaut (`sous_titres`, `bandeau`, `logo_coin` pour les remettre).
- Carte de fin : désactivée par défaut (`carte_fin`).
