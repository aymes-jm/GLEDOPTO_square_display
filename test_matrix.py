# Test de la matrice 16x16 WS2812B sur GLEDOPTO GL-C-016WL-D
# - balayage des 256 LED dans l'ordre de la chaine de donnees (GPIO16)
# - matrice cablee en serpentin : la chaine parcourt donc les lignes en
#   alternance (gauche->droite, droite->gauche, ...)
# - bouton Function/Reset :
#     * appui court : +1 cran de luminosite (8 niveaux, max -> min)
#     * appui long  : relance la sequence depuis la LED 0
# - bouton Restart (non relie a l'ESP32) : coupe/re-met l'alimentation du
#   module. Au redemarrage, main.py relance automatiquement la sequence.
#   Le niveau de luminosite est memorise dans niveau.txt
import time
from machine import Pin
import neopixel

LARGEUR = 16
HAUTEUR = 16
NOMBRE_LED = LARGEUR * HAUTEUR
BROCHE = 16

# 8 paliers de luminosite, du plus faible au maximum
NIVEAUX = (32, 64, 96, 128, 160, 192, 224, 255)
FICHIER_NIVEAU = "niveau.txt"

DELAI_MS = 40
ANTI_REBOND_MS = 30
SEUIL_APPUI_LONG_MS = 800

# La matrice entiere allumee tire beaucoup de courant : on plafonne cette
# phase finale (256 LED) a 32/255. Le balayage ne l'allume qu'une LED a la
# fois et peut donc utiliser toute la plage jusqu'a 255/255.
COULEUR_TOUT = 32

# Bouton Function/Reset selon la revision du module :
# - modeles recents (micro PDM) : GPIO17 (hypothese par defaut)
# - anciens modeles (micro I2S) : GPIO0
# On surveille les deux entrees avec pull-up interne ; un appui met la
# ligne a l'etat bas.
BROCHES_BOUTON = (17, 0)

np = neopixel.NeoPixel(Pin(BROCHE), NOMBRE_LED)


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


class Bouton:
    """Appui court / appui long avec anti-rebond.

    evenement() renvoie :
      - "court" lorsque le bouton est relache avant le seuil d'appui long
      - "long"  une seule fois des que le seuil d'appui long est atteint
      - None    sinon
    """

    def __init__(self, pin):
        self.pin = pin
        self.brut = pin.value()
        self.stable = self.brut
        self.t0 = time.ticks_ms()
        self.debut_appui = None
        self.long_envoye = False

    def evenement(self):
        maintenant = time.ticks_ms()
        v = self.pin.value()
        if v != self.brut:
            self.brut = v
            self.t0 = maintenant

        if v != self.stable and time.ticks_diff(maintenant, self.t0) >= ANTI_REBOND_MS:
            self.stable = v
            if self.stable == 0:  # front descendant : debut d'appui
                self.debut_appui = maintenant
                self.long_envoye = False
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


def lire_evenement():
    for b in boutons:
        ev = b.evenement()
        if ev is not None:
            return ev
    return None


def couleur():
    # rouge tamise, intensite selon le palier
    return (NIVEAUX[niveau], 0, 0)


def changer_luminosite():
    global niveau
    niveau = (niveau + 1) % len(NIVEAUX)  # max + appui -> revient au plus faible
    sauver_niveau(niveau)
    print("Luminosite", niveau + 1, "/", len(NIVEAUX), ":", NIVEAUX[niveau], "/ 255")


def eteindre():
    np.fill((0, 0, 0))
    np.write()


def afficher_led(i):
    np.fill((0, 0, 0))
    np[i] = couleur()
    np.write()


def afficher_tout():
    np.fill((min(NIVEAUX[niveau], COULEUR_TOUT), 0, 0))
    np.write()


def attendre(duree_ms, rafraichir=None):
    """Attend en surveillant le bouton Function/Reset.

    Renvoie True si un appui long demande le redemarrage de la sequence.
    Un appui court change la luminosite et rafraichit l'affichage courant.
    """
    fin = time.ticks_add(time.ticks_ms(), duree_ms)
    while time.ticks_diff(fin, time.ticks_ms()) > 0:
        ev = lire_evenement()
        if ev == "long":
            return True
        if ev == "court":
            changer_luminosite()
            if rafraichir is not None:
                rafraichir()
        time.sleep_ms(5)
    return False


def jouer_sequence():
    """Joue le balayage complet, puis reste en attente.

    Renvoie au appelant uniquement si un appui long demande de relancer
    la sequence.
    """
    print("Sequence : luminosite", niveau + 1, "/", len(NIVEAUX), ":", NIVEAUX[niveau], "/ 255")
    eteindre()
    if attendre(300):
        return

    # Balayage : une seule LED allumee a la fois (ordre de la chaine serpentin)
    for i in range(NOMBRE_LED):
        afficher_led(i)
        if i % LARGEUR == 0:
            print("Ligne", i // LARGEUR, "- LED", i)
        if attendre(DELAI_MS, lambda: afficher_led(i)):
            return

    # Toutes les LED allumees brievement (a faible niveau), puis extinction
    afficher_tout()
    if attendre(1000, afficher_tout):
        return
    eteindre()
    print("Test termine : 256 LED balayees, matrice eteinte")

    # Reste actif : appui court = changement de luminosite (apercu sur la
    # LED 0), appui long = redemarrage de la sequence.
    while True:
        ev = lire_evenement()
        if ev == "long":
            return
        if ev == "court":
            changer_luminosite()
            afficher_led(0)
            if attendre(800, lambda: afficher_led(0)):
                return
            eteindre()
        time.sleep_ms(10)


while True:
    jouer_sequence()
