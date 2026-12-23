# ada-uml

Analyse des sources Ada et produit une page HTML autonome de diagrammes UML.
Python 3.9 ou plus suffit ; le code Ada n'est ni compilé ni envoyé ailleurs.

    git clone https://github.com/Hipzs/ada-uml && cd ada-uml
    python3 ada_uml.py chemin/vers/le/code -o uml.html --titre "Mon projet"

Relancer la même commande après une modification du code met la page à jour.

| Option | Effet |
|---|---|
| `--exclure MOTIF` | ignore un dossier ou un motif de fichiers (répétable) |
| `--lien URL` | rend les fichiers cliquables, ex. `https://github.com/org/depot/blob/main/{fichier}#L{ligne}` |
| `--json FICHIER` | exporte aussi le modèle extrait |

## Correspondance Ada -> UML

| Ada | UML |
|---|---|
| `abstract tagged`, `interface` | classe abstraite (vert, italique), interface |
| `new Parent with ...` | généralisation |
| `and Interface` | réalisation |
| composant `record`, `tagged`, `array` | composition ; `*` pour un tableau ou un conteneur |
| `access T` | association |
| composant énuméré ou numérique | dépendance «use» |
| `subtype`, `type T is new U` | «subtype», «new» |
| partie `private` ou corps | visibilité `-` |

## Limites

- Les types formels des génériques apparaissent comme paramètres du paquetage, pas comme types.
- Les types venant de bibliothèques absentes des sources analysées ne sont montrés que comme parents («externe»).
- Un passage illisible est signalé puis sauté ; le reste du fichier est analysé.

`dagre.min.js` (placement des boîtes) est sous licence MIT, voir `dagre.LICENSE`.
