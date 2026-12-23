#!/usr/bin/env python3
"""Génère les images 16x16 de Noël pour la matrice WS2812B.

Les dessins 16x16 sont des simplifications pixel art réalisées à partir des
images sources libres placées dans images/sources/ (voir SOURCES.md).
La luminosité de chaque image est normalisée : la valeur HSV V moyenne
(max(R,G,B) des pixels allumés) est ramenée à la cible CIBLE_V, avec un
facteur multiplicatif appliqué aux canaux RGB et écrêtage à 255.

Sorties (dans images/) :
  - png/<nom>.png        : aperçu PNG 16x16 normalisé
  - rgb/<nom>.rgb        : RGB888 brut, 16x16 = 768 octets, ligne par ligne
  - noel_images.py       : module MicroPython autonome (données + serpentin)
  - apercu.png           : planche de prévisualisation agrandie
  - manifest.json        : sources, gains et statistiques de luminosité
"""
import json
import textwrap
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

RACINE = Path(__file__).resolve().parent.parent
CIBLE_V = 185.0  # moyenne HSV V visée sur les pixels allumés (0..255)

# ---------------------------------------------------------------------------
# Palettes et dessins 16x16 ('.' = fond noir, LED éteinte)
# ---------------------------------------------------------------------------
IMAGES = [
    {
        "nom": "pere_noel",
        "titre": "Père Noël",
        "source": {
            "site": "Openclipart",
            "titre": "Santa Claus",
            "auteur": "frankes",
            "page": "https://openclipart.org/detail/234595/santa-claus",
            "image": "https://openclipart.org/image/400px/234595",
            "licence": "Domaine public (Openclipart, CC0)",
            "fichier": "sources/pere_noel_openclipart_234595.png",
        },
        "palette": {
            ".": (0, 0, 0),
            "R": (225, 30, 35), "D": (150, 20, 25),
            "W": (245, 245, 240), "G": (195, 200, 205),
            "S": (255, 185, 145), "K": (205, 130, 95),
            "N": (28, 25, 25), "B": (28, 25, 25),
            "Y": (255, 205, 50),
        },
        "art": [
            "......RRRR......",
            ".....RRRRRRRRWW.",
            "....RRRRRRRR.WW.",
            "...WWWWWWWWWW...",
            "....SSSSSSSS....",
            "...WSSBSSBSSW...",
            "..WWWSSRRSSWWW..",
            "..WWWWWWWWWWWW..",
            "...WWWWWWWWWW...",
            "....WWWWWWWW....",
            "..RRRRRRRRRRRR..",
            ".RRRRRRRRRRRRRR.",
            ".RRRBBBYYBBBRRR.",
            ".RRRRRRRRRRRRRR.",
            "..NNNN....NNNN..",
            "..NNNN....NNNN..",
        ],
    },
    {
        "nom": "sapin",
        "titre": "Sapin de Noël",
        "source": {
            "site": "Openclipart",
            "titre": "Christmas tree",
            "auteur": "Anonymous",
            "page": "https://openclipart.org/detail/12713/christmas-tree-by-anonymous-12713",
            "image": "https://openclipart.org/image/400px/12713",
            "licence": "Domaine public (Openclipart, CC0)",
            "fichier": "sources/sapin_openclipart_12713.png",
        },
        "palette": {
            ".": (0, 0, 0),
            "Y": (255, 210, 45), "O": (210, 145, 15),
            "G": (34, 150, 60), "g": (18, 100, 42), "L": (80, 190, 85),
            "R": (235, 45, 45), "r": (155, 20, 25),
            "T": (140, 85, 35), "t": (92, 55, 22),
        },
        "art": [
            ".......YY.......",
            "....YYYYYYYY....",
            ".....YYYYYY.....",
            "....YYYYYYYY....",
            "....YY....YY....",
            ".......GG.......",
            "......GRRG......",
            "....GGgGGGgG....",
            "......gGGg......",
            "....GRGgGGRG....",
            "...GGgGGGGGgG...",
            ".....gGRRGg.....",
            "....GGgGGGGRG...",
            "..gGGGRGGgGGGg..",
            "......TTTT......",
            "......tttt......",
        ],
    },
    {
        "nom": "boule",
        "titre": "Boule de Noël",
        "source": {
            "site": "FreeSVG",
            "titre": "Simple tree ornament (SVG ID #66161)",
            "auteur": "FreeSVG (CC0)",
            "page": "https://freesvg.org/simple-tree-ornament",
            "image": "https://freesvg.org/img/SimpleTreeBauble11.png",
            "licence": "Domaine public (CC0)",
            "fichier": "sources/boule_freesvg_66161_SimpleTreeBauble11.png",
        },
        "palette": {
            ".": (0, 0, 0),
            "h": (75, 75, 80), "H": (135, 135, 142),
            "r": (82, 8, 34), "R": (132, 16, 52),
            "p": (242, 100, 152), "P": (255, 160, 195),
        },
        "art": [
            "................",
            ".......hh.......",
            "......hHHh......",
            "......hHHh......",
            "......hRRh......",
            ".....rrrrrr.....",
            "....rRRpprRr....",
            "...rRrRPPRRRr...",
            "...rRrpPPRrRr...",
            "...RRRpPPPRRR...",
            "...RRRPPPPRRR...",
            "...rRpPPPPPRr...",
            "...rRPPPPPPRr...",
            "....rRRppRRr....",
            ".....rrrrrr.....",
            "................",
        ],
    },
    {
        "nom": "lutin",
        "titre": "Lutin de Noël",
        "source": {
            "site": "Openclipart",
            "titre": "Christmas Elf",
            "auteur": "j4p4n",
            "page": "https://openclipart.org/detail/312501/christmas-elf",
            "image": "https://openclipart.org/image/400px/312501",
            "licence": "Domaine public (Openclipart, CC0)",
            "fichier": "sources/lutin_openclipart_312501.png",
        },
        "palette": {
            ".": (0, 0, 0),
            "R": (220, 30, 35), "r": (150, 20, 25),
            "g": (30, 150, 55), "G": (80, 190, 85),
            "S": (255, 185, 145), "K": (150, 50, 35),
            "B": (20, 20, 20), "Y": (255, 210, 45),
            "W": (245, 245, 240),
        },
        "art": [
            ".......RR.......",
            ".....RRRRRR.....",
            ".SS.RRRRRRRR.SS.",
            ".gg.gGGGGGGg.gg.",
            ".RR.SSSSSSSS.RR.",
            ".RRSSSBSSBSSSRR.",
            ".RRSSSKKKKSSSRR.",
            "..RRRRggggRRRR..",
            "...RRRRRRRRRR...",
            "...RRRRRRRRRR...",
            "...BBBBYYBBBB...",
            "...RRRRRRRRRR...",
            "..RRRRRRRRRRRR..",
            "...YYY....YYY...",
            "YYgggg....ggggYY",
            "..gggg....gggg..",
        ],
    },
    {
        "nom": "etoile",
        "titre": "Étoile de Noël",
        "source": {
            "site": "Openclipart",
            "titre": "star",
            "auteur": "crisg",
            "page": "https://openclipart.org/detail/188950/star",
            "image": "https://openclipart.org/image/400px/188950",
            "licence": "Domaine public (Openclipart, CC0)",
            "fichier": "sources/etoile_openclipart_188950.png",
        },
        "palette": {
            ".": (0, 0, 0),
            "W": (255, 240, 125), "Y": (255, 215, 60),
            "O": (240, 175, 35), "d": (175, 120, 20),
        },
        "art": [
            "................",
            ".......d........",
            "......dYd.......",
            "......dWO.......",
            "......OWYd......",
            ".dOddOYWYOddddd.",
            ".dOWWWWYYWWWYOd.",
            "...dYYYYYYYOOdd.",
            "....dYYYYYOOd...",
            "....dWYYYYOd....",
            "....OWYOYYOd....",
            "...dYOOddOYd....",
            "...dOOdd.dOO....",
            "...ddd.....dd...",
            "................",
            "................",
        ],
    },
    {
        "nom": "cadeau",
        "titre": "Cadeau",
        "source": {
            "site": "FreeSVG",
            "titre": "Christmas icon set (icône cadeau)",
            "auteur": "FreeSVG (CC0)",
            "page": "https://freesvg.org/christmas-icon-set",
            "image": "https://freesvg.org/img/christmas_icon_set.png",
            "licence": "Domaine public (CC0)",
            "fichier": "sources/cadeau_freesvg_christmas_icon_set.png",
            "note": "Recadrage de l'icône cadeau (68,84)-(265,274) dans la planche source",
        },
        "palette": {
            ".": (0, 0, 0),
            "Y": (255, 190, 45), "O": (195, 115, 20),
            "L": (95, 195, 105), "G": (35, 150, 65), "g": (18, 95, 45),
        },
        "art": [
            "................",
            "....YYY..YYY....",
            "...YYYYOOYYYY...",
            "....YYYYYYYY....",
            "..LLLLLYYLLLLL..",
            "..GGGGGYYGGGGG..",
            "..gggggYYggggg..",
            "..gGGGGYYGGGGg..",
            "..gGGGGYYGGGGg..",
            "..gGGGGYYGGGGg..",
            "..gGGGGYYGGGGg..",
            "..gGGGGYYGGGGg..",
            "..ggGGGYYGGGgg..",
            "..gggggYYggggg..",
            "................",
            "................",
        ],
    },
    {
        "nom": "renne",
        "titre": "Renne de Noël",
        "source": {
            "site": "Openclipart",
            "titre": "Reindeer (#1)",
            "auteur": "oksmith",
            "page": "https://openclipart.org/detail/312393/reindeer",
            "image": "https://openclipart.org/image/400px/312393",
            "licence": "Domaine public (Openclipart, CC0 ; d'après publicdomainq.net)",
            "fichier": "sources/renne_openclipart_312393.png",
        },
        "palette": {
            ".": (0, 0, 0),
            "d": (75, 50, 30), "A": (128, 88, 56),
            "T": (190, 133, 100), "N": (55, 36, 24),
            "R": (225, 55, 65), "P": (255, 170, 165),
            "r": (160, 32, 45),
            "G": (95, 155, 68), "g": (55, 105, 48),
        },
        "art": [
            "....dA....Ad....",
            "...dAA....AAd...",
            "...dA.....Ad....",
            "..dAA.....AAd...",
            "...dTTTTTTTTd...",
            ".dTTTTTTTTTTTTd.",
            "..dTTNTTTTNTTd..",
            "..dTTNTTTTNTTd..",
            "..dTTTTTTTTTTd..",
            "..dTTTRPRRTTTd..",
            "..gGGGrRRrGGGg..",
            ".dTgGGGGGGGGgTd.",
            "dTTdTTTTTGGTdTTd",
            "...dTTTTTGGTd...",
            "...dTTTddTTTd...",
            "...dTTd..dTTd...",
        ],
    },
    {
        "nom": "flocon",
        "titre": "Flocon de neige",
        "source": {
            "site": "SimplePixelArt / Nikoichu",
            "titre": "Snowflake - 1-bit icon (16x16)",
            "auteur": "nikoichu",
            "page": "https://simplepixelart.com/art/snowflake-1-bit-icon",
            "image": "https://touch.ninosaur.com/coloring/files/art-original/snowflake-1-bit-icon.png",
            "licence": "Domaine public (CC0)",
            "fichier": "sources/flocon_nikoichu_1bit_16x16.png",
            "note": "Motif blanc 16x16 extrait du fichier source et recolore en palette bleu glace / cyan / blanc",
        },
        "palette": {
            ".": (0, 0, 0),
            "W": (240, 250, 255), "P": (170, 225, 245),
            "C": (85, 170, 220), "B": (45, 115, 180),
            "b": (30, 80, 140),
        },
        "art": [
            "................",
            "......B.B.......",
            ".......C........",
            ".b.B.C.C.C.B.b..",
            "..BB..CPC..BB...",
            ".B..CC.P.CC..B..",
            "...C.PPWPP.C....",
            "......WWW.......",
            "...C.PPWPP.C....",
            ".B..CC.P.CC..B..",
            "..BB..CPC..BB...",
            ".b.B.C.C.C.B.b..",
            ".......C........",
            "......B.B.......",
            "................",
            "................",
        ],
    },
]


def rasteriser(art, palette):
    """Convertit une grille ASCII 16x16 en tableau numpy RGB uint8."""
    if len(art) != 16:
        raise ValueError(f"16 lignes attendues, reçu {len(art)}")
    arr = np.zeros((16, 16, 3), dtype=np.uint8)
    for y, ligne in enumerate(art):
        if len(ligne) != 16:
            raise ValueError(f"ligne {y} : 16 caractères attendus, reçu {len(ligne)}")
        for x, ch in enumerate(ligne):
            if ch not in palette:
                raise ValueError(f"caractère inconnu {ch!r} ligne {y}")
            arr[y, x] = palette[ch]
    return arr


def normaliser(arr, cible_v=CIBLE_V):
    """Normalise la luminosité HSV V moyenne des pixels allumés.

    Recherche par dichotomie le facteur multiplicatif appliqué aux canaux RGB
    (avec écrêtage à 255) pour que la moyenne de max(R,G,B) sur les pixels
    allumés atteigne cible_v. Le fond noir reste noir.
    """
    base = arr.astype(np.float64)
    allumes = arr.max(axis=2) > 8

    def rendu(gain):
        out = np.clip(np.round(base * gain), 0, 255).astype(np.uint8)
        out[~allumes] = 0
        return out

    bas, haut = 0.1, 4.0
    for _ in range(50):
        milieu = (bas + haut) / 2.0
        out = rendu(milieu)
        v = out.max(axis=2)[allumes].mean()
        if v < cible_v:
            bas = milieu
        else:
            haut = milieu
    gain = (bas + haut) / 2.0
    out = rendu(gain)
    return out, gain


def stats(arr):
    allumes = arr.max(axis=2) > 8
    v = arr.max(axis=2)[allumes].astype(np.float64)
    luma = (0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] +
            0.0722 * arr[:, :, 2]).astype(np.float64)
    return {
        "pixels_allumes": int(allumes.sum()),
        "v_moyen_allumes": round(float(v.mean()), 2),
        "luminance_moyenne_allumes": round(float(luma[allumes].mean()), 2),
        "luminance_moyenne_totale": round(float(luma.mean()), 2),
        "v_max": int(arr.max()),
    }


def font(taille):
    for chemin in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(chemin, taille)
        except OSError:
            pass
    return ImageFont.load_default()


def main():
    (RACINE / "png").mkdir(exist_ok=True)
    (RACINE / "rgb").mkdir(exist_ok=True)

    resultats = []
    hexas = {}
    for item in IMAGES:
        nom = item["nom"]
        arr = rasteriser(item["art"], item["palette"])
        avant = stats(arr)
        norm, gain = normaliser(arr)
        apres = stats(norm)

        image = Image.fromarray(norm, "RGB")
        image.save(RACINE / "png" / f"{nom}.png")
        (RACINE / "rgb" / f"{nom}.rgb").write_bytes(norm.tobytes())
        hexas[nom] = norm.tobytes().hex()

        resultats.append({
            "nom": nom,
            "titre": item["titre"],
            "fichier_png": f"png/{nom}.png",
            "fichier_rgb": f"rgb/{nom}.rgb",
            "octets_rgb": int(norm.size),
            "gain_normalisation": round(gain, 3),
            "avant_normalisation": avant,
            "apres_normalisation": apres,
            "source": item["source"],
        })
        print(f"{nom:10s} gain={gain:.3f} V avant={avant['v_moyen_allumes']:.1f} "
              f"-> après={apres['v_moyen_allumes']:.1f}")

    # Planche d'aperçu (4 colonnes, agrandissement x16)
    echelle = 16
    marge = 20
    legende_h = 34
    cols = 4
    lignes = (len(resultats) + cols - 1) // cols
    tuile = 16 * echelle
    police = font(20)
    mesure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    largeur_colonne = tuile
    for res in resultats:
        texte = f"{res['nom']}  ({res['titre']})"
        largeur_colonne = max(largeur_colonne,
                              int(mesure.textlength(texte, font=police)) + 4)
    largeur = cols * largeur_colonne + (cols + 1) * marge
    hauteur = lignes * (tuile + legende_h) + (lignes + 1) * marge
    planche = Image.new("RGB", (largeur, hauteur), (28, 28, 32))
    draw = ImageDraw.Draw(planche)
    for i, res in enumerate(resultats):
        col, lig = i % cols, i // cols
        x0 = marge + col * (largeur_colonne + marge)
        y0 = marge + lig * (tuile + legende_h + marge)
        img = Image.open(RACINE / "png" / f"{res['nom']}.png")
        planche.paste(img.resize((tuile, tuile), Image.NEAREST), (x0, y0))
        texte = f"{res['nom']}  ({res['titre']})"
        draw.text((x0 + 2, y0 + tuile + 8), texte, fill=(235, 235, 235), font=police)
    planche.save(RACINE / "apercu.png")

    # Module MicroPython autonome
    lignes_py = [
        "# Images de Noel 16x16 pour matrice WS2812B (GLEDOPTO GL-C-016WL-D)",
        "# Genere par outils/generer_images.py - ne pas modifier a la main.",
        "#",
        "# Donnees RGB888 normalisees, 256 pixels x 3 octets = 768 octets par image.",
        "# Ordre des donnees : ligne par ligne, de gauche a droite, de haut en bas",
        "# (independant du cablage de la matrice).",
        "#",
        "# La matrice etant cablee en serpentin, utiliser pixels(nom) ou",
        "# afficher(np, nom) qui remettent les pixels dans l'ordre de la chaine.",
        "import binascii",
        "",
        "LARGEUR = 16",
        "HAUTEUR = 16",
        "NOMBRE_LED = LARGEUR * HAUTEUR",
        "NOMS = (" + ", ".join(repr(r["nom"]) for r in resultats) + ")",
        "",
        "_HEX = {",
    ]
    for res in resultats:
        lignes_py.append(f"    {res['nom']!r}: (")
        for morceau in textwrap.wrap(hexas[res["nom"]], 72):
            lignes_py.append(f"        {morceau!r}")
        lignes_py.append("    ),")
    lignes_py += [
        "}",
        "",
        "",
        "def donnees(nom):",
        "    \"\"\"Renvoie les 768 octets RGB888 (ordre logique haut->bas, gauche->droite).\"\"\"",
        "    return binascii.unhexlify(_HEX[nom])",
        "",
        "",
        "def pixels(nom, serpentin=True):",
        "    \"\"\"Renvoie la liste des 256 tuples (r, g, b) dans l'ordre de la chaine.\"\"\"",
        "    data = donnees(nom)",
        "    resultat = []",
        "    for y in range(HAUTEUR):",
        "        for k in range(LARGEUR):",
        "            x = (LARGEUR - 1 - k) if (serpentin and (y & 1)) else k",
        "            i = (y * LARGEUR + x) * 3",
        "            resultat.append((data[i], data[i + 1], data[i + 2]))",
        "    return resultat",
        "",
        "",
        "def afficher(np, nom, luminosite=1.0, serpentin=True):",
        "    \"\"\"Affiche nom sur un NeoPixel 16x16 ; luminosite entre 0.0 et 1.0.\"\"\"",
        "    if luminosite < 0.0:",
        "        luminosite = 0.0",
        "    elif luminosite > 1.0:",
        "        luminosite = 1.0",
        "    data = donnees(nom)",
        "    for y in range(HAUTEUR):",
        "        for x in range(LARGEUR):",
        "            idx = y * LARGEUR + (LARGEUR - 1 - x if (serpentin and (y & 1)) else x)",
        "            i = (y * LARGEUR + x) * 3",
        "            np[idx] = (",
        "                int(data[i] * luminosite),",
        "                int(data[i + 1] * luminosite),",
        "                int(data[i + 2] * luminosite),",
        "            )",
        "    np.write()",
        "",
    ]
    (RACINE / "noel_images.py").write_text("\n".join(lignes_py), encoding="utf-8")

    manifeste = {
        "format": "RGB888 brut, 16x16, 768 octets par image, ligne par ligne (haut-gauche -> bas-droite), fond noir",
        "cablage_matrice": "serpentin ; le module noel_images.py applique la correspondance (index 0 = coin haut-gauche)",
        "normalisation": {
            "metrique": "moyenne de la valeur HSV V = max(R,G,B) sur les pixels allumes (RGB > 8)",
            "cible": CIBLE_V,
            "echelle": 255,
            "methode": "facteur multiplicatif uniforme sur les canaux RGB, ecretage a 255, fond noir preserve",
        },
        "images": resultats,
    }
    (RACINE / "manifest.json").write_text(
        json.dumps(manifeste, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"OK : {len(resultats)} images, {largeur}x{hauteur} apercu")


if __name__ == "__main__":
    main()
