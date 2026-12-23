# Service OTA des images du diaporama (WiFi + serveur HTTP minimal)
#
# Le dossier "images" de l'ESP32 contient des fichiers RGB888 bruts de
# 16x16 pixels (768 octets), affiches par diaporama_noel.py.
#
# API HTTP (port configure dans reseau.json, 80 par defaut) :
#   GET    /                       page d'information
#   GET    /api/status             etat + liste des images (JSON)
#   GET    /api/images             liste des images (JSON)
#   GET    /api/images/<nom>.rgb   telechargement d'une image (768 octets)
#   PUT    /api/images/<nom>.rgb   envoi d'une image (corps = 768 octets)
#   POST   /api/images/<nom>.rgb   identique a PUT
#   DELETE /api/images/<nom>.rgb   suppression d'une image
#
# Configuration WiFi : fichier reseau.json a la racine de l'ESP32
# (non versionne ; creer a partir de reseau.example.json).
#   Mode station (reseau local) :
#     {"mode": "sta", "ssid": "MON_WIFI",
#      "password": "MON_MOT_DE_PASSE", "port": 80,
#      "ap_ssid": "Matrice-Noel", "ap_password": "noelnoel"}
#   En cas d'echec de connexion STA, le module bascule en point d'acces de
#   secours (ap_ssid / ap_password) pour rester joignable en OTA.
#   Mode point d'acces seul :
#     {"mode": "ap", "ap_ssid": "Matrice-Noel",
#      "ap_password": "noelnoel", "port": 80}
import os
import time
import json
import socket

DOSSIER_IMAGES = "images"
FICHIER_CONFIG = "reseau.json"
PORT_DEFAUT = 80
TAILLE_IMAGE = 16 * 16 * 3
PREFIXE_API = "/api/images"

_CARACTERES_AUTORISES = (
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"
)

_serveur = None
_adresse = None
_mode = None
_port = PORT_DEFAUT


def nom_valide(nom):
    """Verifie qu'un nom de fichier est simple et se termine par .rgb."""
    if not isinstance(nom, str):
        return False
    if len(nom) > 48 or not nom.endswith(".rgb") or nom.startswith("."):
        return False
    if ".." in nom:
        return False
    for c in nom:
        if c not in _CARACTERES_AUTORISES:
            return False
    return True


def lister_images():
    """Renvoie la liste triee des fichiers .rgb du dossier images."""
    try:
        noms = [n for n in os.listdir(DOSSIER_IMAGES) if nom_valide(n)]
    except OSError:
        return []
    noms.sort()
    return noms


def _lire_config():
    try:
        with open(FICHIER_CONFIG) as f:
            cfg = json.loads(f.read())
        if isinstance(cfg, dict):
            return cfg
    except (OSError, ValueError):
        pass
    return {}


def _connecter_sta(ssid, password, delai_ms=12000):
    import network
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        wlan.connect(ssid, password)
        debut = time.ticks_ms()
        while (not wlan.isconnected() and
               time.ticks_diff(time.ticks_ms(), debut) < delai_ms):
            time.sleep_ms(200)
    if wlan.isconnected():
        return wlan
    return None


def _demarrer_ap(ssid, password):
    import network
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    try:
        if password:
            ap.config(essid=ssid, password=password,
                      authmode=getattr(network, "AUTH_WPA_WPA2_PSK", 3))
        else:
            ap.config(essid=ssid, authmode=getattr(network, "AUTH_OPEN", 0))
    except (OSError, TypeError, ValueError):
        try:
            ap.config(essid=ssid, password=password or "")
        except (OSError, TypeError, ValueError):
            ap.config(essid=ssid)
    return ap


def _ouvrir_serveur(port):
    global _serveur, _port
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", port))
        s.listen(2)
        s.setblocking(False)
        _serveur = s
        _port = port
        return True
    except OSError as e:
        print("OTA: impossible d'ouvrir le port", port, ":", e)
        try:
            s.close()
        except Exception:
            pass
        _serveur = None
        return False


def demarrer():
    """Configure le WiFi (AP ou STA) et demarre le serveur HTTP OTA."""
    global _adresse, _mode, _port
    if _serveur is not None:
        return True

    try:
        os.stat(DOSSIER_IMAGES)
    except OSError:
        try:
            os.mkdir(DOSSIER_IMAGES)
        except OSError:
            pass

    cfg = _lire_config()
    try:
        port = int(cfg.get("port", PORT_DEFAUT))
        if not (1 <= port <= 65535):
            port = PORT_DEFAUT
    except (TypeError, ValueError):
        port = PORT_DEFAUT

    mode = str(cfg.get("mode", "sta")).strip().lower()
    wlan = None
    if mode == "sta":
        ssid = str(cfg.get("ssid", "")).strip()
        password = str(cfg.get("password", ""))
        if ssid:
            print("WiFi: connexion au reseau", ssid)
            try:
                wlan = _connecter_sta(ssid, password)
            except Exception as e:
                print("WiFi: erreur de connexion:", e)
                wlan = None
            if wlan is not None:
                _mode = "sta"
                _adresse = wlan.ifconfig()[0]
                print("WiFi STA connecte - IP:", _adresse, "- port OTA:", port)
        if wlan is None:
            print("WiFi: reseau indisponible, bascule en point d'acces")

    if wlan is None:
        ssid_ap = str(cfg.get("ap_ssid", "Matrice-Noel"))
        pass_ap = str(cfg.get("ap_password", "noelnoel"))
        try:
            wlan = _demarrer_ap(ssid_ap, pass_ap)
            _mode = "ap"
            _adresse = wlan.ifconfig()[0]
            print("WiFi AP:", ssid_ap, "- mot de passe:", pass_ap,
                  "- IP:", _adresse, "- port OTA:", port)
        except Exception as e:
            print("WiFi: impossible de demarrer le point d'acces:", e)
            wlan = None
            _mode = None
            _adresse = None
            return False

    if not _ouvrir_serveur(port):
        return False
    print("OTA: serveur HTTP actif sur http://%s:%d" % (_adresse, _port))
    return True


def arreter():
    global _serveur
    if _serveur is not None:
        try:
            _serveur.close()
        except Exception:
            pass
        _serveur = None


def _statut():
    return {
        "ok": True,
        "mode": _mode,
        "adresse": _adresse,
        "port": _port,
        "dossier": "/" + DOSSIER_IMAGES,
        "octets_image": TAILLE_IMAGE,
        "fichiers": lister_images(),
    }


def _lire_requete(client):
    client.settimeout(2)
    data = b""
    while b"\r\n\r\n" not in data:
        morceau = client.recv(1024)
        if not morceau:
            break
        data += morceau
        if len(data) > 8192:
            return None
    if b"\r\n\r\n" not in data:
        return None
    entetes, corps = data.split(b"\r\n\r\n", 1)
    lignes = entetes.split(b"\r\n")
    if not lignes or not lignes[0]:
        return None
    morceaux = lignes[0].split(b" ")
    if len(morceaux) < 2:
        return None
    methode = morceaux[0].decode()
    chemin = morceaux[1].decode()
    longueur = 0
    for ligne in lignes[1:]:
        if b":" in ligne:
            cle, valeur = ligne.split(b":", 1)
            if cle.strip().lower() == b"content-length":
                try:
                    longueur = int(valeur.strip())
                except ValueError:
                    return None
    if longueur < 0 or longueur > 8192:
        return None
    while len(corps) < longueur:
        morceau = client.recv(min(1024, longueur - len(corps)))
        if not morceau:
            break
        corps += morceau
    return methode, chemin, corps[:longueur]


def _repondre(client, code, raison, corps=b"", type_contenu="application/json"):
    if isinstance(corps, str):
        corps = corps.encode()
    entete = (
        "HTTP/1.0 %d %s\r\n"
        "Content-Type: %s\r\n"
        "Content-Length: %d\r\n"
        "Connection: close\r\n"
        "\r\n"
        % (code, raison, type_contenu, len(corps))
    )
    client.sendall(entete.encode())
    if corps:
        client.sendall(corps)


def _json(client, code, raison, obj):
    _repondre(client, code, raison, json.dumps(obj))


def _chemin_image(nom):
    return DOSSIER_IMAGES + "/" + nom


def _enregistrer_image(nom, contenu):
    chemin = _chemin_image(nom)
    temporaire = _chemin_image(".upload.tmp")
    with open(temporaire, "wb") as f:
        f.write(contenu)
    try:
        os.rename(temporaire, chemin)
    except OSError:
        # Certains systemes de fichiers refusent d'ecraser une destination.
        try:
            os.remove(chemin)
        except OSError:
            pass
        os.rename(temporaire, chemin)


def _traiter(client, methode, chemin, corps):
    # Page d'accueil simple (pratique pour tester depuis un navigateur)
    if methode == "GET" and chemin in ("/", "/index.html"):
        html = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<title>Matrice de Noel - OTA</title></head><body>"
            "<h1>Matrice de Noel 16x16</h1>"
            "<p>Service OTA actif. Dossier : /images</p>"
            "<p><a href='/api/status'>/api/status</a> - "
            "<a href='/api/images'>/api/images</a></p>"
            "</body></html>"
        )
        _repondre(client, 200, "OK", html, "text/html; charset=utf-8")
        return

    if methode == "GET" and chemin in ("/api/status", "/api/status/"):
        _json(client, 200, "OK", _statut())
        return

    if methode == "GET" and chemin in (PREFIXE_API, PREFIXE_API + "/"):
        _json(client, 200, "OK", {"ok": True, "fichiers": lister_images()})
        return

    prefixe = PREFIXE_API + "/"
    if not chemin.startswith(prefixe):
        _json(client, 404, "Not Found", {"ok": False, "erreur": "chemin inconnu"})
        return

    nom = chemin[len(prefixe):]
    if not nom_valide(nom):
        _json(client, 400, "Bad Request",
              {"ok": False, "erreur": "nom de fichier invalide (.rgb, caracteres simples)"})
        return

    if methode == "GET":
        try:
            with open(_chemin_image(nom), "rb") as f:
                contenu = f.read()
        except OSError:
            _json(client, 404, "Not Found",
                  {"ok": False, "erreur": "image introuvable"})
            return
        if len(contenu) != TAILLE_IMAGE:
            _json(client, 500, "Internal Server Error",
                  {"ok": False, "erreur": "taille d'image invalide"})
            return
        _repondre(client, 200, "OK", contenu, "application/octet-stream")
        return

    if methode in ("PUT", "POST"):
        if len(corps) != TAILLE_IMAGE:
            _json(client, 400, "Bad Request",
                  {"ok": False, "erreur": "768 octets attendus"})
            return
        try:
            _enregistrer_image(nom, corps)
        except OSError as e:
            try:
                os.remove(_chemin_image(".upload.tmp"))
            except OSError:
                pass
            _json(client, 500, "Internal Server Error",
                  {"ok": False, "erreur": "ecriture impossible: %s" % e})
            return
        print("OTA: image enregistree:", nom, "(", len(corps), "octets )")
        _json(client, 200, "OK",
              {"ok": True, "fichier": nom, "octets": len(corps)})
        return

    if methode == "DELETE":
        try:
            os.remove(_chemin_image(nom))
        except OSError:
            _json(client, 404, "Not Found",
                  {"ok": False, "erreur": "image introuvable"})
            return
        print("OTA: image supprimee:", nom)
        _json(client, 200, "OK", {"ok": True, "supprime": nom})
        return

    _json(client, 405, "Method Not Allowed",
          {"ok": False, "erreur": "methode non supportee"})


def servir():
    """Accepte et traite une requete HTTP si un client se presente.

    Fonction non bloquante quand aucun client n'attend. A appeler souvent
    depuis la boucle du diaporama. Renvoie True si une requete a ete traitee.
    """
    if _serveur is None:
        return False
    try:
        client, _adresse_client = _serveur.accept()
    except OSError:
        return False

    try:
        requete = _lire_requete(client)
        if requete is None:
            _json(client, 400, "Bad Request",
                  {"ok": False, "erreur": "requete invalide"})
        else:
            methode, chemin, corps = requete
            _traiter(client, methode, chemin, corps)
    except Exception as e:
        try:
            _json(client, 500, "Internal Server Error",
                  {"ok": False, "erreur": "erreur serveur"})
        except Exception:
            pass
        print("OTA: erreur pendant le traitement:", e)
    finally:
        try:
            client.close()
        except Exception:
            pass
    return True
