# Matrice de Noël 16 × 16 — GLEDOPTO GL-C-016WL-D (ESP32 / MicroPython)

Diaporama d'images pixel art 16 × 16 sur une matrice WS2812B 256 LED (GPIO16,
câblage en serpentin), avec gestion par bouton, stockage des images sur
l'ESP32 et mise à jour par WiFi (OTA) depuis une GUI tkinter.

## Aperçu de la GUI

![GUI tkinter de gestion des images de l'ESP32](docs/gui.png)

La GUI affiche l'image originale à gauche et l'image convertie 16 × 16 à
droite, avec la liste des images présentes dans `/images` sur l'ESP32. Elle
permet de recadrer l'original, de retirer une couleur de fond à la pipette,
d'adapter la luminosité et de transférer ou supprimer les images par OTA.

## Contrôles du bouton Function/Reset

- **Appui court** : luminosité +1 pas sur 16 (échelle logarithmique de 4/255 à
  255/255 : `4, 5, 7, 9, 12, 16, 21, 28, 37, 48, 64, 84, 111, 147, 193, 255`),
  retour au minimum après le maximum.
- **2 appuis courts consécutifs** : cycle de la pause entre images
  **3 s → 2 s → 1 s → 0,5 s → 3 s → …**, appliqué immédiatement à l'image en
  cours. La durée de pause revient à 3 s à chaque redémarrage.
- **Appui long (≥ 800 ms)** : luminosité remise au **minimum (4/255)**, niveau
  mémorisé, puis redémarrage du diaporama depuis la première image.
- **Bouton Restart** : redémarrage matériel ; `main.py` relance le diaporama.
- Le niveau de luminosité est mémorisé dans `niveau.txt` sur l'ESP32.

La validation d'un appui court est différée d'environ 0,45 s pour permettre la
détection du double appui.

## Transitions entre images

À chaque changement d'image (y compris le passage de la dernière à la première
du cycle), la nouvelle image apparaît en **0,3 s** selon l'un des effets
suivants, tiré au hasard sans jamais répéter deux fois de suite le même :

- glissement horizontal depuis la gauche ou depuis la droite ;
- glissement vertical depuis le haut ou depuis le bas ;
- montée progressive de la luminosité de la nouvelle image depuis le noir
  jusqu'au niveau nominal (niveau de luminosité courant).

Pendant un glissement, la nouvelle image recouvre progressivement l'ancienne.
La première image affichée au démarrage (ou après un redémarrage par appui
long) apparaît directement, sans transition. Les boutons et le serveur OTA
restent actifs pendant l'animation ; la pause choisie (3 s, 2 s, 1 s ou 0,5 s)
commence après la transition. L'effet utilisé est indiqué sur la liaison
série (`Transition: gauche`, `droite`, `haut`, `bas` ou `fondu`).

## Fichiers sur l'ESP32

| Fichier / dossier | Rôle |
|---|---|
| `main.py` | Lance `diaporama_noel` au démarrage. |
| `diaporama_noel.py` | Diaporama, transitions 0,3 s, bouton, luminosité, lecture du dossier `images/`. |
| `ota_images.py` | Connexion WiFi STA et serveur HTTP OTA pour gérer `images/`. |
| `reseau.json` | Configuration WiFi locale (non versionnée, créée depuis `reseau.example.json`). |
| `images/` | Images du diaporama au format **RGB888 brut 768 octets** (`*.rgb`). |
| `niveau.txt` | Index du niveau de luminosité mémorisé (0 à 15). |
| `noel_images.py` | Ancien module d'images embarquées (conservé, non utilisé par le diaporama). |
| `test_matrix.py`, `test_blink.py` | Anciens scripts de test conservés. |

Le dossier `images/` de l'ESP32 contient les 8 images de Noël du jeu de base :
`boule.rgb`, `cadeau.rgb`, `etoile.rgb`, `flocon.rgb`, `lutin.rgb`,
`pere_noel.rgb`, `renne.rgb`, `sapin.rgb` (ainsi que les éventuels fichiers
ajoutés via la GUI, par exemple `gui.rgb`). Elles sont affichées par ordre
alphabétique de nom de fichier.

Le diaporama relit le dossier à chaud : un transfert ou une suppression via
l'OTA est pris en compte dès l'image suivante, sans redémarrage. Si le dossier
est vide, la matrice s'éteint et le module attend une image.

## WiFi et OTA

La configuration WiFi de l'ESP32 se trouve dans `reseau.json` (non versionné
pour ne pas publier les identifiants WiFi). Créer ce fichier à partir du modèle
`reseau.example.json` et y renseigner le SSID et le mot de passe du réseau
local ; le port OTA par défaut est **80** :

```json
{
  "mode": "sta",
  "ssid": "MON_RESEAU_WIFI",
  "password": "MON_MOT_DE_PASSE",
  "port": 80,
  "ap_ssid": "Matrice-Noel",
  "ap_password": "noelnoel"
}
```

Au démarrage, l'ESP32 affiche son adresse IP sur la liaison série, par exemple :

```text
WiFi STA connecte - IP: 192.168.1.26 - port OTA: 80
OTA: serveur HTTP actif sur http://192.168.1.26:80
```

L'adresse peut changer si le routeur attribue un autre bail DHCP ; elle est
rappelée à chaque démarrage et reste modifiable dans la GUI. En cas d'échec de
connexion au réseau configuré, le module bascule en point d'accès de secours
`Matrice-Noel` / `noelnoel` sur `192.168.4.1`.

API HTTP du serveur OTA (réseau local, sans authentification) :

| Méthode | Chemin | Action |
|---|---|---|
| `GET` | `/` | Page d'information. |
| `GET` | `/api/status` | État (mode WiFi, IP, port, liste des fichiers). |
| `GET` | `/api/images` | Liste JSON des images de `/images`. |
| `GET` | `/api/images/<nom>.rgb` | Téléchargement d'une image (768 octets). |
| `PUT` / `POST` | `/api/images/<nom>.rgb` | Envoi d'une image RGB888 (corps = 768 octets). |
| `DELETE` | `/api/images/<nom>.rgb` | Suppression d'une image. |

Les noms de fichiers distants sont limités à `A-Z a-z 0-9 _ . -`, doivent se
terminer par `.rgb`, ne pas commencer par `.` ni contenir `..`.

## GUI PC tkinter (`gui_images_esp32.py`)

Prérequis PC : Python 3, `tkinter` et `Pillow` (PIL). Le script est autonome et
utilise uniquement la bibliothèque standard pour le réseau.

```bash
python3 gui_images_esp32.py
# ou en passant l'adresse de l'ESP32 :
python3 gui_images_esp32.py --hote 192.168.1.26 --port 80
```

Le PC doit être connecté au même réseau WiFi que l'ESP32.

Fonctions de la GUI :

- **Ouvrir une image...** : charge un fichier PNG, JPEG, BMP, GIF, WEBP ou TIFF.
- **Aperçu côte à côte** : image originale à gauche (damier pour la
  transparence), image convertie 16 × 16 agrandie ×16 à droite.
- **Pipette (cliquer sur l'image)** : active une pipette ; un clic sur
  l'image originale prélève la couleur du pixel cliqué. Cette couleur est
  alors rendue transparente (donc noire après aplatissement) avant la
  conversion. La pipette se désactive après le prélèvement.
- **Couleur de fond** : affiche la couleur prélevée (pastille + code
  `#RRGGBB`) ; le bouton **Retirer** annule le détourage par couleur.
- **Tolérance couleur (0-255)** : écart maximal par canal RGB accepté pour
  considérer qu'un pixel appartient à la couleur de fond (30 par défaut).
  Une tolérance élevée retire aussi les nuances et les bords anti-aliasés.
- **Colorimétrie préservée** : le gain de normalisation est calculé sur
  l'image de référence **avant** retrait de la couleur de fond, puis appliqué
  à l'image détourée. La pipette ne change donc que les pixels de la couleur
  choisie (et les bords anti-aliasés proches) ; elle ne modifie ni la
  luminosité ni les teintes du motif. Les statistiques affichent séparément la
  V moyenne du motif visible et la normalisation de l'image de référence.
- **Recadrer (glisser un rectangle)** : active la sélection d'une zone de
  l'image originale ; cliquer-glisser sur l'aperçu de gauche pour délimiter
  le rectangle à conserver (encadré jaune). La zone recadrée est ensuite
  utilisée pour la conversion 16 × 16 ; le bouton **Annuler recadrage**
  revient à l'image entière. La pipette et le recadrage peuvent être combinés.
- **Cadrage** : ajuster en conservant les proportions (marges noires),
  remplir en recadrant au carré, ou étirer en 16 × 16.
- **Luminosité cible V** : 185/255 par défaut ; la normalisation applique un
  gain uniforme aux canaux RGB (avec écrêtage) pour que la valeur HSV
  `V = max(R,G,B)` moyenne des pixels allumés atteigne la cible, sur fond noir.
- **Nom du fichier sur l'ESP32** : proposé automatiquement à partir du nom
  source (translittéré en ASCII, suffixe `.rgb`), modifiable.
- **Se connecter / Tester** : contacte `/api/status` et remplit la liste des
  fichiers présents dans `/images` sur l'ESP32.
- **Transférer l'image vers l'ESP32** : convertit l'image en RGB888 brut
  (768 octets) et l'envoie par WiFi (`PUT /api/images/<nom>.rgb`). Une
  confirmation est demandée avant de remplacer un fichier existant.
- **Rafraîchir la liste** : relit le contenu de `/images`.
- **Supprimer** : supprime le ou les fichiers sélectionnés sur l'ESP32
  (`DELETE`), après confirmation. Le diaporama les retire à chaud.

Conversion appliquée avant transfert : recadrage éventuel de l'original,
calcul du gain de normalisation sur l'image de référence, retrait de la
couleur de fond sélectionnée à la pipette (à tolérance près), aplatissement
de la transparence sur noir, redimensionnement 16 × 16 en LANCZOS selon le
cadrage choisi, application du gain de référence, export de 16 × 16 × 3 =
**768 octets** (ligne par ligne, haut-gauche → bas-droite ; la matrice
applique le serpentin à l'affichage).

## Dossier local `images/` (PC)

Le dossier `images/` du projet PC contient les sources et outils de création
des images initiales : `sources/` (originaux libres de droits), `png/`,
`rgb/`, `outils/generer_images.py`, `manifest.json`, `SOURCES.md`,
`noel_images.py` et `apercu.png`. Les fichiers `images/rgb/*.rgb` sont ceux
qui ont été copiés dans le dossier `/images` de l'ESP32.

## Sauvegarde locale

`backup_wled.bin` est la sauvegarde complète du firmware WLED d'origine
(4 Mio) ; elle n'a pas été modifiée et reste stockée localement uniquement
(fichier ignoré par Git, comme le firmware MicroPython et `reseau.json`).
