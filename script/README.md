# Script Python QualiMarc — v2

## Contenu
- `qualimarc.py` : script principal (liste des 21 PPN intégrée par défaut).
- `ppn.txt` : copie de la liste, utilisable en entrée si souhaité.

## Installation
```bash
python -m pip install requests openpyxl
```

## Exécution
```bash
python qualimarc.py                              # liste intégrée
python qualimarc.py --ppn-fichier ppn.txt        # liste depuis un fichier
python qualimarc.py --type-analyse COMPLETE      # analyse complète
python qualimarc.py --synthese resultats/<dossier>   # régénère la synthèse, sans appel API
```

## Résultats
Chaque lancement crée un dossier sous `resultats/` contenant :
- `synthese_anomalies.xlsx` (généré en fin d'exécution) :
  - **Synthèse** : une ligne par PPN (titre, auteur, état, nombre d'anomalies par priorité, règles, zones, lien Sudoc) ;
  - **Anomalies** : une ligne par anomalie (priorité, règle, zones, message) ;
  - **Exécution** : échecs techniques, PPN inconnus, incidents HTTP/réseau, fins d'analyse non confirmées ;
- `anomalies.csv` : l'onglet Anomalies en CSV (UTF-8, séparateur « ; ») ;
- `reponses_api/<PPN>/` : réponses brutes (`.body`), métadonnées HTTP (`.meta.json`), JSON décodés ;
- `journal.jsonl`, `parametres_execution.json`, `bilan.json`.

La synthèse est construite uniquement à partir des fichiers archivés : on peut la régénérer avec `--synthese` sans relancer les analyses.

## États possibles d'un PPN dans la synthèse
Sans anomalie · Anomalies détectées · Erreur signalée sans détail · PPN inconnu · Échec technique · Indéterminé.

Le script ne modifie aucune notice et ne calcule pas de score de qualité.
