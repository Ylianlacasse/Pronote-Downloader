#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pronote Downloader : télécharge tous les fichiers de Pronote (contenu et
ressources pédagogiques, travail à faire, informations) et les range dans un
dossier par matière.

Utilisation rapide :
    python pronote_downloader.py connexion      # une seule fois, avec qrcode.png
    python pronote_downloader.py telecharger    # télécharge tout
    python pronote_downloader.py --help         # toutes les options

Voir le README.md pour le détail complet.
"""

import argparse
import datetime
import difflib
import getpass
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import uuid as uuidlib
from pathlib import Path

try:
    import pronotepy
    from pronotepy.dataClasses import Attachment
except ImportError:  # pragma: no cover
    print("Le module « pronotepy » est introuvable.\n"
          "Installe les dépendances avec :  pip install -r requirements.txt")
    sys.exit(1)

SCRIPT_DIR = Path(__file__).resolve().parent
FICHIER_IDENTIFIANTS = SCRIPT_DIR / "credentials.json"
FICHIER_QR = SCRIPT_DIR / "qrcode.png"
DOSSIER_PAR_DEFAUT = SCRIPT_DIR / "Pronote"
NOM_ETAT = ".etat_telechargements.json"           # ancien emplacement (dans le dossier de destination)
FICHIER_ETAT = SCRIPT_DIR / "telechargements.json"  # registre des fichiers déjà téléchargés
FICHIER_SCAN = SCRIPT_DIR / "dernier_scan.json"      # mémoire du dernier scan
SANS_MATIERE = "Sans matière"
DOSSIER_INFOS = "_Informations"


# --------------------------------------------------------------------------
# Utilitaires généraux
# --------------------------------------------------------------------------

def configurer_console():
    """Évite les erreurs d'accents dans la console Windows."""
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def normaliser(texte):
    """Minuscules, sans accents, sans ponctuation : pour comparer les matières."""
    texte = unicodedata.normalize("NFKD", texte or "")
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    texte = re.sub(r"[^a-z0-9]+", " ", texte.lower())
    return texte.strip()


_RESERVES_WINDOWS = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} \
    | {f"LPT{i}" for i in range(1, 10)}


def nom_sur(nom, maxi=120):
    """Rend un nom utilisable comme nom de fichier / dossier (Windows inclus)."""
    nom = unicodedata.normalize("NFC", nom or "").strip()
    nom = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nom)
    nom = nom.rstrip(" .") or "sans_nom"
    base, ext = os.path.splitext(nom)
    if base.upper() in _RESERVES_WINDOWS:
        base = "_" + base
    if len(base) + len(ext) > maxi:
        base = base[: max(1, maxi - len(ext))]
    return base + ext


def joli_nom_matiere(nom):
    """« MATHEMATIQUES » -> « Mathematiques » ; le reste est laissé tel quel."""
    nom = (nom or "").strip()
    if not nom:
        return SANS_MATIERE
    if nom.isupper():
        nom = nom.title()
    return nom


def lire_json(chemin, defaut):
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return defaut
    except (json.JSONDecodeError, OSError) as e:
        print(f"⚠ Impossible de lire {chemin} ({e}).")
        return defaut


def ecrire_json(chemin, donnees, prive=False):
    """Écriture atomique (fichier temporaire puis remplacement)."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(chemin.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, indent=2)
    if prive:
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    os.replace(tmp, chemin)


def parse_date(texte):
    try:
        return datetime.date.fromisoformat(texte)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"date invalide « {texte} » (format attendu : AAAA-MM-JJ, ex. 2026-09-01)")


# --------------------------------------------------------------------------
# Connexion par QR code
# --------------------------------------------------------------------------

def decoder_qr(chemin):
    """Lit le QR code d'une image et renvoie le JSON qu'il contient (dict)."""
    chemin = Path(chemin)
    if not chemin.exists():
        raise SystemExit(f"✗ Image introuvable : {chemin}\n"
                         f"  Place la capture d'écran du QR code Pronote sous le nom « {FICHIER_QR.name} ».")

    contenu = None

    # 1) OpenCV (installé via requirements.txt)
    try:
        import cv2
        import numpy as np
        donnees = np.fromfile(str(chemin), dtype=np.uint8)  # gère les chemins avec accents
        image = cv2.imdecode(donnees, cv2.IMREAD_COLOR)
        if image is None:
            raise SystemExit(f"✗ Impossible de lire l'image {chemin} (format non reconnu).")
        detecteur = cv2.QRCodeDetector()
        essais = [image]
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        essais.append(gris)
        for facteur in (2, 3, 0.5):
            essais.append(cv2.resize(gris, None, fx=facteur, fy=facteur,
                                     interpolation=cv2.INTER_CUBIC if facteur > 1 else cv2.INTER_AREA))
        # bordure blanche : aide quand le QR touche le bord de la capture
        essais.append(cv2.copyMakeBorder(gris, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255))
        for img in essais:
            texte, _, _ = detecteur.detectAndDecode(img)
            if texte:
                contenu = texte
                break
    except ImportError:
        pass

    # 2) pyzbar en secours, s'il est installé
    if not contenu:
        try:
            from PIL import Image
            from pyzbar.pyzbar import decode
            resultats = decode(Image.open(chemin))
            if resultats:
                contenu = resultats[0].data.decode("utf-8")
        except Exception:
            pass

    if not contenu:
        raise SystemExit(
            "✗ Aucun QR code lisible dans l'image.\n"
            "  Conseils : recadre la capture autour du QR code, évite les reflets,\n"
            "  et vérifie qu'il n'a pas expiré (il n'est valable que quelques minutes).")

    try:
        qr = json.loads(contenu)
    except json.JSONDecodeError:
        raise SystemExit("✗ Le QR code ne contient pas de données Pronote valides.")
    manquantes = [k for k in ("login", "jeton", "url") if k not in qr]
    if manquantes:
        raise SystemExit(f"✗ QR code incomplet (clés manquantes : {', '.join(manquantes)}). "
                         "Génère-en un nouveau depuis l'application Pronote.")
    return qr


def classe_client(url):
    return pronotepy.ParentClient if "parent" in url.lower() else pronotepy.Client


def sauver_identifiants(client, chemin):
    """Enregistre le jeton de connexion. À refaire après CHAQUE connexion :
    Pronote renouvelle le jeton à chaque fois, l'ancien devient inutilisable."""
    ecrire_json(chemin, client.export_credentials(), prive=True)


def commande_connexion(args):
    qr = decoder_qr(args.qr)
    print(f"QR code lu. Établissement : {qr['url']}")
    pin = args.pin or getpass.getpass("Code PIN à 4 chiffres choisi lors de la création du QR code : ")
    pin = pin.strip()
    if not re.fullmatch(r"\d{4}", pin):
        raise SystemExit("✗ Le code PIN doit contenir exactement 4 chiffres.")

    identifiant_appli = uuidlib.uuid4().hex  # reste le même pour toutes les connexions futures
    try:
        client = classe_client(qr["url"]).qrcode_login(
            qr, pin, identifiant_appli,
            account_pin=args.code_compte, device_name="pronote-downloader")
    except pronotepy.QRCodeDecryptError:
        raise SystemExit("✗ Code PIN incorrect pour ce QR code.")
    except pronotepy.MFAError as e:
        raise SystemExit(f"✗ Ce compte demande une double authentification : {e}\n"
                         "  Relance avec  --code-compte XXXX  (code de sécurité du compte).")
    except Exception as e:
        raise SystemExit(f"✗ Connexion impossible : {e}\n"
                         "  Le QR code a peut-être expiré : génère-en un nouveau et recommence.")

    if not client.logged_in:
        raise SystemExit("✗ Connexion refusée par Pronote (QR code expiré ou déjà utilisé ?).")

    sauver_identifiants(client, args.identifiants)
    print(f"✓ Connecté en tant que {client.info.name}.")
    print(f"✓ Identifiants enregistrés dans {args.identifiants}")
    print("  Tu n'as plus besoin du QR code : les prochaines exécutions se connectent toutes seules.")
    print("  ⚠ Ne partage jamais le fichier credentials.json (il donne accès à ton compte).")
    return client


def ouvrir_session(args):
    """Se connecte avec les identifiants enregistrés (ou lance la configuration)."""
    chemin = Path(args.identifiants)
    if not chemin.exists():
        if FICHIER_QR.exists() or Path(args.qr).exists():
            print("Aucun identifiant enregistré : première connexion avec le QR code.")
            return commande_connexion(args)
        raise SystemExit("✗ Pas encore connecté. Place ton QR code sous le nom qrcode.png "
                         "à côté du script, puis lance :  python pronote_downloader.py connexion")

    ident = lire_json(chemin, {})
    try:
        client = classe_client(ident["pronote_url"]).token_login(
            ident["pronote_url"], ident["username"], ident["password"], ident["uuid"],
            client_identifier=ident.get("client_identifier"),
            account_pin=getattr(args, "code_compte", None),
            device_name="pronote-downloader")
    except KeyError:
        raise SystemExit(f"✗ {chemin} est incomplet ou corrompu. Relance la commande « connexion ».")
    except Exception as e:
        raise SystemExit(
            f"✗ Connexion avec le jeton enregistré impossible : {e}\n"
            "  Le jeton a probablement expiré ou a été invalidé (connexion simultanée, "
            "interruption pendant une connexion, QR code régénéré...).\n"
            "  Génère un nouveau QR code dans Pronote et relance :  python pronote_downloader.py connexion")
    if not client.logged_in:
        raise SystemExit("✗ Pronote a refusé le jeton enregistré. Relance la commande « connexion » "
                         "avec un nouveau QR code.")
    sauver_identifiants(client, chemin)  # le jeton a été renouvelé : on le sauvegarde tout de suite
    print(f"✓ Connecté en tant que {client.info.name}.")
    return client


# --------------------------------------------------------------------------
# Collecte des pièces jointes
# --------------------------------------------------------------------------

class Element:
    """Une pièce jointe trouvée sur Pronote."""

    __slots__ = ("matiere", "id", "nom", "type", "brut", "origine", "date")

    def __init__(self, matiere, brut, origine, date=None):
        self.matiere = joli_nom_matiere(matiere)
        self.date = date
        self.brut = brut
        self.id = str(brut.get("N") or "")
        self.nom = str(brut.get("L") or "")
        try:
            self.type = int(brut.get("G", 1))  # 0 = lien, 1 = fichier
        except (TypeError, ValueError):
            self.type = 1
        self.origine = origine
        if not self.id:
            self.id = "x" + hashlib.sha1((self.nom + str(brut)).encode("utf-8")).hexdigest()[:16]

    @property
    def cle(self):
        """Clé STABLE d'un fichier : matière + date + nom. L'identifiant que Pronote
        donne aux pièces jointes change à chaque connexion, on ne peut pas s'y fier."""
        d = self.date.isoformat() if self.date else ""
        return f"{self.matiere}|{d}|{normaliser(self.nom)}"


def _label_matiere(noeud):
    """Cherche une clé Matiere dans un dict et renvoie son libellé."""
    if not isinstance(noeud, dict):
        return None
    for cle in ("Matiere", "matiere"):
        m = noeud.get(cle)
        if isinstance(m, dict):
            v = m.get("V", m)
            if isinstance(v, dict) and v.get("L"):
                return str(v["L"])
    return None


def _chercher_matiere(noeud):
    """Recherche en profondeur du premier libellé de matière."""
    lab = _label_matiere(noeud)
    if lab:
        return lab
    if isinstance(noeud, dict):
        enfants = noeud.values()
    elif isinstance(noeud, list):
        enfants = noeud
    else:
        return None
    for e in enfants:
        lab = _chercher_matiere(e)
        if lab:
            return lab
    return None


def _est_piece_jointe(d):
    return isinstance(d, dict) and "N" in d and "G" in d and "L" in d


def extraire_pieces_jointes(noeud, matiere, origine, sortie, date=None):
    """Parcourt récursivement un morceau de JSON Pronote et collecte TOUTES les
    listes « ListePieceJointe » (contenus de cours, travail à faire, etc.)."""
    if isinstance(noeud, dict):
        lab = _label_matiere(noeud)
        if lab:
            matiere = lab
        for cle in ("ListePieceJointe", "listePiecesJointes", "ListePiecesJointes"):
            pj = noeud.get(cle)
            if isinstance(pj, dict):
                pj = pj.get("V")
            if isinstance(pj, list):
                for p in pj:
                    if _est_piece_jointe(p):
                        sortie.append(Element(matiere, p, origine, date))
        for cle, v in noeud.items():
            if cle in ("ListePieceJointe", "listePiecesJointes", "ListePiecesJointes"):
                continue
            extraire_pieces_jointes(v, matiere, origine, sortie, date)
    elif isinstance(noeud, list):
        for v in noeud:
            extraire_pieces_jointes(v, matiere, origine, sortie, date)


def _date_entree(entree):
    d = entree.get("Date") if isinstance(entree, dict) else None
    if isinstance(d, dict):
        d = d.get("V")
    if isinstance(d, str):
        try:
            return datetime.datetime.strptime(d.split(" ")[0], "%d/%m/%Y").date()
        except ValueError:
            return None
    return None


def collecter_ressources(client, debut, fin, debug_dir=None):
    """Contenu et ressources pédagogiques : toutes les semaines de la période."""
    semaine_debut = max(1, client.get_week(debut))
    semaine_fin = max(semaine_debut, client.get_week(fin))
    elements = []
    total = semaine_fin - semaine_debut + 1
    for i, semaine in enumerate(range(semaine_debut, semaine_fin + 1), 1):
        print(f"\r  Lecture des cours : semaine {i}/{total}", end="", flush=True)
        reponse = _post_avec_reessai(
            client, "PageCahierDeTexte", 89,
            {"domaine": {"_T": 8, "V": f"[{semaine}..{semaine}]"}})
        if debug_dir:
            ecrire_json(Path(debug_dir) / f"semaine_{semaine:02d}.json", reponse)
        try:
            entrees = reponse["dataSec"]["data"]["ListeCahierDeTextes"]["V"]
        except (KeyError, TypeError):
            continue
        for entree in entrees:
            d = _date_entree(entree)
            if d and not (debut <= d <= fin):
                continue
            matiere = _chercher_matiere(entree)
            extraire_pieces_jointes(entree, matiere, "Ressources pédagogiques", elements, d)
    print()
    return elements


def collecter_devoirs(client, debut, fin):
    """Pièces jointes du « Travail à faire »."""
    elements = []
    jour = debut
    pas = datetime.timedelta(days=28)
    while jour <= fin:
        fin_bloc = min(fin, jour + pas - datetime.timedelta(days=1))
        print(f"\r  Lecture des devoirs : {jour.isoformat()} → {fin_bloc.isoformat()}  ", end="", flush=True)
        try:
            devoirs = _appel_avec_reessai(client, lambda: client.homework(jour, fin_bloc))
        except Exception as e:
            print(f"\n  ⚠ Devoirs {jour} → {fin_bloc} ignorés ({e})")
            devoirs = []
        for hw in devoirs:
            nom_matiere = getattr(getattr(hw, "subject", None), "name", None)
            for brut in getattr(hw, "_files", ()) or ():
                if _est_piece_jointe(brut):
                    elements.append(Element(nom_matiere, brut, "Travail à faire", getattr(hw, "date", None)))
        jour = fin_bloc + datetime.timedelta(days=1)
    print()
    return elements


def collecter_infos(client, debut, fin):
    """Pièces jointes des informations / sondages (pas de matière associée)."""
    elements = []
    try:
        infos = _appel_avec_reessai(client, lambda: client.information_and_surveys(
            datetime.datetime.combine(debut, datetime.time.min),
            datetime.datetime.combine(fin, datetime.time.max)))
    except Exception as e:
        print(f"  ⚠ Informations ignorées ({e})")
        return elements
    for i, info in enumerate(infos, 1):
        print(f"\r  Lecture des informations : {i}/{len(infos)}", end="", flush=True)
        try:
            for att in info.attachments():
                brut = {"N": att.id, "G": att.type, "L": att.name}
                if att.type == 0:
                    brut["url"] = att.url
                date_info = getattr(info, "creation_date", None)
                e = Element(DOSSIER_INFOS, brut, "Informations",
                            date_info.date() if date_info else None)
                e.matiere = DOSSIER_INFOS
                elements.append(e)
        except Exception as e:
            print(f"\n  ⚠ Information « {getattr(info, 'title', '?')} » ignorée ({e})")
    print()
    return elements


def _appel_avec_reessai(client, fonction, essais=3):
    derniere = None
    for tentative in range(essais):
        try:
            return fonction()
        except Exception as e:  # session expirée, coupure réseau...
            derniere = e
            time.sleep(1.5 * (tentative + 1))
            try:
                client.refresh()
                sauver_identifiants(client, _CHEMIN_IDENTIFIANTS["valeur"])
            except Exception:
                pass
    raise derniere


def _post_avec_reessai(client, fonction, onglet, donnees):
    return _appel_avec_reessai(client, lambda: client.post(fonction, onglet, donnees))


_CHEMIN_IDENTIFIANTS = {"valeur": FICHIER_IDENTIFIANTS}


def dedoublonner(elements):
    """Un même fichier posté plusieurs fois sur Pronote (dans plusieurs cours ou
    devoirs) n'est gardé qu'une fois : Pronote lui donne le même identifiant à
    chaque fois dans une même connexion. On garde la date la plus ancienne, ce
    qui donne une clé de suivi stable d'une exécution à l'autre."""
    gardes, ordre = {}, []
    for e in elements:
        if e.type == 0:
            url = str(e.brut.get("url") or e.nom or "").strip()
            cle = (e.matiere, "lien", url)
        else:
            cle = (e.matiere, "fichier", e.id)
        courant = gardes.get(cle)
        if courant is None:
            gardes[cle] = e
            ordre.append(cle)
        elif e.date and (courant.date is None or e.date < courant.date):
            gardes[cle] = e
    return [gardes[c] for c in ordre]


# --------------------------------------------------------------------------
# Filtre par matière
# --------------------------------------------------------------------------

def filtrer_matieres(elements, demandees):
    """Garde uniquement les matières demandées (comparaison sans accents ni casse)."""
    if not demandees:
        return elements
    disponibles = sorted({e.matiere for e in elements})
    normalisees = {m: normaliser(m) for m in disponibles}
    retenues = set()
    for demande in demandees:
        d = normaliser(demande)
        variantes = {d, d.rstrip("s")} - {""}
        trouvees = {m for m, n in normalisees.items() if any(v in n for v in variantes)}
        if not trouvees:
            proches = difflib.get_close_matches(d, list(normalisees.values()), n=3, cutoff=0.4)
            suggestions = [m for m, n in normalisees.items() if n in proches]
            msg = f"✗ Aucune matière ne correspond à « {demande} »."
            if suggestions:
                msg += "\n  Vouliez-vous dire : " + ", ".join(suggestions) + " ?"
            msg += "\n  Matières disponibles : " + (", ".join(disponibles) or "(aucune)")
            msg += "\n  (la commande « matieres » affiche la liste complète)"
            raise SystemExit(msg)
        retenues |= trouvees
    return [e for e in elements if e.matiere in retenues]


def choisir_interactivement(elements):
    matieres = sorted({e.matiere for e in elements})
    if not matieres:
        return []
    print("\nMatières disponibles :")
    for i, m in enumerate(matieres, 1):
        n = sum(1 for e in elements if e.matiere == m)
        print(f"  {i:>2}. {m}  ({n} élément{'s' if n > 1 else ''})")
    rep = input("\nNuméros des matières à télécharger (ex. 1,3,4), ou Entrée pour tout : ").strip()
    if not rep:
        return matieres
    choisies = []
    for morceau in re.split(r"[,\s;]+", rep):
        if morceau.isdigit() and 1 <= int(morceau) <= len(matieres):
            choisies.append(matieres[int(morceau) - 1])
        elif morceau:
            print(f"  (« {morceau} » ignoré)")
    return choisies


# --------------------------------------------------------------------------
# Téléchargement
# --------------------------------------------------------------------------

class Etat:
    """Registre des fichiers déjà téléchargés. Il est enregistré à côté du
    script (et non dans le dossier de destination) : tu peux donc déplacer,
    renommer ou supprimer les fichiers, ou même le dossier « Pronote »
    entier, sans que rien ne soit retéléchargé."""

    def __init__(self, chemin, ancien=None):
        self.chemin = Path(chemin)
        if self.chemin.exists():
            brut = lire_json(self.chemin, {})
        elif ancien and Path(ancien).exists():
            brut = lire_json(ancien, {})  # reprise de l'ancien registre
        else:
            brut = {}
        self.cles = brut.get("cles", {})      # clé stable (matière|date|nom) -> chemin relatif (ou « marqué »)
        self.hashes = brut.get("hashes", {})  # "matière|sha256" -> chemin relatif
        self.liens = brut.get("liens", {})    # "matière|url" -> chemin relatif (ou « marqué »)

    def sauver(self):
        ecrire_json(self.chemin, {"cles": self.cles, "hashes": self.hashes, "liens": self.liens})


MARQUE = "(marqué comme déjà téléchargé)"


def chemin_libre(dossier, nom):
    """Renvoie un chemin qui n'existe pas encore (ajoute « (2) », « (3) »... si besoin)."""
    cible = dossier / nom
    if not cible.exists():
        return cible
    base, ext = os.path.splitext(nom)
    n = 2
    while True:
        cible = dossier / f"{base} ({n}){ext}"
        if not cible.exists():
            return cible
        n += 1


def telecharger_fichier(client, element, dossier_matiere, tentatives=3):
    """Télécharge un fichier. Renvoie (chemin_final, sha256) ou lève une exception."""
    dossier_matiere.mkdir(parents=True, exist_ok=True)
    nom = nom_sur(element.nom or f"fichier_{element.id}")
    tmp = dossier_matiere / (nom + ".part")
    derniere = None
    for t in range(tentatives):
        try:
            att = Attachment(client, element.brut)  # URL recréée avec la session en cours
            rep = client.communication.session.get(att.url, stream=True, timeout=60)
            type_contenu = rep.headers.get("Content-Type", "")
            if rep.status_code != 200:
                raise IOError(f"HTTP {rep.status_code}")
            if "text/html" in type_contenu and not nom.lower().endswith((".htm", ".html")):
                raise IOError("Pronote a renvoyé une page web au lieu du fichier (session expirée ?)")
            h = hashlib.sha256()
            with open(tmp, "wb") as f:
                for bloc in rep.iter_content(65536):
                    if bloc:
                        f.write(bloc)
                        h.update(bloc)
            return tmp, h.hexdigest()
        except Exception as e:
            derniere = e
            if tmp.exists():
                tmp.unlink()
            time.sleep(1.5 * (t + 1))
            try:
                client.refresh()
                sauver_identifiants(client, _CHEMIN_IDENTIFIANTS["valeur"])
            except Exception:
                pass
    raise derniere


def ecrire_raccourci_url(chemin, url):
    with open(chemin, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(f"[InternetShortcut]\nURL={url}\n")


def nom_lien(element, url):
    """Nom de fichier .url lisible pour un lien."""
    titre = element.nom.strip()
    if not titre or re.match(r"^https?://", titre, re.I):
        titre = re.sub(r"^https?://(www\.)?", "", url, flags=re.I)
        titre = titre.split("?")[0].strip("/") or "lien"
    return nom_sur(titre, maxi=100) + ".url"


def telecharger_tout(client, elements, dossier, simuler=False, forcer=False, etat=None):
    dossier = Path(dossier)
    if etat is None:
        etat = Etat(dossier / NOM_ETAT)
    stats = {"nouveaux": 0, "deja": 0, "liens": 0, "liens_deja": 0, "erreurs": []}
    total = len(elements)

    for i, e in enumerate(elements, 1):
        dossier_matiere = dossier / nom_sur(e.matiere)
        prefixe = f"[{i}/{total}] {e.matiere} / {e.nom or e.id}"

        # ----- liens -> raccourcis .url
        if e.type == 0:
            url = str(e.brut.get("url") or e.nom or "").strip()
            if not url:
                continue
            cle = f"{e.matiere}|{url}"
            if cle in etat.liens and not forcer:
                stats["liens_deja"] += 1
                continue
            if simuler:
                print(f"{prefixe}  (lien, simulation)")
                stats["liens"] += 1
                continue
            dossier_matiere.mkdir(parents=True, exist_ok=True)
            ancien = etat.liens.get(cle)
            if ancien and (dossier / ancien).exists():
                cible = dossier / ancien  # --forcer : on réécrit le même raccourci
            else:
                cible = chemin_libre(dossier_matiere, nom_lien(e, url))
            ecrire_raccourci_url(cible, url)
            etat.liens[cle] = str(cible.relative_to(dossier))
            etat.sauver()
            stats["liens"] += 1
            print(f"{prefixe}  → lien enregistré ({cible.name})")
            continue

        # ----- fichiers
        if e.cle in etat.cles and not forcer:
            stats["deja"] += 1
            continue
        if simuler:
            print(f"{prefixe}  (nouveau fichier, simulation)")
            stats["nouveaux"] += 1
            continue
        try:
            tmp, sha = telecharger_fichier(client, e, dossier_matiere)
        except Exception as err:
            stats["erreurs"].append(f"{e.matiere} / {e.nom} : {err}")
            print(f"{prefixe}  ✗ échec ({err})")
            continue

        cle_hash = f"{e.matiere}|{sha}"
        connu = etat.hashes.get(cle_hash)
        if connu and (not forcer or (dossier / connu).exists()):
            # même contenu déjà présent dans cette matière : pas de doublon
            tmp.unlink()
            etat.cles[e.cle] = etat.hashes[cle_hash]
            etat.sauver()
            stats["deja"] += 1
            print(f"{prefixe}  = identique à un fichier déjà présent, ignoré")
            continue

        cible = chemin_libre(dossier_matiere, nom_sur(e.nom or f"fichier_{e.id}"))
        os.replace(tmp, cible)
        relatif = str(cible.relative_to(dossier))
        etat.cles[e.cle] = relatif
        etat.hashes[cle_hash] = relatif
        etat.sauver()  # sauvegarde après chaque fichier : on peut interrompre sans rien perdre
        stats["nouveaux"] += 1
        print(f"{prefixe}  ✓ téléchargé")

    return stats


# --------------------------------------------------------------------------
# Commandes
# --------------------------------------------------------------------------

def periode(client, args):
    debut = args.depuis or client.start_day
    try:
        fin_annee = datetime.datetime.strptime(
            client.func_options["dataSec"]["data"]["General"]["DerniereDate"]["V"],
            "%d/%m/%Y").date()
    except Exception:
        fin_annee = client.start_day + datetime.timedelta(days=365)
    fin = args.jusqua or fin_annee
    if fin < debut:
        raise SystemExit("✗ La date de fin est avant la date de début.")
    return debut, fin


def tout_collecter(client, args):
    debut, fin = periode(client, args)
    print(f"Période : {debut.isoformat()} → {fin.isoformat()}")
    debug_dir = (Path(args.dossier) / "_debug") if getattr(args, "debug", False) else None
    elements = collecter_ressources(client, debut, fin, debug_dir)
    if not getattr(args, "sans_devoirs", False):
        elements += collecter_devoirs(client, debut, fin)
    if getattr(args, "infos", False):
        elements += collecter_infos(client, debut, fin)
    return dedoublonner(elements)


def commande_matieres(client, args):
    elements = tout_collecter(client, args)
    if not elements:
        print("Aucune pièce jointe trouvée sur cette période.")
        return
    par_matiere = {}
    for e in elements:
        stat = par_matiere.setdefault(e.matiere, [0, 0])
        stat[0 if e.type == 1 else 1] += 1
    print("\nMatières contenant des pièces jointes :")
    for m in sorted(par_matiere, key=normaliser):
        f, l = par_matiere[m]
        print(f"  - {m}  ({f} fichier{'s' if f > 1 else ''}, {l} lien{'s' if l > 1 else ''})")
    print("\nPour télécharger une seule matière :")
    exemple = sorted(par_matiere, key=normaliser)[0]
    print(f'  python pronote_downloader.py telecharger --matiere "{exemple}"')


def selectionner(elements, args):
    if getattr(args, "choisir", False):
        choisies = choisir_interactivement(elements)
        return [e for e in elements if e.matiere in choisies]
    return filtrer_matieres(elements, getattr(args, "matiere", None))


def commande_marquer(client, args):
    """Enregistre tous les fichiers actuels comme « déjà téléchargés », sans rien télécharger."""
    elements = selectionner(tout_collecter(client, args), args)
    if not elements:
        print("Aucune pièce jointe trouvée : rien à marquer.")
        return
    etat = Etat(args.etat, ancien=Path(args.dossier) / NOM_ETAT)
    nouveaux = deja = 0
    for e in elements:
        if e.type == 0:
            url = str(e.brut.get("url") or e.nom or "").strip()
            if not url:
                continue
            cle = f"{e.matiere}|{url}"
            if cle in etat.liens:
                deja += 1
            else:
                etat.liens[cle] = MARQUE
                nouveaux += 1
        else:
            if e.cle in etat.cles:
                deja += 1
            else:
                etat.cles[e.cle] = MARQUE
                nouveaux += 1
    if args.simuler:
        print(f"Simulation : {nouveaux} élément(s) seraient marqués, {deja} déjà connus.")
        return
    etat.sauver()
    print(f"✓ {nouveaux} élément(s) marqués comme déjà téléchargés ({deja} étaient déjà connus).")
    print(f"  Registre : {Path(args.etat).resolve()}")
    print("  La prochaine commande « telecharger » ne récupérera que ce qui sera ajouté sur Pronote après maintenant.")


def cle_suivi(e):
    """Clé utilisée pour suivre un élément (fichier ou lien) d'un scan à l'autre."""
    if e.type == 0:
        url = str(e.brut.get("url") or e.nom or "").strip()
        return f"lien|{e.matiere}|{url}"
    return e.cle


def est_deja_telecharge(e, etat):
    if e.type == 0:
        url = str(e.brut.get("url") or e.nom or "").strip()
        return f"{e.matiere}|{url}" in etat.liens
    return e.cle in etat.cles


def commande_scanner(client, args):
    """Analyse Pronote et indique quels fichiers ont été ajoutés depuis le dernier scan,
    et lesquels ne sont pas encore téléchargés. Ne télécharge rien."""
    elements = selectionner(tout_collecter(client, args), args)
    etat = Etat(args.etat, ancien=Path(args.dossier) / NOM_ETAT)
    chemin_scan = Path(args.fichier_scan)
    ancien = lire_json(chemin_scan, None)
    premier = ancien is None
    connus = (ancien or {}).get("elements", {})

    nouveaux = [e for e in elements if cle_suivi(e) not in connus]
    a_telecharger = [e for e in elements if not est_deja_telecharge(e, etat)]

    def affichage(liste):
        par_matiere = {}
        for e in liste:
            par_matiere.setdefault(e.matiere, []).append(e)
        for m in sorted(par_matiere, key=normaliser):
            lot = par_matiere[m]
            print(f"\n  {m}  ({len(lot)})")
            for e in sorted(lot, key=lambda x: (x.date or datetime.date.min, x.nom)):
                d = e.date.strftime("%d/%m/%Y") if e.date else "date inconnue"
                genre = "lien" if e.type == 0 else "fichier"
                print(f"    + {e.nom or e.id}  [{genre}, {d}]")

    print(f"\n{len(elements)} élément(s) sur Pronote pour cette sélection.")
    if premier:
        print("Premier scan : tout est considéré comme connu à partir de maintenant.")
        if args.liste:
            affichage(elements)
    elif nouveaux:
        print(f"\n★ {len(nouveaux)} élément(s) ajouté(s) depuis le dernier scan "
              f"({ancien.get('date', 'date inconnue')}) :")
        affichage(nouveaux)
    else:
        print(f"Aucun nouvel élément depuis le dernier scan ({ancien.get('date', 'date inconnue')}).")

    print(f"\nDéjà téléchargés : {len(elements) - len(a_telecharger)}   |   "
          f"À télécharger : {len(a_telecharger)}")
    if a_telecharger and (args.liste or not premier) and not nouveaux:
        affichage(a_telecharger)
    if a_telecharger:
        print("→ lance « telecharger » pour les récupérer, ou « marquer » pour les ignorer.")

    if args.ne_pas_memoriser:
        print("(scan non mémorisé)")
        return
    memoire = dict(connus)
    for e in elements:
        memoire[cle_suivi(e)] = {
            "matiere": e.matiere, "nom": e.nom,
            "date": e.date.isoformat() if e.date else None,
            "type": "lien" if e.type == 0 else "fichier"}
    ecrire_json(chemin_scan, {"date": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
                              "elements": memoire})


def commande_telecharger(client, args):
    elements = tout_collecter(client, args)
    if not elements:
        print("Aucune pièce jointe trouvée sur cette période.")
        return

    elements = selectionner(elements, args)

    nb_fichiers = sum(1 for e in elements if e.type == 1)
    nb_liens = len(elements) - nb_fichiers
    print(f"\n{nb_fichiers} fichier(s) et {nb_liens} lien(s) à examiner "
          f"dans {len({e.matiere for e in elements})} matière(s).\n")

    etat = Etat(args.etat, ancien=Path(args.dossier) / NOM_ETAT)
    stats = telecharger_tout(client, elements, args.dossier, args.simuler, args.forcer, etat)

    print("\n──────── Résumé ────────")
    verbe = "à télécharger" if args.simuler else "téléchargés"
    print(f"Fichiers {verbe}        : {stats['nouveaux']}")
    print(f"Fichiers déjà présents    : {stats['deja']}")
    print(f"Liens {'à créer' if args.simuler else 'enregistrés'}"
          f"            : {stats['liens']}  (déjà présents : {stats['liens_deja']})")
    if stats["erreurs"]:
        print(f"Échecs                    : {len(stats['erreurs'])}")
        for ligne in stats["erreurs"]:
            print(f"  ✗ {ligne}")
        print("Relance la commande : seuls les fichiers manquants seront retéléchargés.")
    print(f"\nDossier : {Path(args.dossier).resolve()}")


# --------------------------------------------------------------------------
# Ligne de commande
# --------------------------------------------------------------------------

def construire_parseur():
    commun = argparse.ArgumentParser(add_help=False)
    commun.add_argument("--identifiants", default=str(FICHIER_IDENTIFIANTS),
                        help="fichier où est enregistrée la connexion (défaut : credentials.json)")
    commun.add_argument("--qr", default=str(FICHIER_QR),
                        help="image du QR code Pronote (défaut : qrcode.png)")
    commun.add_argument("--dossier", default=str(DOSSIER_PAR_DEFAUT),
                        help="dossier de destination (défaut : ./Pronote)")
    commun.add_argument("--etat", default=str(FICHIER_ETAT),
                        help="registre des fichiers déjà téléchargés (défaut : telechargements.json, à côté du script)")
    commun.add_argument("--code-compte", default=None, metavar="CODE",
                        help="code de sécurité du compte, seulement si la double authentification est activée")

    portee = argparse.ArgumentParser(add_help=False)
    portee.add_argument("--depuis", type=parse_date, metavar="AAAA-MM-JJ",
                        help="date de début (défaut : début de l'année scolaire)")
    portee.add_argument("--jusqua", type=parse_date, metavar="AAAA-MM-JJ",
                        help="date de fin (défaut : fin de l'année scolaire)")
    portee.add_argument("--sans-devoirs", action="store_true",
                        help="ne pas parcourir le « Travail à faire » (seulement contenu et ressources)")
    portee.add_argument("--infos", action="store_true",
                        help="inclure aussi les pièces jointes des informations / sondages")
    portee.add_argument("--debug", action="store_true",
                        help="enregistre les réponses brutes de Pronote dans <dossier>/_debug (pour diagnostiquer)")

    p = argparse.ArgumentParser(
        prog="pronote_downloader.py",
        description="Télécharge tous les fichiers de Pronote, classés par matière.",
        epilog="Exemples :\n"
               "  python pronote_downloader.py connexion\n"
               "  python pronote_downloader.py telecharger\n"
               '  python pronote_downloader.py telecharger --matiere "Mathématiques"\n'
               "  python pronote_downloader.py telecharger --choisir\n"
               "  python pronote_downloader.py matieres\n"
               "  python pronote_downloader.py marquer\n"
               "  python pronote_downloader.py scanner\n",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = p.add_subparsers(dest="commande", metavar="commande")

    c = sous.add_parser("connexion", parents=[commun],
                        help="première connexion avec qrcode.png (à faire une seule fois)",
                        description="Lit le QR code, se connecte et enregistre un jeton permanent.")
    c.add_argument("--pin", help="code PIN à 4 chiffres du QR code (sinon il est demandé)")

    m = sous.add_parser("matieres", parents=[commun, portee],
                        help="liste les matières qui contiennent des fichiers",
                        description="Parcourt Pronote et affiche les matières avec leur nombre de fichiers.")

    t = sous.add_parser("telecharger", parents=[commun, portee],
                        help="télécharge les fichiers (tout, ou seulement certaines matières)",
                        description="Télécharge les fichiers dans un dossier par matière.")
    t.add_argument("-m", "--matiere", action="append", metavar="NOM",
                   help='ne télécharger que cette matière ; option répétable : -m "Maths" -m "Physique"')
    t.add_argument("--choisir", action="store_true",
                   help="affiche la liste des matières et te laisse choisir par numéro")
    t.add_argument("--simuler", action="store_true",
                   help="n'écrit rien : affiche seulement ce qui serait téléchargé")
    t.add_argument("--forcer", action="store_true",
                   help="ignore la mémoire des téléchargements et retélécharge tout")
    k = sous.add_parser("marquer", parents=[commun, portee],
                        help="marque tous les fichiers actuels comme déjà téléchargés (sans rien télécharger)",
                        description="Enregistre dans le registre tout ce qui existe actuellement sur Pronote, "
                                    "pour que « telecharger » ne le récupère jamais.")
    k.add_argument("-m", "--matiere", action="append", metavar="NOM",
                   help="ne marquer que cette matière ; option répétable")
    k.add_argument("--choisir", action="store_true", help="choisir les matières dans une liste")
    k.add_argument("--simuler", action="store_true", help="affiche seulement combien d'éléments seraient marqués")
    sc = sous.add_parser("scanner", parents=[commun, portee],
                         help="indique quels fichiers ont été ajoutés sur Pronote depuis le dernier scan",
                         description="Analyse Pronote sans rien télécharger : liste les éléments ajoutés depuis "
                                     "le dernier scan et compte ceux qui ne sont pas encore téléchargés.")
    sc.add_argument("-m", "--matiere", action="append", metavar="NOM",
                    help="ne scanner que cette matière ; option répétable")
    sc.add_argument("--choisir", action="store_true", help="choisir les matières dans une liste")
    sc.add_argument("--liste", action="store_true",
                    help="affiche aussi la liste complète des éléments (premier scan / à télécharger)")
    sc.add_argument("--ne-pas-memoriser", action="store_true",
                    help="n'enregistre pas ce scan : le prochain scan se comparera toujours au précédent")
    sc.add_argument("--fichier-scan", default=str(FICHIER_SCAN), metavar="CHEMIN",
                    help="mémoire du dernier scan (défaut : dernier_scan.json, à côté du script)")
    t.set_defaults(pin=None)
    m.set_defaults(pin=None)
    k.set_defaults(pin=None)
    sc.set_defaults(pin=None)
    return p


def main(argv=None):
    configurer_console()
    argv = list(sys.argv[1:] if argv is None else argv)
    commandes = {"connexion", "matieres", "telecharger", "marquer", "scanner"}
    if not argv or (argv[0] not in commandes and argv[0] not in ("-h", "--help")):
        argv.insert(0, "telecharger")  # commande par défaut

    args = construire_parseur().parse_args(argv)
    _CHEMIN_IDENTIFIANTS["valeur"] = Path(args.identifiants)

    if args.commande == "connexion":
        commande_connexion(args)
        return 0

    client = ouvrir_session(args)
    try:
        if args.commande == "matieres":
            commande_matieres(client, args)
        elif args.commande == "marquer":
            commande_marquer(client, args)
        elif args.commande == "scanner":
            commande_scanner(client, args)
        else:
            commande_telecharger(client, args)
    except KeyboardInterrupt:
        print("\nInterrompu. Les fichiers déjà téléchargés sont conservés ; relance pour continuer.")
        return 130
    finally:
        try:
            sauver_identifiants(client, _CHEMIN_IDENTIFIANTS["valeur"])  # jeton à jour
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
