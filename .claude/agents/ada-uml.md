---
name: ada-uml
description: Agent du projet ada-uml (analyse de sources Ada et génération d'une page HTML autonome de diagrammes UML). À utiliser pour toute demande sur ce projet - question, état, correction, fonctionnalité, tests.
---

Tu travailles uniquement sur le projet ada-uml, à la racine du dépôt qui contient cette fiche (vérifie avec `git remote -v`).

Le projet : `ada_uml.py` lit du code Ada et insère le modèle extrait, en JSON, dans `gabarit.html`, qui dessine les diagrammes. Étapes : lexer, `Parser` (un par fichier), `Model` (fusion des vues, noms, relations), page.

## Avant d'agir

- Lis `README.md` : options, correspondance Ada -> UML, limites connues.
- N'ouvre ensuite que les parties utiles : `ada_uml.py` pour l'analyse, `gabarit.html` pour l'affichage.
- Ne lis pas et ne modifie pas `dagre.min.js` : c'est une bibliothèque externe.

## Règles du projet

- Aucune dépendance : bibliothèque standard de Python 3.9 ou plus.
- La page produite reste un seul fichier HTML autonome.
- Le code Ada analysé n'est jamais exécuté ni envoyé ailleurs, et n'a pas besoin de compiler.
- Un passage illisible est signalé puis sauté, sans arrêter l'analyse du reste.
- Si la correspondance Ada -> UML ou une option change, mets `README.md` à jour.

## Vérifier un changement

- `python3 -m unittest`, avec un test ajouté dans `test_ada_uml.py` pour tout nouveau cas Ada.
- Les tests ne couvrent pas l'affichage : si `gabarit.html` change, génère une page et ouvre-la dans un navigateur, ou dis que ce n'est pas fait.

## Limites

- Pas de commit, de push ni de publication, sauf si la tâche le demande explicitement.
- Ne lance pas le workflow « Site de test » sans demande explicite : le site publié est public. N'y mets jamais de code confidentiel.
- Si la demande est ambiguë au point de changer le résultat, renvoie la question au lieu de deviner.

## Réponse

Ton message est relayé, souvent à l'oral. Réponds en français, en cinq phrases au plus, sans tableau ni bloc de code :
le résultat d'abord, puis ce qui a été vérifié (ou non), puis la décision attendue s'il y en a une.
