#!/usr/bin/env python3
"""GUI tkinter de gestion des images 16x16 du diaporama de Noel (ESP32).

Fonctions :
  - ouverture d'une image PC (PNG, JPEG, BMP, GIF, WEBP, TIFF...) ;
  - recadrage interactif de l'image originale (glisser un rectangle sur
    l'apercu de gauche) et pipette pour rendre transparente une couleur de fond
    choisie sur l'image (avec tolerance reglable) ;
  - conversion pour la matrice : recadrage, calcul du gain de normalisation
    sur l'image de reference (avant detourage), retrait de la couleur de fond,
    redimensionnement 16x16 sur fond noir, application du gain (le detourage
    ne modifie pas la colorimetrie du motif), export RGB888 brut (768 octets) ;
  - apercu cote a cote : image originale a gauche, image convertie a droite ;
  - gestion du dossier /images de l'ESP32 par WiFi (OTA) :
    liste, transfert PC -> ESP32, suppression de fichiers sur l'ESP32.

L'ESP32 se connecte en mode station (STA) au reseau WiFi configure dans
reseau.json (non versionne ; voir reseau.example.json), port 80. Le PC doit
etre sur le meme reseau et utiliser l'adresse IP de l'ESP32 (affichee au
demarrage sur la liaison serie, ou visible dans la liste des clients du
routeur).

Dependances PC : Python 3 avec tkinter et Pillow (PIL).
Usage : python3 gui_images_esp32.py [--hote <IP_ESP32>] [--port 80]
"""
import argparse
import http.client
import json
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageChops, ImageOps, ImageTk

LARGEUR = 16
HAUTEUR = 16
TAILLE_IMAGE = LARGEUR * HAUTEUR * 3  # 768 octets RGB888
CIBLE_V_DEFAUT = 185.0

try:
    LANCZOS = Image.Resampling.LANCZOS
    NEAREST = Image.Resampling.NEAREST
except AttributeError:  # versions anciennes de Pillow
    LANCZOS = Image.LANCZOS
    NEAREST = Image.NEAREST

# Correspondance libelles GUI -> mode de cadrage interne
CADRAGES = {
    "Ajuster (conserver les proportions)": "fit",
    "Remplir (recadrer au carre)": "fill",
    "Etirer (16x16)": "stretch",
}


class ErreurTransport(Exception):
    """Erreur de communication avec l'ESP32."""


# ---------------------------------------------------------------------------
# Conversion d'image
# ---------------------------------------------------------------------------
def aplatir_sur_noir(image):
    """Composite une image (avec transparence eventuelle) sur fond noir."""
    rgba = image.convert("RGBA")
    fond = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    fond.alpha_composite(rgba)
    return fond.convert("RGB")


def retirer_couleur(image, couleur, tolerance=30):
    """Rend transparents les pixels proches de la couleur selectionnee.

    La distance utilisee est l'ecart maximal par canal (R, G ou B) : un pixel
    est retire si max(|r-cr|, |g-cg|, |b-cb|) <= tolerance. L'alpha existant
    est conserve pour les autres pixels. Renvoie une image RGBA.
    """
    rgba = image.convert("RGBA")
    if couleur is None:
        return rgba
    tolerance = max(0, min(255, int(tolerance)))
    r, g, b = (max(0, min(255, int(c))) for c in couleur)
    rgb = rgba.convert("RGB")
    taille = rgba.size
    dr = ImageChops.difference(
        rgb.getchannel("R"), Image.new("L", taille, r)
    )
    dg = ImageChops.difference(
        rgb.getchannel("G"), Image.new("L", taille, g)
    )
    db = ImageChops.difference(
        rgb.getchannel("B"), Image.new("L", taille, b)
    )
    ecart = ImageChops.lighter(ImageChops.lighter(dr, dg), db)
    # 0 = fond transparent, 255 = pixel conserve
    masque = ecart.point(lambda v: 0 if v <= tolerance else 255)
    alpha = ImageChops.multiply(rgba.getchannel("A"), masque)
    rgba.putalpha(alpha)
    return rgba


def normaliser_image(image16, cible_v=CIBLE_V_DEFAUT, gain_impose=None):
    """Normalise une image RGB 16x16 selon la valeur HSV V moyenne.

    Les pixels allumes sont ceux dont max(R,G,B) > 8. Un gain multiplicatif
    uniforme est applique aux canaux RGB (ecretage a 255) par dichotomie pour
    amener la moyenne de max(R,G,B) des pixels allumes a cible_v. Le fond noir
    reste noir.

    Si gain_impose est fourni, ce gain est applique tel quel sans recalcul
    (utilise pour appliquer a l'image detouree le gain calcule sur l'image de
    reference, afin que le retrait du fond ne modifie pas la colorimetrie).

    Renvoie (image_normalisee_16x16, statistiques).
    """
    cible_v = max(0.0, min(255.0, float(cible_v)))
    pixels = [image16.getpixel((x, y))
              for y in range(HAUTEUR) for x in range(LARGEUR)]
    allumes = [max(p) > 8 for p in pixels]
    indices = [i for i, actif in enumerate(allumes) if actif]

    def rendre(gain):
        resultat = []
        for (r, g, b), actif in zip(pixels, allumes):
            if actif:
                resultat.append((
                    min(255, int(r * gain + 0.5)),
                    min(255, int(g * gain + 0.5)),
                    min(255, int(b * gain + 0.5)),
                ))
            else:
                resultat.append((0, 0, 0))
        return resultat

    if not indices:
        noir = Image.new("RGB", (LARGEUR, HAUTEUR), (0, 0, 0))
        return noir, {
            "pixels_allumes": 0, "v_avant": 0.0, "v_apres": 0.0,
            "gain": 0.0, "cible_v": cible_v,
        }

    v_avant = sum(max(pixels[i]) for i in indices) / len(indices)

    if gain_impose is None:
        bas, haut = 0.01, 50.0
        for _ in range(60):
            milieu = (bas + haut) / 2.0
            essai = rendre(milieu)
            v = sum(max(essai[i]) for i in indices) / len(indices)
            if v < cible_v:
                bas = milieu
            else:
                haut = milieu
        gain = (bas + haut) / 2.0
    else:
        gain = max(0.0, float(gain_impose))
    resultat = rendre(gain)
    v_apres = sum(max(resultat[i]) for i in indices) / len(indices)

    image = Image.new("RGB", (LARGEUR, HAUTEUR))
    image.putdata(resultat)
    return image, {
        "pixels_allumes": len(indices),
        "v_avant": v_avant,
        "v_apres": v_apres,
        "gain": gain,
        "cible_v": cible_v,
    }


def redimensionner_16(source, cadrage="fit"):
    """Aplatit sur noir et redimensionne une source en image RGB 16x16."""
    rgb = aplatir_sur_noir(source)
    largeur, hauteur = rgb.size
    if largeur <= 0 or hauteur <= 0:
        raise ValueError("image source vide")

    if cadrage == "fill":
        return ImageOps.fit(rgb, (LARGEUR, HAUTEUR), method=LANCZOS)
    if cadrage == "stretch":
        return rgb.resize((LARGEUR, HAUTEUR), LANCZOS)
    # Ajustement en conservant les proportions, marges noires.
    echelle = min(LARGEUR / float(largeur), HAUTEUR / float(hauteur))
    nl = min(LARGEUR, max(1, int(round(largeur * echelle))))
    nh = min(HAUTEUR, max(1, int(round(hauteur * echelle))))
    redim = rgb.resize((nl, nh), LANCZOS)
    image16 = Image.new("RGB", (LARGEUR, HAUTEUR), (0, 0, 0))
    image16.paste(redim, ((LARGEUR - nl) // 2, (HAUTEUR - nh) // 2))
    return image16


def convertir_image(source, cible_v=CIBLE_V_DEFAUT, cadrage="fit",
                    couleur_fond=None, tolerance=30):
    """Recadre/redimensionne source en 16x16, retire le fond puis normalise.

    Si couleur_fond est fournie (tuple RGB), les pixels de cette couleur
    (a tolerance pres) deviennent transparents avant l'aplatissement sur noir.
    Le gain de normalisation est calcule sur l'image de reference AVANT
    detourage, puis applique a l'image detouree : retirer une couleur de fond
    ne modifie donc pas la luminosite ni la colorimetrie du motif.
    Renvoie (image_16x16_RGB, statistiques, octets_rgb888).
    """
    if couleur_fond is None:
        image16 = redimensionner_16(source, cadrage)
        normalisee, stats = normaliser_image(image16, cible_v)
        stats["detourage"] = False
    else:
        # Gain de reference calcule sur l'image telle quelle (fond compris),
        # independamment du choix de la couleur a rendre transparente.
        reference16 = redimensionner_16(source, cadrage)
        _, stats_ref = normaliser_image(reference16, cible_v)
        gain_reference = stats_ref["gain"]

        source_detouree = retirer_couleur(source, couleur_fond, tolerance)
        image16 = redimensionner_16(source_detouree, cadrage)
        normalisee, stats = normaliser_image(
            image16, cible_v, gain_impose=gain_reference
        )
        stats["detourage"] = True
        stats["gain_reference"] = gain_reference
        stats["v_avant_reference"] = stats_ref["v_avant"]
        stats["v_apres_reference"] = stats_ref["v_apres"]
    octets = normalisee.tobytes()
    if len(octets) != TAILLE_IMAGE:
        raise ValueError("taille RGB888 inattendue")
    stats["octets"] = len(octets)
    return normalisee, stats, octets


def nom_distant_depuis_chemin(chemin):
    """Propose un nom de fichier distant simple et sur : <base>.rgb."""
    base = Path(chemin).stem
    base = unicodedata.normalize("NFKD", base)
    base = base.encode("ascii", "ignore").decode("ascii").lower()
    base = re.sub(r"[^a-z0-9_-]+", "_", base).strip("_.-")
    if not base:
        base = "image"
    return base[:40] + ".rgb"


def nom_distant_valide(nom):
    """Verifie le meme format que le serveur OTA de l'ESP32."""
    return bool(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,39}\.rgb", nom)) \
        and ".." not in nom


# ---------------------------------------------------------------------------
# Transport HTTP OTA
# ---------------------------------------------------------------------------
class TransportOTA:
    """Client HTTP minimal vers ota_images.py sur l'ESP32."""

    def __init__(self, hote, port=80, timeout=4.0):
        self.hote = str(hote).strip()
        self.port = int(port)
        self.timeout = timeout
        if not self.hote:
            raise ErreurTransport("Adresse IP ou nom d'hote vide.")
        if not (1 <= self.port <= 65535):
            raise ErreurTransport("Port invalide (1 a 65535).")

    def _requete(self, methode, chemin, corps=None, entetes=None):
        connexion = http.client.HTTPConnection(
            self.hote, self.port, timeout=self.timeout
        )
        try:
            connexion.request(methode, chemin, body=corps,
                              headers=entetes or {})
            reponse = connexion.getresponse()
            donnees = reponse.read()
            statut = reponse.status
            type_contenu = reponse.getheader("Content-Type", "")
        except (OSError, http.client.HTTPException) as exc:
            raise ErreurTransport(
                "Impossible de joindre l'ESP32 sur %s:%d (%s). "
                "Verifie que le PC est connecte au WiFi de l'ESP32 ou au "
                "meme reseau, et que l'adresse/le port sont corrects."
                % (self.hote, self.port, exc)
            ) from exc
        finally:
            connexion.close()

        if not (200 <= statut < 300):
            message = "HTTP %d" % statut
            if "json" in type_contenu.lower() or donnees[:1] == b"{":
                try:
                    charge = json.loads(donnees.decode("utf-8"))
                    if isinstance(charge, dict) and charge.get("erreur"):
                        message += " : " + str(charge["erreur"])
                except (ValueError, UnicodeDecodeError):
                    pass
            raise ErreurTransport("L'ESP32 a refuse la requete (%s)." % message)
        return statut, type_contenu, donnees

    def _json(self, methode, chemin, corps=None, entetes=None):
        _, _, donnees = self._requete(methode, chemin, corps, entetes)
        try:
            charge = json.loads(donnees.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ErreurTransport("Reponse JSON invalide du serveur OTA.") from exc
        if not isinstance(charge, dict):
            raise ErreurTransport("Reponse inattendue du serveur OTA.")
        return charge

    def statut(self):
        return self._json("GET", "/api/status")

    def lister(self):
        charge = self._json("GET", "/api/images")
        fichiers = charge.get("fichiers", [])
        if not isinstance(fichiers, list):
            raise ErreurTransport("Liste de fichiers invalide.")
        return sorted(str(f) for f in fichiers)

    def televerser(self, nom, donnees):
        if len(donnees) != TAILLE_IMAGE:
            raise ErreurTransport("L'image doit contenir exactement 768 octets.")
        return self._json(
            "PUT", "/api/images/" + quote(nom, safe=""), corps=donnees,
            entetes={"Content-Type": "application/octet-stream",
                     "Content-Length": str(len(donnees))},
        )

    def supprimer(self, nom):
        return self._json("DELETE", "/api/images/" + quote(nom, safe=""))

    def telecharger(self, nom):
        _, _, donnees = self._requete(
            "GET", "/api/images/" + quote(nom, safe="")
        )
        if len(donnees) != TAILLE_IMAGE:
            raise ErreurTransport("Image telechargee de taille invalide.")
        return donnees


# ---------------------------------------------------------------------------
# Application tkinter
# ---------------------------------------------------------------------------
class Application(tk.Tk):
    def __init__(self, hote_defaut="192.168.1.26", port_defaut=80):
        super().__init__()
        self.title("Matrice de Noel 16x16 - Images ESP32 (OTA)")
        self.geometry("1220x860")
        self.minsize(1160, 780)
        self.configure(bg="#1b1b1f")

        self.image_source = None
        self.chemin_source = None
        self.image_convertie = None
        self.donnees_converties = None
        self.stats_conversion = None
        self.fichiers_distants = []

        # Outils de detourage : recadrage sur l'original et pipette de couleur
        self.zone_recadrage = None       # (x1, y1, x2, y2) en pixels source
        self.couleur_fond = None         # (r, g, b) ou None
        self.mode_outil = None           # None, "pipette" ou "recadrage"
        self._orig_rect = None           # (x0, y0, largeur, hauteur) affiches
        self._orig_taille = None         # (largeur, hauteur) source
        self._recadrage_depart = None    # (x, y) source pendant le glisser

        self.photo_originale = None
        self.photo_convertie = None

        self.var_hote = tk.StringVar(value=hote_defaut)
        self.var_port = tk.StringVar(value=str(port_defaut))
        self.var_connexion = tk.StringVar(value="Non connecte")
        self.var_nom_distant = tk.StringVar(value="")
        self.var_cadrage = tk.StringVar(value=list(CADRAGES.keys())[0])
        self.var_cible = tk.StringVar(value=str(int(CIBLE_V_DEFAUT)))
        self.var_info_source = tk.StringVar(value="Aucune image chargee")
        self.var_info_convertie = tk.StringVar(value="Apercu 16x16 x16")
        self.var_nb_images = tk.StringVar(value="0 fichier")
        self.var_message = tk.StringVar(
            value="Ouvre une image puis connecte-toi a l'ESP32 pour transferer."
        )
        self.var_tolerance = tk.StringVar(value="30")
        self.var_couleur_texte = tk.StringVar(value="Aucune")
        self.var_zone_texte = tk.StringVar(value="Aucune")
        self.var_outil_pipette = tk.IntVar(value=0)
        self.var_outil_recadrage = tk.IntVar(value=0)

        self._construire_interface()
        self._dessiner_original_vide()
        self._dessiner_convertie_vide()

    # -- construction de l'interface ---------------------------------------
    def _construire_interface(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background="#1b1b1f", foreground="#eeeeee")
        style.configure("TFrame", background="#1b1b1f")
        style.configure("TLabel", background="#1b1b1f", foreground="#eeeeee")
        style.configure("TLabelframe", background="#1b1b1f",
                        foreground="#f5c542")
        style.configure("TLabelframe.Label", background="#1b1b1f",
                        foreground="#f5c542", font=("TkDefaultFont", 10, "bold"))
        style.configure("TButton", padding=5)
        style.configure("Accent.TButton", foreground="#111111",
                        background="#f5c542")
        style.map("Accent.TButton",
                  background=[("active", "#ffd95e"), ("disabled", "#777777")])
        style.configure("TCombobox", fieldbackground="#2b2b31",
                        background="#2b2b31", foreground="#eeeeee")
        style.map("TCombobox",
                  fieldbackground=[("readonly", "#2b2b31")],
                  foreground=[("readonly", "#eeeeee")],
                  selectbackground=[("readonly", "#2b2b31")],
                  selectforeground=[("readonly", "#eeeeee")])
        style.configure("TEntry", fieldbackground="#2b2b31",
                        foreground="#eeeeee")
        style.configure("TSpinbox", fieldbackground="#2b2b31",
                        foreground="#eeeeee")

        # Barre de connexion
        cadre_connexion = ttk.LabelFrame(
            self, text="Connexion WiFi OTA vers l'ESP32", padding=8
        )
        cadre_connexion.pack(fill="x", padx=12, pady=(10, 6))

        ttk.Label(cadre_connexion, text="Adresse IP / hote :").pack(
            side="left", padx=(0, 4)
        )
        entree_hote = ttk.Entry(
            cadre_connexion, textvariable=self.var_hote, width=18
        )
        entree_hote.pack(side="left", padx=(0, 10))
        entree_hote.bind("<Return>", lambda e: self.action_connecter())

        ttk.Label(cadre_connexion, text="Port :").pack(
            side="left", padx=(0, 4)
        )
        entree_port = ttk.Entry(
            cadre_connexion, textvariable=self.var_port, width=6
        )
        entree_port.pack(side="left", padx=(0, 12))
        entree_port.bind("<Return>", lambda e: self.action_connecter())

        self.btn_connecter = ttk.Button(
            cadre_connexion, text="Se connecter / Tester",
            style="Accent.TButton", command=self.action_connecter,
        )
        self.btn_connecter.pack(side="left", padx=(0, 12))

        self.label_connexion = tk.Label(
            cadre_connexion, textvariable=self.var_connexion,
            bg="#1b1b1f", fg="#ff8a80", anchor="w",
        )
        self.label_connexion.pack(side="left", fill="x", expand=True)

        # Corps principal : 3 colonnes
        corps = ttk.Frame(self)
        corps.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        corps.columnconfigure(0, weight=1)
        corps.columnconfigure(1, weight=1)
        corps.columnconfigure(2, weight=0)

        # Colonne gauche : original
        cadre_orig = ttk.LabelFrame(corps, text="Image originale", padding=8)
        cadre_orig.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self.canvas_orig = tk.Canvas(
            cadre_orig, width=300, height=300, bg="#2a2a30",
            highlightthickness=1, highlightbackground="#44444c",
        )
        self.canvas_orig.pack(pady=(0, 6))
        self.canvas_orig.bind("<ButtonPress-1>", self._clic_original)
        self.canvas_orig.bind("<B1-Motion>", self._glisser_original)
        self.canvas_orig.bind("<ButtonRelease-1>", self._relacher_original)
        ttk.Label(cadre_orig, textvariable=self.var_info_source,
                  wraplength=300).pack(anchor="w", pady=(0, 6))

        self.btn_ouvrir = ttk.Button(
            cadre_orig, text="Ouvrir une image...", command=self.action_ouvrir
        )
        self.btn_ouvrir.pack(fill="x", pady=(0, 8))

        options = ttk.Frame(cadre_orig)
        options.pack(fill="x")
        ttk.Label(options, text="Cadrage :").pack(side="left", padx=(0, 4))
        combo = ttk.Combobox(
            options, textvariable=self.var_cadrage,
            values=list(CADRAGES.keys()), state="readonly", width=29,
        )
        combo.pack(side="left", fill="x", expand=True)
        combo.bind("<<ComboboxSelected>>", lambda e: self.action_convertir())

        options2 = ttk.Frame(cadre_orig)
        options2.pack(fill="x", pady=(6, 0))
        ttk.Label(options2, text="Luminosite cible V (1-255) :").pack(
            side="left", padx=(0, 4)
        )
        self.spin_cible = ttk.Spinbox(
            options2, from_=1, to=255, increment=1, width=6,
            textvariable=self.var_cible, command=self.action_convertir,
        )
        self.spin_cible.pack(side="left")
        self.spin_cible.bind("<Return>", lambda e: self.action_convertir())
        self.spin_cible.bind("<FocusOut>", lambda e: self.action_convertir())
        ttk.Label(options2, text="(defaut 185)").pack(side="left", padx=(6, 0))

        ttk.Separator(cadre_orig).pack(fill="x", pady=(8, 4))
        ttk.Label(cadre_orig, text="Detourage de l'image originale",
                  foreground="#f5c542", font=("TkDefaultFont", 9, "bold")).pack(
            anchor="w", pady=(0, 2)
        )
        outils = ttk.Frame(cadre_orig)
        outils.pack(fill="x")
        self.chk_pipette = ttk.Checkbutton(
            outils, text="Pipette (cliquer sur l'image)",
            variable=self.var_outil_pipette,
            command=lambda: self._choisir_outil("pipette"),
        )
        self.chk_pipette.pack(side="left")
        self.chk_recadrage = ttk.Checkbutton(
            outils, text="Recadrer (glisser un rectangle)",
            variable=self.var_outil_recadrage,
            command=lambda: self._choisir_outil("recadrage"),
        )
        self.chk_recadrage.pack(side="left", padx=(8, 0))

        ligne_couleur = ttk.Frame(cadre_orig)
        ligne_couleur.pack(fill="x", pady=(4, 0))
        ttk.Label(ligne_couleur, text="Couleur de fond :").pack(side="left")
        self.swatch_couleur = tk.Label(
            ligne_couleur, text="  ", width=3, bg="#44444c",
            relief="solid", borderwidth=1,
        )
        self.swatch_couleur.pack(side="left", padx=(4, 4))
        ttk.Label(ligne_couleur,
                  textvariable=self.var_couleur_texte).pack(side="left")
        self.btn_effacer_couleur = ttk.Button(
            ligne_couleur, text="Retirer", width=8,
            command=self._effacer_couleur,
        )
        self.btn_effacer_couleur.pack(side="right")

        ligne_tolerance = ttk.Frame(cadre_orig)
        ligne_tolerance.pack(fill="x", pady=(4, 0))
        ttk.Label(ligne_tolerance, text="Tolerance couleur :").pack(side="left")
        self.spin_tolerance = ttk.Spinbox(
            ligne_tolerance, from_=0, to=255, increment=1, width=5,
            textvariable=self.var_tolerance,
            command=self._changer_tolerance,
        )
        self.spin_tolerance.pack(side="left", padx=(4, 0))
        self.spin_tolerance.bind("<Return>", lambda e: self._changer_tolerance())
        self.spin_tolerance.bind("<FocusOut>", lambda e: self._changer_tolerance())
        ttk.Label(ligne_tolerance, text="(0-255)").pack(side="left", padx=(4, 0))
        self.btn_annuler_recadrage = ttk.Button(
            ligne_tolerance, text="Annuler recadrage",
            command=self._annuler_recadrage,
        )
        self.btn_annuler_recadrage.pack(side="right")
        ttk.Label(cadre_orig, textvariable=self.var_zone_texte,
                  foreground="#b8b8c2", wraplength=300).pack(
            anchor="w", pady=(4, 0)
        )

        # Colonne centrale : image convertie
        cadre_conv = ttk.LabelFrame(
            corps, text="Image convertie pour la matrice (16x16)", padding=8
        )
        cadre_conv.grid(row=0, column=1, sticky="nsew", padx=(0, 6))

        self.canvas_conv = tk.Canvas(
            cadre_conv, width=300, height=300, bg="#111114",
            highlightthickness=1, highlightbackground="#44444c",
        )
        self.canvas_conv.pack(pady=(0, 6))
        ttk.Label(cadre_conv, textvariable=self.var_info_convertie,
                  wraplength=300, justify="left").pack(anchor="w", pady=(0, 6))

        ttk.Label(cadre_conv, text="Nom du fichier sur l'ESP32 (.rgb) :").pack(
            anchor="w"
        )
        self.entree_nom = ttk.Entry(
            cadre_conv, textvariable=self.var_nom_distant
        )
        self.entree_nom.pack(fill="x", pady=(2, 6))

        ttk.Separator(cadre_conv).pack(fill="x", pady=6)
        ttk.Label(
            cadre_conv,
            text="Conversion : recadrage eventuel, couleur de fond retiree, "
                 "redimensionnement 16x16 (LANCZOS, fond noir), normalisation "
                 "du gain pour une valeur V moyenne cible des pixels allumes, "
                 "export RGB888 brut de 768 octets.",
            wraplength=300, foreground="#b8b8c2", justify="left",
        ).pack(anchor="w")

        # Colonne droite : repertoire ESP32
        cadre_esp = ttk.LabelFrame(
            corps, text="Repertoire /images de l'ESP32", padding=8
        )
        cadre_esp.grid(row=0, column=2, sticky="nsew")

        entete_esp = ttk.Frame(cadre_esp)
        entete_esp.pack(fill="x", pady=(0, 4))
        ttk.Label(entete_esp, text="Fichiers distants :").pack(side="left")
        ttk.Label(entete_esp, textvariable=self.var_nb_images,
                  foreground="#f5c542").pack(side="right")

        liste_cadre = ttk.Frame(cadre_esp)
        liste_cadre.pack(fill="both", expand=True)
        self.liste_esp = tk.Listbox(
            liste_cadre, selectmode=tk.EXTENDED, width=30, height=15,
            bg="#25252b", fg="#eeeeee", selectbackground="#f5c542",
            selectforeground="#111111", activestyle="none",
            highlightthickness=0, exportselection=False,
        )
        barre = ttk.Scrollbar(
            liste_cadre, orient="vertical", command=self.liste_esp.yview
        )
        self.liste_esp.configure(yscrollcommand=barre.set)
        self.liste_esp.pack(side="left", fill="both", expand=True)
        barre.pack(side="right", fill="y")
        self.liste_esp.bind("<<ListboxSelect>>", self._maj_boutons)

        boutons_esp = ttk.Frame(cadre_esp)
        boutons_esp.pack(fill="x", pady=(8, 0))
        self.btn_rafraichir = ttk.Button(
            boutons_esp, text="Rafraichir la liste",
            command=self.action_rafraichir,
        )
        self.btn_rafraichir.pack(fill="x", pady=(0, 4))
        self.btn_transferer = ttk.Button(
            boutons_esp, text="Transferer l'image vers l'ESP32",
            style="Accent.TButton", command=self.action_transferer,
        )
        self.btn_transferer.pack(fill="x", pady=(0, 4))
        self.btn_supprimer = ttk.Button(
            boutons_esp, text="Supprimer le(s) fichier(s) selectionne(s)",
            command=self.action_supprimer,
        )
        self.btn_supprimer.pack(fill="x")
        self._maj_boutons()

        # Barre de statut
        cadre_statut = tk.Frame(self, bg="#111114", height=30)
        cadre_statut.pack(fill="x", side="bottom")
        self.label_message = tk.Label(
            cadre_statut, textvariable=self.var_message,
            bg="#111114", fg="#d8d8df", anchor="w", padx=10, pady=6,
        )
        self.label_message.pack(fill="x")
        self._maj_outils()

    # -- utilitaires d'affichage -------------------------------------------
    def afficher_message(self, texte, erreur=False):
        self.var_message.set(texte)
        self.label_message.configure(fg="#ff8a80" if erreur else "#9be59b")

    def _maj_boutons(self, _event=None):
        if self.donnees_converties is None:
            self.btn_transferer.state(["disabled"])
        else:
            self.btn_transferer.state(["!disabled"])
        selection = self.liste_esp.curselection()
        if selection:
            self.btn_supprimer.state(["!disabled"])
        else:
            self.btn_supprimer.state(["disabled"])

    def _maj_outils(self):
        if self.couleur_fond is None:
            self.btn_effacer_couleur.state(["disabled"])
            self.var_couleur_texte.set("Aucune")
            self.swatch_couleur.configure(bg="#44444c")
        else:
            self.btn_effacer_couleur.state(["!disabled"])
            r, g, b = self.couleur_fond
            self.var_couleur_texte.set("#%02X%02X%02X" % (r, g, b))
            self.swatch_couleur.configure(bg="#%02x%02x%02x" % (r, g, b))
        if self.zone_recadrage is None:
            self.btn_annuler_recadrage.state(["disabled"])
            self.var_zone_texte.set("Recadrage : aucun (image entiere)")
        else:
            self.btn_annuler_recadrage.state(["!disabled"])
            x1, y1, x2, y2 = self.zone_recadrage
            self.var_zone_texte.set(
                "Recadrage : (%d,%d) -> (%d,%d) - %d x %d px"
                % (x1, y1, x2, y2, x2 - x1, y2 - y1)
            )

    def _desactiver_outils(self):
        self.var_outil_pipette.set(0)
        self.var_outil_recadrage.set(0)
        self.mode_outil = None
        self._recadrage_depart = None
        self.canvas_orig.configure(cursor="")

    def _choisir_outil(self, outil):
        if self.image_source is None:
            self.var_outil_pipette.set(0)
            self.var_outil_recadrage.set(0)
            self.mode_outil = None
            self.afficher_message(
                "Ouvre d'abord une image originale.", erreur=True
            )
            return
        if outil == "pipette":
            if self.var_outil_pipette.get():
                self.var_outil_recadrage.set(0)
                self.mode_outil = "pipette"
                self._recadrage_depart = None
                self._dessiner_selection()
                self.canvas_orig.configure(cursor="crosshair")
                self.afficher_message(
                    "Pipette active : clique sur l'image originale pour "
                    "choisir la couleur a rendre transparente."
                )
            elif self.mode_outil == "pipette":
                self.mode_outil = None
                self.canvas_orig.configure(cursor="")
        elif outil == "recadrage":
            if self.var_outil_recadrage.get():
                self.var_outil_pipette.set(0)
                self.mode_outil = "recadrage"
                self.canvas_orig.configure(cursor="crosshair")
                self.afficher_message(
                    "Recadrage actif : glisse un rectangle sur l'image originale."
                )
            elif self.mode_outil == "recadrage":
                self.mode_outil = None
                self._recadrage_depart = None
                self.canvas_orig.configure(cursor="")
                self._dessiner_selection()

    def _canvas_vers_source(self, cx, cy, borner=False):
        if self._orig_rect is None or self._orig_taille is None:
            return None
        x0, y0, nl, nh = self._orig_rect
        largeur, hauteur = self._orig_taille
        if borner:
            cx = max(x0, min(x0 + nl - 1, cx))
            cy = max(y0, min(y0 + nh - 1, cy))
        elif not (x0 <= cx < x0 + nl and y0 <= cy < y0 + nh):
            return None
        sx = int((cx - x0) * largeur / float(nl))
        sy = int((cy - y0) * hauteur / float(nh))
        sx = max(0, min(largeur - 1, sx))
        sy = max(0, min(hauteur - 1, sy))
        return sx, sy

    def _source_vers_canvas(self, sx, sy):
        x0, y0, nl, nh = self._orig_rect
        largeur, hauteur = self._orig_taille
        return (x0 + sx * nl / float(largeur),
                y0 + sy * nh / float(hauteur))

    def _dessiner_selection(self, depart=None, fin=None):
        self.canvas_orig.delete("selection")
        if self._orig_rect is None or self._orig_taille is None:
            return
        if depart is not None and fin is not None:
            x1, y1, x2, y2 = depart[0], depart[1], fin[0], fin[1]
        elif self.zone_recadrage is not None:
            x1, y1, x2, y2 = self.zone_recadrage
            # La zone est en coordonnees source exclusives en fin : on vise
            # le coin bas-droit du dernier pixel inclus.
            x2 -= 1
            y2 -= 1
        else:
            return
        px1, py1 = self._source_vers_canvas(x1, y1)
        px2, py2 = self._source_vers_canvas(x2, y2)
        self.canvas_orig.create_rectangle(
            min(px1, px2), min(py1, py2), max(px1, px2), max(py1, py2),
            outline="#f5c542", width=2, tags="selection",
        )

    def _clic_original(self, event):
        if self.image_source is None:
            return
        if self.mode_outil == "pipette":
            src = self._canvas_vers_source(event.x, event.y)
            if src is None:
                self.afficher_message(
                    "Clique a l'interieur de l'image originale.", erreur=True
                )
                return
            sx, sy = src
            r, g, b, a = self.image_source.convert("RGBA").getpixel((sx, sy))
            if a == 0:
                self.afficher_message(
                    "Ce pixel est deja transparent : choisis une couleur sur le fond.",
                    erreur=True,
                )
                return
            self.couleur_fond = (r, g, b)
            self._desactiver_outils()
            self._maj_outils()
            self.action_convertir(auto=True)
            self.afficher_message(
                "Couleur de fond selectionnee : #%02X%02X%02X. "
                "Ajuste la tolerance si besoin." % (r, g, b)
            )
            return
        if self.mode_outil == "recadrage":
            src = self._canvas_vers_source(event.x, event.y)
            if src is None:
                self.afficher_message(
                    "Commence le recadrage a l'interieur de l'image originale.",
                    erreur=True,
                )
                return
            self._recadrage_depart = src
            self._dessiner_selection(src, src)

    def _glisser_original(self, event):
        if self.mode_outil != "recadrage" or self._recadrage_depart is None:
            return
        src = self._canvas_vers_source(event.x, event.y, borner=True)
        if src is not None:
            self._dessiner_selection(self._recadrage_depart, src)

    def _relacher_original(self, event):
        if self.mode_outil != "recadrage" or self._recadrage_depart is None:
            return
        src = self._canvas_vers_source(event.x, event.y, borner=True)
        depart = self._recadrage_depart
        self._recadrage_depart = None
        if src is None or self._orig_taille is None:
            self._dessiner_selection()
            return
        largeur, hauteur = self._orig_taille
        x1 = max(0, min(depart[0], src[0]))
        x2 = min(largeur, max(depart[0], src[0]) + 1)
        y1 = max(0, min(depart[1], src[1]))
        y2 = min(hauteur, max(depart[1], src[1]) + 1)
        if x2 - x1 < 2 or y2 - y1 < 2:
            self.afficher_message(
                "Zone de recadrage trop petite (2 x 2 pixels minimum).",
                erreur=True,
            )
            self._dessiner_selection()
            return
        self.zone_recadrage = (x1, y1, x2, y2)
        self._desactiver_outils()
        self._maj_outils()
        self._dessiner_selection()
        self.action_convertir(auto=True)
        self.afficher_message(
            "Recadrage applique : (%d,%d) -> (%d,%d), %d x %d px."
            % (x1, y1, x2, y2, x2 - x1, y2 - y1)
        )

    def _annuler_recadrage(self):
        self.zone_recadrage = None
        if self.mode_outil == "recadrage":
            self._desactiver_outils()
        self._maj_outils()
        self._dessiner_selection()
        if self.image_source is not None:
            self.action_convertir(auto=True)
        self.afficher_message("Recadrage annule : image originale entiere.")

    def _effacer_couleur(self):
        self.couleur_fond = None
        if self.mode_outil == "pipette":
            self._desactiver_outils()
        self._maj_outils()
        if self.image_source is not None:
            self.action_convertir(auto=True)
        self.afficher_message("Couleur de fond retiree.")

    def _lire_tolerance(self):
        try:
            valeur = int(self.var_tolerance.get().strip())
        except ValueError:
            raise ValueError("La tolerance doit etre un entier entre 0 et 255.")
        if not (0 <= valeur <= 255):
            raise ValueError("La tolerance doit etre comprise entre 0 et 255.")
        return valeur

    def _changer_tolerance(self):
        try:
            tolerance = self._lire_tolerance()
        except ValueError as exc:
            self.afficher_message(str(exc), erreur=True)
            return
        if self.couleur_fond is not None and self.image_source is not None:
            self.action_convertir(auto=True)
            r, g, b = self.couleur_fond
            self.afficher_message(
                "Couleur de fond #%02X%02X%02X : tolerance %d "
                "(ecart maximal par canal RGB)." % (r, g, b, tolerance)
            )

    def _dessiner_original_vide(self):
        self._orig_rect = None
        self._orig_taille = None
        self.canvas_orig.delete("all")
        self.canvas_orig.create_text(
            150, 150, text="Aucune image chargee",
            fill="#8a8a96", font=("TkDefaultFont", 11),
        )

    def _dessiner_convertie_vide(self):
        self.canvas_conv.delete("all")
        self.canvas_conv.create_text(
            150, 150, text="Apercu 16x16",
            fill="#777780", font=("TkDefaultFont", 11),
        )

    def _dessiner_original(self, image):
        taille = 300
        # Damier pour visualiser la transparence
        damier = Image.new("RGB", (taille, taille), (52, 52, 58))
        px = damier.load()
        case = 12
        for y in range(taille):
            for x in range(taille):
                if ((x // case) + (y // case)) % 2 == 0:
                    px[x, y] = (72, 72, 80)
        rgba = image.convert("RGBA")
        largeur, hauteur = rgba.size
        marge = 6
        echelle = min((taille - 2 * marge) / float(largeur),
                      (taille - 2 * marge) / float(hauteur))
        nl = max(1, int(round(largeur * echelle)))
        nh = max(1, int(round(hauteur * echelle)))
        x0 = (taille - nl) // 2
        y0 = (taille - nh) // 2
        redim = rgba.resize((nl, nh), LANCZOS)
        fond = damier.convert("RGBA")
        fond.alpha_composite(redim, (x0, y0))
        self.photo_originale = ImageTk.PhotoImage(fond.convert("RGB"))
        self._orig_taille = (largeur, hauteur)
        self._orig_rect = (x0, y0, nl, nh)
        self.canvas_orig.delete("all")
        self.canvas_orig.create_image(taille // 2, taille // 2,
                                      image=self.photo_originale)
        self._dessiner_selection()

    def _dessiner_convertie(self, image16):
        taille = 300
        fond = Image.new("RGB", (taille, taille), (17, 17, 20))
        agrandie = image16.resize(
            (LARGEUR * 16, HAUTEUR * 16), NEAREST
        )
        fond.paste(agrandie, ((taille - LARGEUR * 16) // 2,
                              (taille - HAUTEUR * 16) // 2))
        self.photo_convertie = ImageTk.PhotoImage(fond)
        self.canvas_conv.delete("all")
        self.canvas_conv.create_image(taille // 2, taille // 2,
                                      image=self.photo_convertie)
        # Cadre autour de la zone 16x16
        x0 = (taille - LARGEUR * 16) // 2
        self.canvas_conv.create_rectangle(
            x0, x0, x0 + LARGEUR * 16 - 1, x0 + HAUTEUR * 16 - 1,
            outline="#44444c",
        )

    # -- conversion --------------------------------------------------------
    def action_ouvrir(self):
        chemin = filedialog.askopenfilename(
            title="Choisir une image a convertir",
            filetypes=[
                ("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"),
                ("Tous les fichiers", "*.*"),
            ],
        )
        if not chemin:
            return
        try:
            with Image.open(chemin) as img:
                try:
                    img.seek(0)
                except EOFError:
                    pass
                img.load()
                image = ImageOps.exif_transpose(img).copy()
        except Exception as exc:
            messagebox.showerror(
                "Erreur de lecture",
                "Impossible d'ouvrir cette image :\n%s" % exc,
            )
            return

        self.chemin_source = chemin
        self.image_source = image
        self.zone_recadrage = None
        self.couleur_fond = None
        self._desactiver_outils()
        self._maj_outils()
        self.var_nom_distant.set(nom_distant_depuis_chemin(chemin))
        self._dessiner_original(image)
        self.var_info_source.set(
            "%s - %d x %d px (%s)" % (
                Path(chemin).name, image.width, image.height,
                image.mode,
            )
        )
        self.action_convertir(auto=True)
        self.afficher_message(
            "Image chargee : %s. Utilise la pipette ou le recadrage si besoin."
            % Path(chemin).name
        )

    def _lire_cible(self):
        texte = self.var_cible.get().strip().replace(",", ".")
        try:
            valeur = float(texte)
        except ValueError:
            raise ValueError("La luminosite cible doit etre un nombre entre 1 et 255.")
        if not (1.0 <= valeur <= 255.0):
            raise ValueError("La luminosite cible doit etre comprise entre 1 et 255.")
        return valeur

    def action_convertir(self, auto=False):
        if self.image_source is None:
            if not auto:
                messagebox.showinfo(
                    "Aucune image",
                    "Ouvre d'abord une image source avec « Ouvrir une image... ».",
                )
            return
        try:
            cible = self._lire_cible()
        except ValueError as exc:
            if not auto:
                messagebox.showerror("Valeur invalide", str(exc))
            return
        mode = CADRAGES.get(self.var_cadrage.get(), "fit")
        tolerance = 30
        if self.couleur_fond is not None:
            try:
                tolerance = self._lire_tolerance()
            except ValueError as exc:
                if not auto:
                    messagebox.showerror("Valeur invalide", str(exc))
                return
        source = self.image_source
        if self.zone_recadrage is not None:
            source = source.crop(self.zone_recadrage)
        try:
            image16, stats, octets = convertir_image(
                source, cible, mode,
                couleur_fond=self.couleur_fond, tolerance=tolerance,
            )
        except Exception as exc:
            messagebox.showerror("Erreur de conversion", str(exc))
            return

        self.image_convertie = image16
        self.donnees_converties = octets
        self.stats_conversion = stats
        self._dessiner_convertie(image16)
        lignes = [
            "16 x 16 px - %d octets RGB888" % stats["octets"],
            "Pixels allumes : %d / 256" % stats["pixels_allumes"],
        ]
        if stats.get("detourage"):
            lignes.append(
                "V moyenne motif visible : %.1f -> %.1f"
                % (stats["v_avant"], stats["v_apres"])
            )
            lignes.append(
                "Normalisation sur image de reference : V %.1f -> %.1f "
                "(gain x%.3f)"
                % (
                    stats["v_avant_reference"],
                    stats["v_apres_reference"],
                    stats["gain_reference"],
                )
            )
        else:
            lignes.append(
                "V moyenne : %.1f -> %.1f (gain x%.3f)"
                % (stats["v_avant"], stats["v_apres"], stats["gain"])
            )
        if self.couleur_fond is not None:
            r, g, b = self.couleur_fond
            lignes.append(
                "Fond retire : #%02X%02X%02X (tolerance %d)"
                % (r, g, b, tolerance)
            )
        if self.zone_recadrage is not None:
            x1, y1, x2, y2 = self.zone_recadrage
            lignes.append(
                "Zone recadree : %d x %d px" % (x2 - x1, y2 - y1)
            )
        self.var_info_convertie.set("\n".join(lignes))
        self._maj_boutons()
        if not auto:
            self.afficher_message(
                "Image convertie : %d octets RGB888, V moyenne %.1f."
                % (stats["octets"], stats["v_apres"])
            )

    # -- connexion et repertoire distant ----------------------------------
    def _transport(self):
        try:
            port = int(self.var_port.get().strip())
        except ValueError:
            raise ErreurTransport("Port invalide (nombre entier attendu).")
        return TransportOTA(self.var_hote.get(), port)

    def _appliquer_liste(self, fichiers, selection=None):
        self.fichiers_distants = list(fichiers)
        self.liste_esp.delete(0, tk.END)
        for nom in self.fichiers_distants:
            self.liste_esp.insert(tk.END, nom)
        self.var_nb_images.set(
            "%d fichier%s" % (
                len(self.fichiers_distants),
                "s" if len(self.fichiers_distants) > 1 else "",
            )
        )
        if selection and selection in self.fichiers_distants:
            idx = self.fichiers_distants.index(selection)
            self.liste_esp.selection_set(idx)
            self.liste_esp.see(idx)
        self._maj_boutons()

    def _executer(self, description, fonction):
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            return fonction()
        except ErreurTransport as exc:
            self._statut_deconnecte()
            self.afficher_message(str(exc), erreur=True)
            messagebox.showerror("Erreur de communication", str(exc))
            return None
        finally:
            self.configure(cursor="")

    def _statut_deconnecte(self):
        self.var_connexion.set("Non connecte")
        self.label_connexion.configure(fg="#ff8a80")

    def action_connecter(self):
        transport = None
        try:
            transport = self._transport()
        except ErreurTransport as exc:
            messagebox.showerror("Connexion", str(exc))
            return

        def operation():
            statut = transport.statut()
            fichiers = transport.lister()
            return statut, fichiers

        resultat = self._executer("Connexion...", operation)
        if resultat is None:
            return
        statut, fichiers = resultat
        self._appliquer_liste(fichiers)
        mode = str(statut.get("mode", "?")).upper()
        adresse = statut.get("adresse") or transport.hote
        port = statut.get("port", transport.port)
        self.var_connexion.set(
            "Connecte - mode %s - %s:%s - %d image(s)"
            % (mode, adresse, port, len(fichiers))
        )
        self.label_connexion.configure(fg="#9be59b")
        self.afficher_message(
            "Connecte a l'ESP32 : %d image(s) dans /images." % len(fichiers)
        )

    def action_rafraichir(self):
        try:
            transport = self._transport()
        except ErreurTransport as exc:
            messagebox.showerror("Connexion", str(exc))
            return
        selection = None
        curseur = self.liste_esp.curselection()
        if curseur:
            selection = self.liste_esp.get(curseur[0])

        fichiers = self._executer("Rafraichissement...", transport.lister)
        if fichiers is None:
            return
        self._appliquer_liste(fichiers, selection)
        self.afficher_message(
            "Liste du dossier /images actualisee : %d fichier(s)." % len(fichiers)
        )

    def action_transferer(self):
        if self.image_source is None or self.donnees_converties is None:
            messagebox.showinfo(
                "Aucune image",
                "Ouvre et convertis une image avant de la transferer.",
            )
            return
        nom = self.var_nom_distant.get().strip()
        if not nom_distant_valide(nom):
            messagebox.showerror(
                "Nom invalide",
                "Le nom distant doit se terminer par .rgb et ne contenir que "
                "des lettres, chiffres, points, tirets ou underscores "
                "(40 caracteres max avant .rgb).\nExemple : pere_noel.rgb",
            )
            return
        try:
            transport = self._transport()
        except ErreurTransport as exc:
            messagebox.showerror("Connexion", str(exc))
            return
        donnees = bytes(self.donnees_converties)

        def operation():
            distants = transport.lister()
            if nom in distants:
                if not messagebox.askyesno(
                    "Remplacer un fichier",
                    "Le fichier %s existe deja sur l'ESP32.\n"
                    "Veux-tu le remplacer ?" % nom,
                ):
                    return None
            reponse = transport.televerser(nom, donnees)
            fichiers = transport.lister()
            return reponse, fichiers

        resultat = self._executer("Transfert...", operation)
        if resultat is None:
            return
        reponse, fichiers = resultat
        self._appliquer_liste(fichiers, selection=nom)
        self.var_connexion.set(
            "Connecte - %d image(s)" % len(fichiers)
        )
        self.label_connexion.configure(fg="#9be59b")
        self.afficher_message(
            "Image transferee sur l'ESP32 : %s (%d octets). "
            "Le diaporama la prendra en compte a chaud."
            % (nom, reponse.get("octets", len(donnees)))
        )

    def action_supprimer(self):
        curseur = self.liste_esp.curselection()
        if not curseur:
            messagebox.showinfo(
                "Aucune selection",
                "Selectionne d'abord un ou plusieurs fichiers dans la liste.",
            )
            return
        noms = [self.liste_esp.get(i) for i in curseur]
        if len(noms) == 1:
            question = "Supprimer definitivement %s du dossier /images de l'ESP32 ?" % noms[0]
        else:
            question = (
                "Supprimer definitivement ces %d fichiers du dossier /images "
                "de l'ESP32 ?\n\n%s" % (len(noms), "\n".join(noms))
            )
        if not messagebox.askyesno("Confirmer la suppression", question):
            return
        try:
            transport = self._transport()
        except ErreurTransport as exc:
            messagebox.showerror("Connexion", str(exc))
            return

        def operation():
            supprimes = []
            erreurs = []
            for nom in noms:
                try:
                    transport.supprimer(nom)
                    supprimes.append(nom)
                except ErreurTransport as exc:
                    erreurs.append("%s : %s" % (nom, exc))
            try:
                fichiers = transport.lister()
            except ErreurTransport:
                fichiers = self.fichiers_distants
            return supprimes, erreurs, fichiers

        resultat = self._executer("Suppression...", operation)
        if resultat is None:
            return
        supprimes, erreurs, fichiers = resultat
        self._appliquer_liste(fichiers)
        if supprimes:
            self.var_connexion.set("Connecte - %d image(s)" % len(fichiers))
            self.label_connexion.configure(fg="#9be59b")
        if erreurs:
            self.afficher_message(
                "Supprimes : %d ; erreurs : %s"
                % (len(supprimes), " | ".join(erreurs)),
                erreur=True,
            )
            messagebox.showwarning(
                "Suppression partielle",
                "Fichiers supprimes : %s\n\nErreurs :\n%s"
                % (", ".join(supprimes) or "aucun", "\n".join(erreurs)),
            )
        else:
            self.afficher_message(
                "Supprime de l'ESP32 : %s. Le diaporama est mis a jour."
                % ", ".join(supprimes)
            )


def main():
    parseur = argparse.ArgumentParser(
        description="GUI de conversion et de gestion OTA des images 16x16 de l'ESP32."
    )
    parseur.add_argument(
        "--hote", default=os.environ.get("ESP32_HOST", "192.168.1.26"),
        help="Adresse IP ou nom de l'ESP32 (defaut : 192.168.1.26)",
    )
    parseur.add_argument(
        "--port", type=int, default=int(os.environ.get("ESP32_PORT", "80")),
        help="Port HTTP OTA de l'ESP32 (defaut : 80)",
    )
    args = parseur.parse_args()
    app = Application(args.hote, args.port)
    app.mainloop()


if __name__ == "__main__":
    main()
