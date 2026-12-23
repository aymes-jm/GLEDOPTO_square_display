# Diaporama des images de Noel 16x16 sur GLEDOPTO GL-C-016WL-D
# - matrice 16x16 WS2812B sur GPIO16, cablee en serpentin
# - les images RGB888 (768 octets) sont lues dans le dossier "images" de
#   l'ESP32 ; leur contenu peut etre modifie a chaud par WiFi (voir ota_images.py)
# - a chaque transition d'image : glissement horizontal (depuis la gauche ou
#   la droite), vertical (depuis le haut ou le bas) ou montee progressive de
#   la luminosite jusqu'au niveau nominal, en 0,3 s
# - bouton Function/Reset :
#     * appui court : +1 cran de luminosite (16 niveaux, max -> min)
#     * 2 appuis courts consecutifs : cycle de la pause entre images
#       3 s -> 2 s -> 1 s -> 0,5 s -> 3 s ...
#     * appui long : luminosite remise au minimum puis redemarrage du
#       diaporama depuis la premiere image
# - bouton Restart (non relie a l'ESP32) : redemarrage materiel ; main.py
#   relance le diaporama au demarrage. Le niveau est memorise dans niveau.txt
import os
import time
import random
from machine import Pin
import neopixel
import ota_images

LARGEUR = 16
HAUTEUR = 16
NOMBRE_LED = LARGEUR * HAUTEUR
BROCHE = 16
DOSSIER_IMAGES = "images"
TAILLE_IMAGE = LARGEUR * HAUTEUR * 3  # 768 octets RGB888

# Transitions entre images : duree totale 300 ms, une trame toutes les ~20 ms.
# La boucle d'animation s'arrete a 280 ms ; la preparation des tampons (~10 ms)
# et l'ecriture de la trame finale (~10 ms) completent la duree a ~300 ms.
TRANSITION_MS = 300
TRANSITION_BOUCLE_MS = 280
TRANSITION_PAS_MS = 20
EFFETS_TRANSITION = ("gauche", "droite", "haut", "bas", "fondu")
dernier_effet_transition = None

# Index de la chaine NeoPixel (cablage serpentin) pour chaque pixel logique
INDEX_CHAINE = tuple(
    y * LARGEUR + (LARGEUR - 1 - x if (y & 1) else x)
    for y in range(HAUTEUR) for x in range(LARGEUR)
)

# 16 paliers de luminosite, echelle logarithmique (geometrique) de 4 a 255 :
# chaque pas multiplie la luminosite par (255/4)^(1/15) ~= 1.319 (+32 %, ~2.4 dB)
NIVEAUX = (4, 5, 7, 9, 12, 16, 21, 28, 37, 48, 64, 84, 111, 147, 193, 255)
FICHIER_NIVEAU = "niveau.txt"

# Durees de pause entre images, cyclees par 2 appuis courts consecutifs
PAUSES_MS = (3000, 2000, 1000, 500)
pause_index = 0

ANTI_REBOND_MS = 30
SEUIL_APPUI_LONG_MS = 800
# Delai maximal entre le relachement d'un appui court et le debut du suivant
# pour que les deux appuis soient consideres comme consecutifs.
DELAI_DOUBLE_APPUI_MS = 450

# Bouton Function/Reset selon la revision du module :
# - modeles recents (micro PDM) : GPIO17 (hypothese par defaut)
# - anciens modeles (micro I2S) : GPIO0
# On surveille les deux entrees avec pull-up interne ; un appui met la
# ligne a l'etat bas.
BROCHES_BOUTON = (17, 0)

np = neopixel.NeoPixel(Pin(BROCHE), NOMBRE_LED)

# Ordre des canaux dans np.buf (sur WS2812/NeoPixel : GRB, soit (1, 0, 2)).
# Les octets ecrits directement dans np.buf doivent respecter cet ordre.
ORDRE_CANAUX = tuple(getattr(np, "ORDER", (0, 1, 2)))[:3]
if len(ORDRE_CANAUX) != 3:
    ORDRE_CANAUX = (0, 1, 2)


def charger_niveau():
    try:
        with open(FICHIER_NIVEAU) as f:
            n = int(f.read().strip())
        if 0 <= n < len(NIVEAUX):
            return n
    except (OSError, ValueError):
        pass
    return 0


def sauver_niveau(n):
    try:
        with open(FICHIER_NIVEAU, "w") as f:
            f.write(str(n))
    except OSError:
        pass


niveau = charger_niveau()
image_courante = None
transition_active = False

# Etat de detection des appuis courts consecutifs
clic_en_attente = False
second_clic = False
t_clic = 0


class Bouton:
    """Appui court / appui long avec anti-rebond.

    evenement() renvoie :
      - "debut" au debut d'un appui stable
      - "court" au relachement si l'appui est plus court que le seuil long
      - "long"  une seule fois des que le seuil d'appui long est atteint
      - None    sinon
    """

    def __init__(self, pin):
        self.pin = pin
        self.brut = pin.value()
        self.stable = self.brut
        self.t0 = time.ticks_ms()
        self.t_brut_appui = None
        self.debut_appui = None
        self.long_envoye = False

    def evenement(self):
        maintenant = time.ticks_ms()
        v = self.pin.value()
        if v != self.brut:
            self.brut = v
            self.t0 = maintenant
            if v == 0:
                self.t_brut_appui = maintenant

        if v != self.stable and time.ticks_diff(maintenant, self.t0) >= ANTI_REBOND_MS:
            self.stable = v
            if self.stable == 0:  # front descendant : debut d'appui
                self.debut_appui = maintenant
                self.long_envoye = False
                return "debut"
            else:  # relachement
                if self.debut_appui is not None and not self.long_envoye:
                    duree = time.ticks_diff(maintenant, self.debut_appui)
                    self.debut_appui = None
                    if duree < SEUIL_APPUI_LONG_MS:
                        return "court"
                    return "long"
                self.debut_appui = None

        # Appui maintenu : declenche l'appui long une seule fois
        if self.stable == 0 and self.debut_appui is not None and not self.long_envoye:
            if time.ticks_diff(maintenant, self.debut_appui) >= SEUIL_APPUI_LONG_MS:
                self.long_envoye = True
                return "long"

        return None


boutons = [Bouton(Pin(p, Pin.IN, Pin.PULL_UP)) for p in BROCHES_BOUTON]


def luminosite():
    return NIVEAUX[niveau] / 255.0


def creer_dossier_images():
    try:
        os.stat(DOSSIER_IMAGES)
    except OSError:
        try:
            os.mkdir(DOSSIER_IMAGES)
        except OSError:
            pass


def lister_images():
    """Liste triee des images .rgb valides (768 octets) du dossier images."""
    try:
        noms = [n for n in os.listdir(DOSSIER_IMAGES) if n.endswith(".rgb")]
    except OSError:
        return []
    noms.sort()
    valides = []
    for nom in noms:
        try:
            if os.stat(DOSSIER_IMAGES + "/" + nom)[6] == TAILLE_IMAGE:
                valides.append(nom)
        except OSError:
            pass
    return valides


def table_luminosite(valeur):
    """Table de conversion d'un canal 0..255 pour un niveau 0..255."""
    return bytes([(i * valeur) // 255 for i in range(256)])


def preparer_tampon(data, table):
    """Place les 768 octets RGB888 en ordre serpentin et ordre des canaux.

    data est en RGB888 logique ; np.buf attend l'ordre materiel des canaux
    (GRB sur WS2812, voir ORDRE_CANAUX) pour chaque pixel de la chaine.
    """
    tampon = bytearray(TAILLE_IMAGE)
    c0, c1, c2 = ORDRE_CANAUX
    for pos in range(NOMBRE_LED):
        i = pos * 3
        j = INDEX_CHAINE[pos] * 3
        tampon[j] = table[data[i + c0]]
        tampon[j + 1] = table[data[i + c1]]
        tampon[j + 2] = table[data[i + c2]]
    return tampon


def afficher_donnees(data):
    """Affiche 768 octets RGB888 (ordre logique) sur la matrice en serpentin."""
    table = table_luminosite(NIVEAUX[niveau])
    np.buf[:] = preparer_tampon(data, table)
    np.write()


def lire_image(nom):
    """Lit et valide les 768 octets RGB888 d'une image du dossier images."""
    with open(DOSSIER_IMAGES + "/" + nom, "rb") as f:
        data = f.read()
    if len(data) != TAILLE_IMAGE:
        raise ValueError("taille d'image invalide")
    return data


def afficher_image(nom):
    """Lit une image RGB888 dans le dossier images et l'affiche."""
    afficher_donnees(lire_image(nom))


def choisir_effet_transition():
    """Tire un effet au hasard sans reproduire deux fois de suite le meme."""
    global dernier_effet_transition
    while True:
        n = random.getrandbits(3)
        if n < len(EFFETS_TRANSITION):
            effet = EFFETS_TRANSITION[n]
            if effet != dernier_effet_transition:
                dernier_effet_transition = effet
                return effet


_NOIR = bytes(TAILLE_IMAGE)


def dessiner_frame(ancienne_buf, nouvelle_buf, effet, p):
    """Dessine une trame de transition a partir des tampons en ordre chaine.

    ancienne_buf et nouvelle_buf sont deux bytearray de 768 octets deja mis a
    l'echelle de la luminosite nominale. p va de 0.0 a 1.0.
    """
    cible = np.buf
    if effet == "fondu":
        if p <= 0.0:
            cible[:] = _NOIR
        elif p >= 1.0:
            cible[:] = nouvelle_buf
        else:
            facteur = int(p * 256.0 + 0.5)
            source = nouvelle_buf
            for i in range(TAILLE_IMAGE):
                cible[i] = (source[i] * facteur) >> 8
        np.write()
        return

    avance = int(p * LARGEUR + 0.5)
    if avance < 0:
        avance = 0
    elif avance > LARGEUR:
        avance = LARGEUR
    ecart = LARGEUR - avance
    ligne = LARGEUR * 3  # 48 octets par ligne

    if effet == "haut":
        # La nouvelle image glisse depuis le haut vers le bas.
        if avance:
            cible[0:avance * ligne] = nouvelle_buf[ecart * ligne:TAILLE_IMAGE]
        if ecart:
            cible[avance * ligne:TAILLE_IMAGE] = ancienne_buf[avance * ligne:TAILLE_IMAGE]
    elif effet == "bas":
        # La nouvelle image glisse depuis le bas vers le haut.
        if avance:
            cible[ecart * ligne:TAILLE_IMAGE] = nouvelle_buf[0:avance * ligne]
        if ecart:
            cible[0:ecart * ligne] = ancienne_buf[0:ecart * ligne]
    else:
        # Glissements horizontaux : chaque ligne paire est en ordre direct et
        # chaque ligne impaire en ordre inverse dans le tampon serpentin.
        for y in range(HAUTEUR):
            o = y * ligne
            if effet == "gauche":
                # La nouvelle image glisse depuis la gauche vers la droite.
                if y & 1:
                    if ecart:
                        cible[o:o + ecart * 3] = ancienne_buf[o:o + ecart * 3]
                    if avance:
                        cible[o + ecart * 3:o + ligne] = nouvelle_buf[o:o + avance * 3]
                else:
                    if avance:
                        cible[o:o + avance * 3] = nouvelle_buf[o + ecart * 3:o + ligne]
                    if ecart:
                        cible[o + avance * 3:o + ligne] = ancienne_buf[o + avance * 3:o + ligne]
            else:  # "droite" : glissement depuis la droite vers la gauche.
                if y & 1:
                    if avance:
                        cible[o:o + avance * 3] = nouvelle_buf[o + ecart * 3:o + ligne]
                    if ecart:
                        cible[o + avance * 3:o + ligne] = ancienne_buf[o + avance * 3:o + ligne]
                else:
                    if ecart:
                        cible[o:o + ecart * 3] = ancienne_buf[o:o + ecart * 3]
                    if avance:
                        cible[o + ecart * 3:o + ligne] = nouvelle_buf[o:o + avance * 3]
    np.write()


def animer_transition(ancienne, nouvelle, effet):
    """Anime le passage de ancienne a nouvelle pendant 300 ms.

    Renvoie True si un appui long demande le redemarrage du diaporama.
    Les boutons et le serveur OTA restent servis pendant l'animation.
    """
    global transition_active
    transition_active = True
    valeur = NIVEAUX[niveau]
    table = table_luminosite(valeur)
    # L'ancienne image est deja affichee dans np.buf au niveau courant.
    ancienne_buf = bytes(np.buf)
    nouvelle_buf = preparer_tampon(nouvelle, table)
    debut = time.ticks_ms()
    prochain = debut
    while True:
        maintenant = time.ticks_ms()
        ecoule = time.ticks_diff(maintenant, debut)
        if ecoule >= TRANSITION_BOUCLE_MS:
            break
        if traiter_boutons(maintenant):
            transition_active = False
            return True
        ota_images.servir()
        if NIVEAUX[niveau] != valeur:
            # La luminosite a change pendant l'animation : on refait les tampons.
            valeur = NIVEAUX[niveau]
            table = table_luminosite(valeur)
            ancienne_buf = preparer_tampon(ancienne, table)
            nouvelle_buf = preparer_tampon(nouvelle, table)
        p = ecoule / float(TRANSITION_BOUCLE_MS)
        dessiner_frame(ancienne_buf, nouvelle_buf, effet, p)
        prochain = time.ticks_add(prochain, TRANSITION_PAS_MS)
        attente = time.ticks_diff(prochain, time.ticks_ms())
        if attente > 0:
            time.sleep_ms(attente)
    # Trame finale : nouvelle image au niveau nominal.
    if NIVEAUX[niveau] != valeur:
        table = table_luminosite(NIVEAUX[niveau])
        nouvelle_buf = preparer_tampon(nouvelle, table)
    dessiner_frame(ancienne_buf, nouvelle_buf, effet, 1.0)
    transition_active = False
    return False


def rafraichir_image_courante():
    if transition_active:
        return
    if image_courante is not None:
        try:
            afficher_image(image_courante)
        except (OSError, ValueError):
            pass


def eteindre():
    np.fill((0, 0, 0))
    np.write()


def changer_luminosite():
    global niveau
    niveau = (niveau + 1) % len(NIVEAUX)  # max + appui -> revient au plus faible
    sauver_niveau(niveau)
    print("Luminosite", niveau + 1, "/", len(NIVEAUX), ":", NIVEAUX[niveau], "/ 255")
    rafraichir_image_courante()


def reinitialiser_luminosite():
    global niveau
    niveau = 0
    sauver_niveau(niveau)
    print("Luminosite remise au minimum:", niveau + 1, "/", len(NIVEAUX),
          ":", NIVEAUX[niveau], "/ 255")


def changer_pause():
    global pause_index
    pause_index = (pause_index + 1) % len(PAUSES_MS)
    print("Pause entre images:", PAUSES_MS[pause_index], "ms")


def bouton_brut_appuye():
    for b in boutons:
        if b.brut == 0:
            return True
    return False


def resoudre_clic_simple():
    global clic_en_attente, second_clic
    clic_en_attente = False
    second_clic = False
    changer_luminosite()


def traiter_boutons(maintenant=None):
    """Traite les appuis en cours.

    Un appui court seul n'est valide (luminosite +1) qu'a l'expiration du
    delai de double appui. Deux appuis courts consecutifs font defiler la
    pause entre images. Un appui long remet la luminosite au minimum.
    Renvoie True si un appui long demande le redemarrage du diaporama.
    """
    global clic_en_attente, second_clic, t_clic
    if maintenant is None:
        maintenant = time.ticks_ms()

    for b in boutons:
        ev = b.evenement()
        if ev == "debut":
            if clic_en_attente and not second_clic:
                t_appui = b.t_brut_appui
                if (t_appui is not None and
                        time.ticks_diff(t_appui, t_clic) <= DELAI_DOUBLE_APPUI_MS):
                    # Deuxieme appui commence dans le delai : on attend son
                    # relachement pour savoir s'il est court ou long.
                    second_clic = True
                else:
                    # Le delai est expire : le premier appui etait un appui simple.
                    resoudre_clic_simple()
        elif ev == "court":
            if second_clic:
                clic_en_attente = False
                second_clic = False
                changer_pause()
            else:
                clic_en_attente = True
                t_clic = maintenant
        elif ev == "long":
            clic_en_attente = False
            second_clic = False
            reinitialiser_luminosite()
            return True

    # Appui court isole : valider la luminosite apres le delai de double appui.
    if clic_en_attente and not second_clic:
        if (not bouton_brut_appuye() and
                time.ticks_diff(maintenant, t_clic) >= DELAI_DOUBLE_APPUI_MS):
            resoudre_clic_simple()

    return False


def attendre_image():
    """Affiche l'image courante pendant la pause choisie.

    Renvoie True si un appui long demande le redemarrage du diaporama.
    La pause est relue a chaque tour : un double appui la modifie
    immediatement pour l'image en cours.
    """
    debut = time.ticks_ms()
    while True:
        maintenant = time.ticks_ms()
        ota_images.servir()
        if traiter_boutons(maintenant):
            return True
        if time.ticks_diff(maintenant, debut) >= PAUSES_MS[pause_index]:
            return False
        time.sleep_ms(5)


def attendre_images():
    """Attend qu'au moins une image soit presente dans le dossier images.

    Continue de servir le bouton et le serveur OTA pendant l'attente.
    Renvoie True si un appui long demande le redemarrage du diaporama.
    """
    while True:
        maintenant = time.ticks_ms()
        ota_images.servir()
        if traiter_boutons(maintenant):
            return True
        if lister_images():
            return False
        time.sleep_ms(20)


def jouer_diaporama():
    """Affiche les images du dossier images en boucle ; relit le dossier a chaud."""
    global image_courante
    print("Luminosite initiale:", niveau + 1, "/", len(NIVEAUX), ":", NIVEAUX[niveau], "/ 255")
    derniere_liste = None
    donnees_precedentes = None
    while True:
        fichiers = lister_images()
        if fichiers != derniere_liste:
            if fichiers:
                print("Images dans", DOSSIER_IMAGES, ":", len(fichiers), fichiers)
            else:
                print("Aucune image dans", DOSSIER_IMAGES, "- attente d'un transfert OTA")
            derniere_liste = fichiers
        if not fichiers:
            eteindre()
            image_courante = None
            donnees_precedentes = None
            if attendre_images():
                print("Appui long : luminosite minimum et redemarrage du diaporama")
                return
            continue
        for nom in fichiers:
            # Si le dossier a change (transfert/suppression OTA), on repart
            # sur une liste fraiche sans afficher une image supprimee.
            if lister_images() != fichiers:
                break
            try:
                data = lire_image(nom)
            except (OSError, ValueError) as e:
                print("Image ignoree:", nom, e)
                break
            image_courante = nom
            print("Image:", nom, "- luminosite", niveau + 1, "/", len(NIVEAUX),
                  "- pause", PAUSES_MS[pause_index], "ms")
            if donnees_precedentes is None:
                # Premiere image du diaporama : affichage direct, sans transition.
                afficher_donnees(data)
            else:
                effet = choisir_effet_transition()
                print("Transition:", effet)
                if animer_transition(donnees_precedentes, data, effet):
                    print("Appui long : luminosite minimum et redemarrage du diaporama")
                    return
            donnees_precedentes = data
            if attendre_image():
                print("Appui long : luminosite minimum et redemarrage du diaporama")
                return
            if lister_images() != fichiers:
                break


try:
    random.seed(time.ticks_us())
except (AttributeError, OSError):
    pass

creer_dossier_images()
ota_images.demarrer()

while True:
    jouer_diaporama()
