#!/usr/bin/env python3
"""
Interroge l'API QualiMarc de l'ABES pour une liste de PPN.

- Une analyse QUICK par PPN.
- Archive les corps bruts des réponses HTTP, les codes HTTP et les erreurs.
- Crée un nouveau répertoire à chaque exécution.
- Ne calcule pas de score et ne modifie aucune notice.
- v2 : produit une synthèse des anomalies (synthese_anomalies.xlsx et
  anomalies.csv) dans le dossier de l'exécution.

Installation :
    python -m pip install requests openpyxl

Exécution :
    python qualimarc.py
    python qualimarc.py --synthese resultats/2026-10-15_095300   (sans appel API)
    python qualimarc.py --type-analyse COMPLETE
    python qualimarc.py --ppn-fichier ppn.txt
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests


API_BASE = "https://qualimarc.sudoc.fr/api/v1"
PPN_PAR_DEFAUT = [
    "008771227",
    "068562861",
    "122811534",
    "10375167X",
    "25239559X",
    "00095103X",
    "068569378",
    "053214846",
    "006742149",
    "123110521",
    "188742425",
    "149333161",
    "122877373",
    "13925580X",
    "122877152",
    "002307510",
    "108278425",
    "136678017",
    "002486091",
    "087120313",
    "001688219",
]

TIMEOUT_SECONDS = 30
MAX_STATUS_ATTEMPTS = 60
STATUS_INTERVAL_SECONDS = 2
MAX_NETWORK_RETRIES = 3


def horodatage() -> str:
    """Retourne un horodatage local lisible pour les noms de fichiers."""
    return datetime.now().astimezone().strftime("%Y-%m-%d_%H%M%S")


def lire_ppn(fichier: Path | None) -> list[str]:
    """Lit les PPN depuis un fichier texte ou utilise la liste intégrée."""
    if fichier is None:
        lignes = PPN_PAR_DEFAUT
    else:
        try:
            lignes = fichier.read_text(encoding="utf-8-sig").splitlines()
        except OSError as exc:
            raise RuntimeError(f"Impossible de lire le fichier {fichier}: {exc}") from exc

    ppn_uniques: list[str] = []
    vus: set[str] = set()

    for ligne in lignes:
        ppn = ligne.strip()
        if not ppn or ppn.startswith("#"):
            continue

        # Accepte uniquement les PPN de 9 caractères, chiffres sauf X final.
        if not re.fullmatch(r"\d{8}[\dXx]", ppn):
            print(f"AVERTISSEMENT : PPN ignoré car son format paraît inattendu : {ppn!r}")
            continue

        ppn = ppn.upper()
        if ppn not in vus:
            vus.add(ppn)
            ppn_uniques.append(ppn)

    return ppn_uniques


def ecrire_json(path: Path, contenu: Any) -> None:
    """Écrit une représentation JSON lisible d'une valeur."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(contenu, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def journaliser(path: Path, evenement: dict[str, Any]) -> None:
    """Ajoute une ligne JSONL au journal d'exécution."""
    evenement = {"horodatage": datetime.now().astimezone().isoformat(), **evenement}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(evenement, ensure_ascii=False) + "\n")


def appel_api(
    session: requests.Session,
    methode: str,
    url: str,
    dossier_ppn: Path,
    nom_fichier: str,
    journal: Path,
    ppn: str,
    *,
    json_corps: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> requests.Response | None:
    """
    Effectue un appel et archive le corps exact reçu.

    Le corps est écrit dans un fichier .body avant toute tentative de
    décodage JSON, afin de préserver la réponse reçue même si elle n'est
    pas du JSON valide. Les métadonnées de la réponse sont stockées à part.
    """
    for tentative in range(1, MAX_NETWORK_RETRIES + 1):
        try:
            response = session.request(
                method=methode,
                url=url,
                json=json_corps,
                params=params,
                timeout=TIMEOUT_SECONDS,
                headers={"Accept": "application/json"},
            )

            dossier_ppn.mkdir(parents=True, exist_ok=True)
            (dossier_ppn / f"{nom_fichier}.body").write_bytes(response.content)

            meta = {
                "ppn": ppn,
                "methode": methode,
                "url": response.url,
                "status_code": response.status_code,
                "headers": dict(response.headers),
                "encodage": response.encoding,
                "taille_corps_octets": len(response.content),
                "tentative": tentative,
            }
            ecrire_json(dossier_ppn / f"{nom_fichier}.meta.json", meta)
            journaliser(journal, {"evenement": "reponse_http", **meta})

            if response.status_code >= 500 and tentative < MAX_NETWORK_RETRIES:
                time.sleep(tentative)
                continue

            if response.status_code >= 400:
                print(f"  Erreur HTTP {response.status_code} pour {nom_fichier}.")
                journaliser(
                    journal,
                    {
                        "evenement": "erreur_http",
                        "ppn": ppn,
                        "fichier": nom_fichier,
                        "status_code": response.status_code,
                        "extrait_corps": response.text[:1000],
                    },
                )
            return response

        except requests.RequestException as exc:
            journaliser(
                journal,
                {
                    "evenement": "erreur_reseau",
                    "ppn": ppn,
                    "methode": methode,
                    "url": url,
                    "fichier": nom_fichier,
                    "tentative": tentative,
                    "erreur": str(exc),
                },
            )
            print(f"  Erreur réseau ({tentative}/{MAX_NETWORK_RETRIES}) : {exc}")
            if tentative < MAX_NETWORK_RETRIES:
                time.sleep(tentative)

    return None


def decodage_json(response: requests.Response, contexte: str) -> Any | None:
    """Décode le JSON sans perdre le corps brut déjà archivé."""
    try:
        return response.json()
    except (requests.JSONDecodeError, ValueError) as exc:
        print(f"  Réponse JSON illisible pour {contexte}: {exc}")
        return None


def lire_statut(response: requests.Response) -> Any:
    """Décode le statut : JSON si possible, sinon texte brut (ex. '100%')."""
    try:
        return response.json()
    except ValueError:
        return response.text.strip()


def extraire_id(donnees: Any) -> str | int | None:
    """Accepte les formes courantes d'une réponse contenant un identifiant."""
    if isinstance(donnees, (str, int)):
        return donnees
    if isinstance(donnees, dict):
        for cle in ("id", "generatedId", "identifiant"):
            if cle in donnees and isinstance(donnees[cle], (str, int)):
                return donnees[cle]
    return None


def statut_termine(donnees: Any) -> bool:
    """
    Détecte la fin à partir d'un pourcentage égal à 100.

    Les réponses de statut peuvent varier. Si aucune valeur de pourcentage
    connue n'est trouvée, le script n'invente pas un état terminal et finit
    par atteindre la limite d'attente.
    """
    if isinstance(donnees, (int, float)):
        return donnees >= 100

    if isinstance(donnees, str):
        valeur = donnees.strip().replace("%", "").replace(",", ".")
        try:
            return float(valeur) >= 100
        except ValueError:
            return False

    if isinstance(donnees, dict):
        for cle in ("status", "statut", "progress", "pourcentage", "percentage", "avancement"):
            if cle in donnees:
                valeur = donnees[cle]
                if isinstance(valeur, (int, float)) and valeur >= 100:
                    return True
                if isinstance(valeur, str):
                    texte = valeur.strip().lower()
                    if texte in {"finished", "complete", "completed", "done", "terminé", "termine", "fini"}:
                        return True
                    texte_num = texte.replace("%", "").replace(",", ".")
                    try:
                        if float(texte_num) >= 100:
                            return True
                    except ValueError:
                        pass
        return False

    return False


def traiter_ppn(
    ppn: str,
    session: requests.Session,
    dossier_execution: Path,
    journal: Path,
    type_analyse: str,
) -> str:
    """Effectue une analyse QualiMarc et archive toutes les réponses reçues."""
    dossier_ppn = dossier_execution / "reponses_api" / ppn
    dossier_ppn.mkdir(parents=True, exist_ok=True)
    print(f"\nPPN {ppn}")

    # 1. Obtenir l'identifiant de l'analyse.
    response_id = appel_api(
        session, "GET", f"{API_BASE}/getGeneratedId",
        dossier_ppn, "01_getGeneratedId", journal, ppn,
    )
    if response_id is None or not response_id.ok:
        journaliser(journal, {"evenement": "ppn_echec", "ppn": ppn, "etape": "getGeneratedId"})
        return "echec"

    id_json = decodage_json(response_id, f"getGeneratedId pour {ppn}")
    if id_json is None:
        journaliser(journal, {"evenement": "ppn_echec", "ppn": ppn, "etape": "decodage_id"})
        return "echec"

    identifiant = extraire_id(id_json)
    if identifiant is None:
        journaliser(
            journal,
            {
                "evenement": "ppn_echec",
                "ppn": ppn,
                "etape": "lecture_id",
                "reponse": id_json,
            },
        )
        print("  Impossible d'identifier l'ID dans la réponse ; corps brut conservé.")
        return "echec"

    # 2. Démarrer l'analyse. Les listes vides sont fournies pour les champs
    # documentés par l'ABES ; les valeurs FOCUS ne sont pas utilisées ici.
    corps = {
        "id": identifiant,
        "ppnList": [ppn],
        "typeAnalyse": type_analyse,
        "famillesDocuments": [],
        "ruleSet": [],
        "isReplayed": False,
    }
    response_check = appel_api(
        session, "POST", f"{API_BASE}/check",
        dossier_ppn, "02_check", journal, ppn, json_corps=corps,
    )
    if response_check is None or not response_check.ok:
        journaliser(journal, {"evenement": "ppn_echec", "ppn": ppn, "etape": "check"})
        return "echec"

    # 3. Suivre l'avancement et conserver chaque réponse de statut.
    termine = False
    for numero in range(1, MAX_STATUS_ATTEMPTS + 1):
        response_status = appel_api(
            session,
            "GET",
            f"{API_BASE}/getStatus/{identifiant}",
            dossier_ppn,
            f"03_getStatus_{numero:03d}",
            journal,
            ppn,
        )
        if response_status is None or not response_status.ok:
            print("  Impossible de lire le statut ; arrêt du suivi pour ce PPN.")
            break

        status_json = lire_statut(response_status)
        if statut_termine(status_json):
            termine = True
            print(f"  Analyse terminée (vérification {numero}).")
            break

        time.sleep(STATUS_INTERVAL_SECONDS)

    if not termine:
        journaliser(
            journal,
            {
                "evenement": "suivi_non_confirme",
                "ppn": ppn,
                "id_analyse": identifiant,
                "nombre_verifications": MAX_STATUS_ATTEMPTS,
            },
        )
        print("  Fin d'analyse non confirmée ; tentative de récupération du résultat.")

    # 4. Récupérer le résultat final même si le suivi n'a pas pu confirmer la fin.
    response_resultat = appel_api(
        session,
        "GET",
        f"{API_BASE}/{ppn}",
        dossier_ppn,
        "04_resultat",
        journal,
        ppn,
    )
    if response_resultat is None or not response_resultat.ok:
        journaliser(journal, {"evenement": "ppn_echec", "ppn": ppn, "etape": "resultat"})
        return "echec"

    resultat = decodage_json(response_resultat, f"résultat final pour {ppn}")
    if resultat is not None:
        ecrire_json(dossier_ppn / "04_resultat.parse.json", resultat)

    if not termine:
        return "non_confirme"
    return "termine"


# ---------------------------------------------------------------------------
# Synthèse des anomalies (construite uniquement à partir des fichiers archivés)
# ---------------------------------------------------------------------------

EVENEMENTS_INCIDENTS = {
    "ppn_echec", "suivi_non_confirme", "erreur_inattendue", "erreur_http", "erreur_reseau",
}
CHAMPS_DETAIL_CONNUS = {"id", "zones", "priority", "message"}
COULEURS_PRIORITE = {"P1": "F4B6B6", "P2": "F8CBAD", "P3": "FFF2CC"}

# Code à 2 caractères de la notice (typeDocument) -> libellé(s) lisible(s).
# Certains codes correspondent à plusieurs types (ex. "as" : périodique ou
# collection) : la notice ne permet pas de les distinguer, tous sont affichés.
TYPES_DOCUMENT: dict[str, list[str]] = {
    "aa": ["Partie composante d'imprimé"],
    "ac": ["Recueil factice d'imprimés"],
    "am": ["Monographie imprimée"],
    "as": ["Périodique imprimé"],
    "bm": ["Manuscrit"],
    "cm": ["Partition imprimée"],
    "cs": ["Collection de partitions imprimées"],
    "dm": ["Partition manuscrite"],
    "em": ["Carte imprimée"],
    "es": ["Collection de cartes imprimées"],
    "fm": ["Carte manuscrite"],
    "ga": ["Extrait de document audiovisuel"],
    "gc": ["Recueil factice de documents audiovisuels"],
    "gm": ["Document audiovisuel"],
    "gs": ["Périodique sous forme de documents audiovisuels"],
    "im": ["Enregistrement sonore non musical"],
    "is": ["Périodique sous forme d'enregistrements sonores non musicaux"],
    "jm": ["Enregistrement sonore musical"],
    "js": ["Collection d'enregistrements sonores musicaux"],
    "km": ["Image fixe"],
    "lc": ["Recueil factice de documents électroniques"],
    "lm": ["Document électronique"],
    "ls": ["Périodique électronique"],
    "mc": ["Recueil factice de documents multimédias multisupports"],
    "mm": ["Document multimédia multisupport"],
    "ms": ["Périodique multimédia multisupport"],
    "rm": ["Objet"],
}


def libelle_type_document(code: Any) -> str:
    """Transforme le code typeDocument de la notice en libellé lisible.

    Code ambigu : libellés séparés par « / ». Code inconnu : renvoyé tel quel.
    """
    if code is None or str(code).strip() == "":
        return ""
    brut = str(code).strip()
    libelles = TYPES_DOCUMENT.get(brut.lower())
    return " / ".join(libelles) if libelles else brut


def texte(valeur: Any) -> str:
    """Convertit une valeur quelconque en texte lisible pour une cellule."""
    if valeur is None:
        return ""
    if isinstance(valeur, (list, tuple)):
        return ", ".join(texte(v) for v in valeur)
    if isinstance(valeur, dict):
        return json.dumps(valeur, ensure_ascii=False)
    return str(valeur)


def lire_json_fichier(path: Path) -> Any | None:
    """Lit un fichier JSON archivé ; renvoie None s'il manque ou est illisible."""
    try:
        return json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return None


def lire_journal(path: Path) -> list[dict[str, Any]]:
    """Lit journal.jsonl en ignorant les lignes invalides."""
    evenements: list[dict[str, Any]] = []
    if not path.exists():
        return evenements
    for ligne in path.read_text(encoding="utf-8").splitlines():
        try:
            evenement = json.loads(ligne)
        except ValueError:
            continue
        if isinstance(evenement, dict):
            evenements.append(evenement)
    return evenements


def liste_de_textes(valeur: Any) -> set[str]:
    if not isinstance(valeur, list):
        return set()
    return {str(v) for v in valeur}


def decrire_incident(evenement: dict[str, Any]) -> tuple[str, str]:
    """Retourne (problème, détail) pour un événement du journal."""
    type_ev = evenement.get("evenement")
    if type_ev == "ppn_echec":
        return "Échec technique", f"Étape : {evenement.get('etape', '?')}"
    if type_ev == "suivi_non_confirme":
        return (
            "Fin d'analyse non confirmée",
            f"{evenement.get('nombre_verifications', '?')} vérifications de statut sans 100 %",
        )
    if type_ev == "erreur_inattendue":
        return "Erreur inattendue", texte(evenement.get("erreur"))
    if type_ev == "erreur_http":
        return (
            f"Erreur HTTP {evenement.get('status_code', '?')}",
            f"Fichier : {evenement.get('fichier', '?')} ; {texte(evenement.get('extrait_corps'))[:300]}",
        )
    if type_ev == "erreur_reseau":
        return (
            "Erreur réseau",
            f"Fichier : {evenement.get('fichier', '?')} (tentative {evenement.get('tentative', '?')}) : "
            f"{texte(evenement.get('erreur'))}",
        )
    return texte(type_ev), ""


def collecter_synthese(dossier: Path) -> dict[str, Any]:
    """Construit les lignes des trois feuilles à partir du dossier d'exécution."""
    params = lire_json_fichier(dossier / "parametres_execution.json")
    if isinstance(params, dict) and isinstance(params.get("ppn"), list):
        ppn_liste = [str(p) for p in params["ppn"]]
    else:
        base = dossier / "reponses_api"
        ppn_liste = sorted(d.name for d in base.iterdir() if d.is_dir()) if base.is_dir() else []

    incidents: dict[str, list[dict[str, Any]]] = {}
    for evenement in lire_journal(dossier / "journal.jsonl"):
        if evenement.get("evenement") in EVENEMENTS_INCIDENTS and evenement.get("ppn"):
            incidents.setdefault(str(evenement["ppn"]), []).append(evenement)

    synthese: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    execution: list[list[str]] = []
    priorites: set[str] = set()

    for ppn in ppn_liste:
        dossier_ppn = dossier / "reponses_api" / ppn
        check = lire_json_fichier(dossier_ppn / "02_check.body")
        notice = lire_json_fichier(dossier_ppn / "04_resultat.body")
        if not isinstance(check, dict):
            check = None
        if not isinstance(notice, dict):
            notice = {}

        regles: list[dict[str, Any]] = []
        if check is not None and isinstance(check.get("resultRules"), list):
            regles = [r for r in check["resultRules"] if isinstance(r, dict)]
        regle0 = regles[0] if regles else {}

        titre = regle0.get("titre") or notice.get("titre")
        auteur = regle0.get("auteur") or notice.get("auteur")
        type_doc = libelle_type_document(notice.get("typeDocument"))
        date_modif = regle0.get("dateModification") or notice.get("dateModification")
        rcr = regle0.get("rcr") or notice.get("rcr")
        lien = f"https://www.sudoc.fr/{ppn}"

        lignes_ppn: list[dict[str, Any]] = []
        messages_api: list[str] = []
        for regle in regles:
            messages_api.extend(texte(m) for m in (regle.get("messages") or []))
            details = [d for d in (regle.get("detailerreurs") or []) if isinstance(d, dict)]
            if not details:
                lignes_ppn.append({
                    "priorite": "", "id": "", "zones": "",
                    "message": "(règle sans détail : voir détail brut)",
                    "brut": json.dumps(regle, ensure_ascii=False),
                })
            for detail in details:
                extra = {k: v for k, v in detail.items() if k not in CHAMPS_DETAIL_CONNUS}
                lignes_ppn.append({
                    "priorite": texte(detail.get("priority")),
                    "id": texte(detail.get("id")),
                    "zones": texte(detail.get("zones")),
                    "message": " ".join(texte(detail.get("message")).split()),
                    "brut": json.dumps(extra, ensure_ascii=False) if extra else "",
                })

        erronnes = liste_de_textes(check.get("ppnErrones")) if check else set()
        ok = liste_de_textes(check.get("ppnOk")) if check else set()
        inconnus = liste_de_textes(check.get("ppnInconnus")) if check else set()

        if check is None:
            etat = "Échec technique"
        elif ppn in inconnus:
            etat = "PPN inconnu"
        elif lignes_ppn:
            etat = "Anomalies détectées"
        elif ppn in erronnes:
            etat = "Erreur signalée sans détail"
        elif ppn in ok:
            etat = "Sans anomalie"
        else:
            etat = "Indéterminé"

        for ligne in lignes_ppn:
            if ligne["priorite"]:
                priorites.add(ligne["priorite"])
            anomalies.append({
                "ppn": ppn, "titre": titre, "auteur": auteur, "type": type_doc,
                "date_modif": date_modif, "rcr": rcr, "lien": lien, **ligne,
            })

        synthese.append({
            "ppn": ppn, "titre": titre, "auteur": auteur, "type": type_doc,
            "date_modif": date_modif, "rcr": rcr, "etat": etat,
            "nb": len(lignes_ppn),
            "par_priorite": {
                p: sum(1 for l in lignes_ppn if l["priorite"] == p) for p in priorites
            },
            "lignes": lignes_ppn,
            "regles": ", ".join(dict.fromkeys(l["id"] for l in lignes_ppn if l["id"])),
            "zones": ", ".join(dict.fromkeys(
                z.strip() for l in lignes_ppn for z in l["zones"].split(",") if z.strip()
            )),
            "messages": " | ".join(messages_api),
            "lien": lien,
        })

        if etat in {"Échec technique", "PPN inconnu", "Erreur signalée sans détail", "Indéterminé"}:
            # Pour un échec technique, le journal donne déjà l'étape en cause.
            if not (etat == "Échec technique" and incidents.get(ppn)):
                execution.append([ppn, etat, ""])
        for evenement in incidents.get(ppn, []):
            probleme, detail = decrire_incident(evenement)
            execution.append([ppn, probleme, detail])

    return {
        "ppn_liste": ppn_liste,
        "synthese": synthese,
        "anomalies": anomalies,
        "execution": execution,
        "priorites": sorted(priorites),
    }


def ecrire_csv(path: Path, entetes: list[str], lignes: list[list[Any]]) -> None:
    """CSV compatible Excel français (UTF-8 avec BOM, séparateur point-virgule)."""
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(entetes)
        writer.writerows(lignes)


def ecrire_xlsx(path: Path, feuilles: list[dict[str, Any]]) -> None:
    """Écrit le classeur : en-têtes figés, filtres, couleurs et liens."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    classeur = Workbook()
    classeur.remove(classeur.active)

    for feuille in feuilles:
        ws = classeur.create_sheet(feuille["nom"])
        entetes = feuille["entetes"]
        ws.append(entetes)
        for cellule in ws[1]:
            cellule.font = Font(bold=True, color="FFFFFF")
            cellule.fill = PatternFill("solid", fgColor="1F4E78")
            cellule.alignment = Alignment(vertical="center", wrap_text=True)

        col_lien = feuille.get("col_lien")
        largeurs = [len(str(e)) for e in entetes]
        for i, ligne in enumerate(feuille["lignes"]):
            numero = i + 2
            couleur = feuille["couleurs"][i] if feuille.get("couleurs") else None
            for j, valeur in enumerate(ligne):
                cellule = ws.cell(row=numero, column=j + 1, value=valeur)
                if isinstance(valeur, str) and valeur.startswith(("=", "+", "-", "@")):
                    cellule.data_type = "s"  # jamais interprété comme formule
                cellule.alignment = Alignment(vertical="top", wrap_text=True)
                if couleur:
                    cellule.fill = PatternFill("solid", fgColor=couleur)
                if col_lien is not None and j == col_lien and valeur:
                    cellule.hyperlink = str(valeur)
                    cellule.font = Font(color="0563C1", underline="single")
                largeurs[j] = max(largeurs[j], len(str(valeur)) if valeur is not None else 0)

        for j, largeur in enumerate(largeurs):
            ws.column_dimensions[get_column_letter(j + 1)].width = min(max(largeur + 2, 8), 70)
        ws.freeze_panes = "A2"
        if feuille["lignes"]:
            ws.auto_filter.ref = ws.dimensions

    classeur.save(path)


def generer_synthese(dossier: Path) -> None:
    """Produit synthese_anomalies.xlsx et anomalies.csv dans le dossier."""
    donnees = collecter_synthese(dossier)
    priorites = donnees["priorites"]

    entetes_s = (
        ["PPN", "Titre", "Auteur", "Type document", "Date modification", "RCR", "État", "Nb anomalies"]
        + [f"Nb {p}" for p in priorites]
        + ["Règles", "Zones", "Messages API", "Lien Sudoc"]
    )
    lignes_s: list[list[Any]] = []
    couleurs_s: list[str] = []
    for s in donnees["synthese"]:
        lignes_s.append(
            [s["ppn"], s["titre"], s["auteur"], s["type"], s["date_modif"], s["rcr"], s["etat"], s["nb"]]
            + [s["par_priorite"].get(p, 0) for p in priorites]
            + [s["regles"], s["zones"], s["messages"], s["lien"]]
        )
        if s["etat"] == "Anomalies détectées":
            couleurs_s.append("F4B6B6" if s["par_priorite"].get("P1") else "FCE4D6")
        elif s["etat"] == "Sans anomalie":
            couleurs_s.append("E2EFDA")
        else:
            couleurs_s.append("D9D9D9")

    entetes_a = [
        "PPN", "Titre", "Auteur", "Type document", "Priorité", "Règle (id)", "Zones",
        "Message", "Date modification", "RCR", "Détail brut", "Lien Sudoc",
    ]
    lignes_a = [
        [a["ppn"], a["titre"], a["auteur"], a["type"], a["priorite"], a["id"], a["zones"],
         a["message"], a["date_modif"], a["rcr"], a["brut"], a["lien"]]
        for a in donnees["anomalies"]
    ]
    couleurs_a = [COULEURS_PRIORITE.get(a["priorite"], "FFF2CC") for a in donnees["anomalies"]]

    entetes_e = ["PPN", "Problème", "Détail"]
    lignes_e = donnees["execution"]

    ecrire_csv(dossier / "anomalies.csv", entetes_a, lignes_a)

    nb_avec = sum(1 for s in donnees["synthese"] if s["etat"] == "Anomalies détectées")
    print(f"\nSynthèse : {nb_avec} notice(s) avec anomalies sur {len(donnees['ppn_liste'])}, "
          f"{len(lignes_a)} anomalie(s) au total, {len(lignes_e)} point(s) à vérifier (onglet Exécution).")

    try:
        ecrire_xlsx(
            dossier / "synthese_anomalies.xlsx",
            [
                {"nom": "Synthèse", "entetes": entetes_s, "lignes": lignes_s,
                 "couleurs": couleurs_s, "col_lien": len(entetes_s) - 1},
                {"nom": "Anomalies", "entetes": entetes_a, "lignes": lignes_a,
                 "couleurs": couleurs_a, "col_lien": len(entetes_a) - 1},
                {"nom": "Exécution", "entetes": entetes_e, "lignes": lignes_e},
            ],
        )
        print(f"Fichier Excel : {(dossier / 'synthese_anomalies.xlsx').resolve()}")
    except ImportError:
        print("openpyxl n'est pas installé : python -m pip install openpyxl "
              "(le CSV anomalies.csv a été écrit).")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Récupère et archive les réponses brutes de l'API QualiMarc."
    )
    parser.add_argument(
        "--ppn-fichier",
        type=Path,
        help="Fichier texte UTF-8 contenant un PPN par ligne. Par défaut, utilise la liste intégrée.",
    )
    parser.add_argument(
        "--type-analyse",
        choices=("QUICK", "COMPLETE", "FOCUS"),
        default="QUICK",
        help="Type d'analyse QualiMarc (par défaut : QUICK).",
    )
    parser.add_argument(
        "--synthese",
        type=Path,
        metavar="DOSSIER",
        help="Régénère la synthèse d'un dossier de résultats existant, sans appel API.",
    )
    args = parser.parse_args()

    if args.synthese is not None:
        if not args.synthese.is_dir():
            print(f"Dossier introuvable : {args.synthese}", file=sys.stderr)
            return 2
        generer_synthese(args.synthese)
        return 0

    try:
        ppn_liste = lire_ppn(args.ppn_fichier)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2

    if not ppn_liste:
        print("Aucun PPN valide à traiter.", file=sys.stderr)
        return 2

    dossier_execution = Path("resultats") / horodatage()
    dossier_execution.mkdir(parents=True, exist_ok=False)
    journal = dossier_execution / "journal.jsonl"

    ecrire_json(
        dossier_execution / "parametres_execution.json",
        {
            "api_base": API_BASE,
            "date_debut": datetime.now().astimezone().isoformat(),
            "type_analyse": args.type_analyse,
            "nombre_ppn": len(ppn_liste),
            "ppn": ppn_liste,
            "timeout_secondes": TIMEOUT_SECONDS,
            "max_tentatives_reseau": MAX_NETWORK_RETRIES,
            "max_verifications_statut": MAX_STATUS_ATTEMPTS,
            "intervalle_statut_secondes": STATUS_INTERVAL_SECONDS,
        },
    )

    print(f"{len(ppn_liste)} PPN à traiter.")
    print(f"Résultats de cette exécution : {dossier_execution.resolve()}")
    compteurs = {"termine": 0, "non_confirme": 0, "echec": 0}

    with requests.Session() as session:
        session.headers.update({"User-Agent": "qualimarc-ppn-test/1.0"})
        for ppn in ppn_liste:
            try:
                etat = traiter_ppn(
                    ppn, session, dossier_execution, journal, args.type_analyse
                )
            except Exception as exc:
                # Une notice ne doit pas empêcher le traitement des suivantes.
                print(f"  Erreur inattendue pour {ppn}: {exc}")
                journaliser(
                    journal,
                    {
                        "evenement": "erreur_inattendue",
                        "ppn": ppn,
                        "erreur": repr(exc),
                    },
                )
                etat = "echec"
            compteurs[etat] += 1

    bilan = {
        "date_fin": datetime.now().astimezone().isoformat(),
        "nombre_ppn": len(ppn_liste),
        "compteurs": compteurs,
        "dossier_resultats": str(dossier_execution.resolve()),
    }
    ecrire_json(dossier_execution / "bilan.json", bilan)

    print("\nTerminé.")
    print(f"Analyses terminées : {compteurs['termine']}")
    print(f"Fin non confirmée : {compteurs['non_confirme']}")
    print(f"Échecs : {compteurs['echec']}")
    print(f"Archives : {dossier_execution.resolve()}")

    try:
        generer_synthese(dossier_execution)
    except Exception as exc:  # la synthèse ne doit jamais masquer le bilan
        print(f"Synthèse non générée : {exc!r}", file=sys.stderr)
    return 0 if compteurs["echec"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
