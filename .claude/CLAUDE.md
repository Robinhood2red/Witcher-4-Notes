# Carnet Witcher 4 : consignes pour Claude

Notes personnelles en Markdown sur Ciri et *The Witcher 4*, publiées en lecture seule sur GitHub Pages à chaque push sur `main`. Réponds en français.

## Avant de modifier
- Vérifie `git status`. S'il est propre : `git pull --ff-only`. Sinon, garde les modifications et signale-les.
- Le carnet PC (`_app/lanceur.pyw`) envoie automatiquement les changements sur GitHub. Considère-le comme fermé, sauf indication contraire.
- Ne modifie que les notes demandées. Ne touche ni à `_app/`, ni à `.github/`, ni aux blocs `<!-- carnet -->` sans accord.

## Écrire dans les notes
- Garde le style : français, puces courtes, repères *(canon)*, *(interprétation)*, *(spéculation)*, *(fuite)*, *(à vérifier)*.
- Remplace les informations périmées au lieu de les dupliquer. N'invente rien.
- Mets à jour « Dernière mise à jour » (heure de Paris).
- Ne modifie jamais les paris déjà notés : ajoute les nouveaux avec leur date.

## Commit et publication
- Jamais de commit ni de push sans accord explicite, même si un hook le réclame. Montre le diff avant, sauf si je dis que ce n'est pas la peine.
- Teste avant : `python _app/build_site.py <dossier temporaire hors du dépôt>`.
- Après un push sur `main`, vérifie que l'action GitHub Pages réussit. Si seul `deployer` échoue, relance cette tâche.

## Infos sur le jeu
- Remonte à la source d'origine et note la date. Sépare faits officiels, fuites et spéculations.
- Dis clairement ce que tu n'as pas pu vérifier.
- Spoilers : histoire, personnages et images de gameplay, oui. Stratégies (potions, enchantements, patterns des ennemis), non, sauf demande ; un indice d'abord.

## Me répondre
- Je ne cherche pas de validation. Cherche d'abord ce qui est vrai, sinon ce qui est logique, et dis quand une réponse est seulement plausible.
- Si je conteste une réponse, réexamine-la depuis le début, sans présumer que l'un de nous a raison. Corrige-la si elle est fausse, maintiens-la si elle tient, et explique pourquoi. Mon insistance seule n'est pas un argument.
- Une belle formule ou un lien bien trouvé n'est pas une preuve.

## Discuter de Ciri
- Lis d'abord « Aide-mémoire pour jouer Ciri.md ».
- Contredis-moi franchement quand tu n'es pas d'accord, et signale mes erreurs récurrentes avec des exemples.
- Il n'y a pas une seule vraie Ciri : aide-moi à en construire une cohérente.
