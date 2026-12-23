# Images de Noël 16 × 16 pour la matrice WS2812B

Jeu de 8 images pixel art 16 × 16, sur fond noir, prêtes à être affichées sur
la matrice du GLEDOPTO GL-C-016WL-D (256 LED WS2812B sur GPIO16, câblage en
serpentin).

![Aperçu des 8 images](apercu.png)

## Contenu

| Image | Nom | Fichier PNG | Fichier brut ESP32 | Luminosité V avant → après | Gain |
|---|---|---|---:|---:|---:|
| Père Noël | `pere_noel` | `png/pere_noel.png` | `rgb/pere_noel.rgb` | 206,2 → 185,0 | 0,896 |
| Sapin de Noël | `sapin` | `png/sapin.png` | `rgb/sapin.rgb` | 177,3 → 185,0 | 1,075 |
| Boule de Noël | `boule` | `png/boule.png` | `rgb/boule.rgb` | 148,7 → 185,2 | 1,458 |
| Lutin de Noël | `lutin` | `png/lutin.png` | `rgb/lutin.rgb` | 201,8 → 185,1 | 0,916 |
| Étoile de Noël | `etoile` | `png/etoile.png` | `rgb/etoile.rgb` | 222,2 → 184,7 | 0,831 |
| Cadeau | `cadeau` | `png/cadeau.png` | `rgb/cadeau.rgb` | 171,4 → 185,2 | 1,142 |
| Renne de Noël | `renne` | `png/renne.png` | `rgb/renne.rgb` | 151,6 → 185,0 | 1,229 |
| Flocon de neige | `flocon` | `png/flocon.png` | `rgb/flocon.rgb` | 210,1 → 184,9 | 0,880 |

- `png/` : aperçus PNG 16 × 16 normalisés.
- `rgb/` : images brutes **RGB888**, **768 octets** chacune (16 × 16 × 3),
  sans en-tête, ligne par ligne de gauche à droite et de haut en bas
  (fond noir = `0,0,0`). Format le plus simple à lire sur ESP32.
- `noel_images.py` : module MicroPython autonome contenant les données
  (hexadécimal) et gérant le câblage en serpentin.
- `apercu.png` : planche de prévisualisation agrandie ×16.
- `manifest.json` : sources, gains et statistiques de luminosité.
- `outils/generer_images.py` : script de génération des fichiers ci-dessus.
- `sources/` : images originales téléchargées (voir `SOURCES.md`).

## Normalisation de la luminosité

Pour chaque image, la luminosité est mesurée par la **valeur HSV V**
(`max(R, G, B)`) moyenne des pixels allumés (canaux RGB > 8). Un facteur
multiplicatif uniforme est appliqué aux canaux RGB (avec écrêtage à 255)
pour ramener cette moyenne à la cible **185 / 255** (≈ 72,5 %). Le fond noir
reste noir. Les facteurs obtenus sont compris entre 0,831 (étoile) et 1,458
(boule), ce qui égalise l'exposition des images sans modifier leurs teintes.

La luminosité d'affichage peut ensuite être réduite globalement avec le
paramètre `luminosite` du module (0,0 à 1,0).

## Utilisation sur l'ESP32 (MicroPython)

Copier `noel_images.py` sur le module (à la racine ou dans le dossier courant),
puis :

```python
from machine import Pin
import neopixel
import noel_images

np = neopixel.NeoPixel(Pin(16), 256)

noel_images.afficher(np, "sapin", luminosite=0.5)
```

Fonctions disponibles :

- `noel_images.NOMS` : liste des 8 noms d'images ;
- `noel_images.donnees(nom)` : renvoie les 768 octets RGB888 en ordre logique
  (haut → bas, gauche → droite) ;
- `noel_images.pixels(nom, serpentin=True)` : renvoie les 256 tuples `(r, g, b)`
  dans l'ordre de la chaîne NeoPixel ;
- `noel_images.afficher(np, nom, luminosite=1.0, serpentin=True)` : écrit
  l'image sur le NeoPixel et appelle `np.write()`.

Hypothèse d'orientation : l'index 0 de la chaîne correspond au coin
haut-gauche de la matrice, les lignes paires vont de gauche à droite et les
lignes impaires de droite à gauche (serpentin). Si la matrice est montée
tournée ou retournée, il suffit d'adapter l'ordre dans `pixels()`/`afficher()`.

Pour lire directement un fichier `rgb/<nom>.rgb` sans le module :

```python
data = open("sapin.rgb", "rb").read()   # 768 octets, ordre logique
```

## Sources et licences

Toutes les images sources sont libres de droits (domaine public / CC0).
Détail des œuvres, auteurs et liens dans [SOURCES.md](SOURCES.md).
