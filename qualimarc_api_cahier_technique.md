# QualiMarc --- utiliser l'API pour évaluer une notice du Sudoc

**Document de travail pour préparer un script Python simple**\
Source principale : ABES, *Documentation QualiMarc, Outil d'analyse des
notices bibliographiques du Sudoc*, annexe 4 « Utiliser l'API de
QualiMarc », 2023.\
PDF :
https://documentation.abes.fr/aidequalimarc/QualiMarc_Annexe4_API.pdf\
API : `https://qualimarc.sudoc.fr/api/v1/`

## 1. Objectif

Ce document décrit les routes de l'API QualiMarc utiles pour lancer une
analyse de qualité d'une notice bibliographique du Sudoc identifiée par
son PPN, suivre l'avancement de l'analyse et récupérer les résultats.

Le futur script Python devra commencer par analyser **une seule
notice**, à partir d'un PPN fourni par l'utilisateur. Il affichera
ensuite les résultats retournés par QualiMarc, notamment les messages et
les détails d'erreurs.

> QualiMarc effectue l'analyse selon ses propres règles. Le script ne
> calcule pas lui-même un score de qualité : il interroge le service et
> présente les résultats qu'il renvoie.

## 2. Routes documentées

Toutes les routes ci-dessous sont documentées dans l'annexe 4 de l'ABES.
Le PDF indique l'en-tête `Content-Type: application/json` pour les
routes décrites.

  -------------------------------------------------------------------------------
  Fonction          Méthode           Endpoint                  Utilité
  ----------------- ----------------- ------------------------- -----------------
  Obtenir un        `GET`             `/getGeneratedId`         Obtenir
  identifiant                                                   l'identifiant
  d'analyse                                                     requis pour
                                                                lancer l'analyse
                                                                et en suivre
                                                                l'avancement

  Lancer une        `POST`            `/check`                  Envoyer le PPN et
  analyse                                                       le type d'analyse

  Consulter         `GET`             `/getStatus/{id}`         Obtenir le
  l'avancement                                                  pourcentage
                                                                d'avancement de
                                                                l'analyse

  Récupérer les     `GET`             `/{ppn}`                  Obtenir l'export
  résultats d'un                                                JSON des
  PPN                                                           résultats
                                                                QualiMarc pour la
                                                                notice

  Consulter les     `GET`             `/rules`                  Obtenir les
  règles                                                        règles de
                                                                catalogage au
                                                                format YAML

  Lister les jeux   `GET`             `/getRuleSets`            Obtenir les jeux
  de règles                                                     de règles
                                                                disponibles

  Lister les        `GET`             `/getFamillesDocuments`   Obtenir les
  familles de                                                   familles de
  documents                                                     documents
                                                                disponibles

  Lister les types  `GET`             `/getAnalyses`            Obtenir les types
  d'analyse                                                     d'analyse et le
                                                                nombre de règles
                                                                associé

  Vérifier l'état   `GET`             `/statusApplication`      Obtenir le statut
  du service                                                    de l'application
  -------------------------------------------------------------------------------

Les URL complètes sont construites en ajoutant le chemin à
`https://qualimarc.sudoc.fr/api/v1`.

## 3. Types d'analyse

Le champ `typeAnalyse` de la requête `/check` accepte trois valeurs :

-   `QUICK` : analyse rapide ;
-   `COMPLETE` : analyse complète ;
-   `FOCUS` : analyse ciblée.

Pour une analyse ciblée (`FOCUS`), l'API peut nécessiter des paramètres
complémentaires, notamment `famillesDocuments` et/ou `ruleSet`. Leurs
valeurs doivent être récupérées depuis les routes
`/getFamillesDocuments` et `/getRuleSets`, plutôt que devinées.

**Choix initial recommandé pour le script :** utiliser `QUICK` pour un
premier test simple. Le type pourra être rendu configurable par la
suite.

## 4. Déroulement d'une analyse

### Étape 1 --- Obtenir un identifiant

Appeler :

``` http
GET https://qualimarc.sudoc.fr/api/v1/getGeneratedId
Content-Type: application/json
```

La réponse fournit un identifiant `id` à réutiliser pour lancer
l'analyse et interroger son état.

Le format exact de la réponse doit être confirmé lors d'un appel réel au
service ; le script devra gérer les erreurs HTTP ou une réponse
inattendue.

### Étape 2 --- Lancer l'analyse

Envoyer une requête `POST` à :

``` http
POST https://qualimarc.sudoc.fr/api/v1/check
Content-Type: application/json
```

Le corps JSON documenté comporte les champs suivants :

``` json
{
  "id": 123,
  "ppnList": ["123456789"],
  "typeAnalyse": "QUICK",
  "famillesDocuments": [],
  "ruleSet": [],
  "isReplayed": false
}
```

Cet exemple illustre la structure attendue : `123` et `123456789` sont
des valeurs fictives. Pour une analyse `QUICK`, les listes
`famillesDocuments` et `ruleSet` sont laissées vides dans cet exemple.
Le comportement exact doit être validé par un test sur l'API.

  -----------------------------------------------------------------------
  Champ                               Rôle
  ----------------------------------- -----------------------------------
  `id`                                Obligatoire ; identifiant obtenu à
                                      l'étape 1

  `ppnList`                           Obligatoire ; liste des PPN à
                                      analyser

  `typeAnalyse`                       Obligatoire ; `QUICK`, `COMPLETE`
                                      ou `FOCUS`

  `famillesDocuments`                 Familles de documents enregistrées
                                      dans QualiMarc, notamment utiles
                                      pour une analyse ciblée

  `ruleSet`                           Jeux de règles enregistrés dans
                                      QualiMarc, notamment utiles pour
                                      une analyse ciblée

  `isReplayed`                        Booléen indicatif utilisé pour les
                                      statistiques de QualiMarc,
                                      signalant si l'analyse est relancée
  -----------------------------------------------------------------------

Selon le document ABES, une requête réussie renvoie HTTP `200`. En cas
d'échec, l'API renvoie un code HTTP approprié et un message explicatif
dans le corps de la réponse.

### Étape 3 --- Suivre l'avancement

Appeler périodiquement :

``` http
GET https://qualimarc.sudoc.fr/api/v1/getStatus/{id}
Content-Type: application/json
```

`{id}` doit être remplacé par l'identifiant de l'analyse. La route
renvoie un pourcentage d'avancement.

Le script devra attendre que l'analyse soit terminée avant de lire les
résultats. La forme exacte de la réponse et la valeur indiquant la fin
doivent être vérifiées lors d'un test réel. Il est préférable de prévoir
un intervalle d'attente raisonnable, un délai maximal et une gestion des
erreurs plutôt qu'une boucle infinie.

### Étape 4 --- Récupérer les résultats

Appeler :

``` http
GET https://qualimarc.sudoc.fr/api/v1/{ppn}
Content-Type: application/json
```

Cette route renvoie l'export JSON des résultats pour le PPN demandé.

La structure documentée contient notamment les éléments suivants :

``` json
{
  "resultRules": [
    {
      "ppn": "string",
      "dateModification": "string",
      "rcr": "string",
      "typeDocument": "string",
      "titre": "string",
      "auteur": "string",
      "isbn": "string",
      "ocn": "string",
      "messages": ["string"],
      "detailerreurs": [
        {
          "id": 0,
          "zones": ["string"],
          "priority": "string",
          "message": "string"
        }
      ]
    }
  ],
  "ppnAnalyses": ["string"],
  "ppnErrones": ["string"],
  "ppnOk": ["string"],
  "ppnInconnus": ["string"]
}
```

Les valeurs ci-dessus sont des exemples de types, pas des résultats
réels.

#### Principaux champs de résultat

  -----------------------------------------------------------------------
  Champ                               Signification d'après la structure
                                      documentée
  ----------------------------------- -----------------------------------
  `resultRules`                       Résultats détaillés associés aux
                                      règles pour le ou les PPN

  `ppn`                               PPN concerné

  `dateModification`                  Date de modification indiquée pour
                                      la notice

  `rcr`                               RCR associé dans le résultat

  `typeDocument`                      Type de document

  `titre`, `auteur`, `isbn`, `ocn`    Informations descriptives
                                      retournées

  `messages`                          Liste de messages associés au
                                      résultat

  `detailerreurs`                     Détails des erreurs ou alertes
                                      retournés

  `detailerreurs[].id`                Identifiant de règle ou de détail

  `detailerreurs[].zones`             Zones bibliographiques concernées

  `detailerreurs[].priority`          Priorité indiquée par QualiMarc

  `detailerreurs[].message`           Message explicatif

  `ppnAnalyses`                       PPN indiqués comme analysés

  `ppnErrones`                        PPN indiqués comme erronés

  `ppnOk`                             PPN indiqués comme corrects

  `ppnInconnus`                       PPN inconnus du service
  -----------------------------------------------------------------------

La documentation ne définit pas dans cette annexe une formule de score
numérique global. Le script ne devra donc pas inventer de note ni
interpréter arbitrairement les niveaux de priorité.

## 5. Périmètre conseillé pour la première version Python

### Entrée

-   Un PPN saisi dans le terminal.
-   Un type d'analyse, fixé à `QUICK` par défaut.

### Traitement

1.  Vérifier que le PPN saisi n'est pas vide.
2.  Obtenir un identifiant avec `/getGeneratedId`.
3.  Envoyer la requête d'analyse à `/check`.
4.  Suivre l'avancement avec `/getStatus/{id}` jusqu'à la fin, avec un
    délai maximal.
5.  Récupérer les résultats avec `/{ppn}`.
6.  Afficher le titre et les métadonnées disponibles, les messages, les
    détails d'erreurs et le statut du PPN.
7.  Signaler clairement les erreurs réseau, les erreurs HTTP et les
    réponses JSON inattendues.

### Affichage attendu

Le résultat terminal pourrait être présenté ainsi (exemple fictif) :

``` text
PPN : 123456789
Titre : Exemple de titre
Type de document : Livre

Statut QualiMarc : erroné

Détails :
- Priorité : ...
  Zones : 200, 210
  Message : ...

Messages complémentaires :
- ...
```

L'affichage doit rester fidèle aux données reçues. Si certains champs
sont absents ou si le PPN apparaît dans `ppnInconnus`, le script doit le
signaler sans planter.

## 6. Bibliothèque Python et robustesse

La bibliothèque `requests` suffit pour effectuer les appels HTTP :

``` bash
python -m pip install requests
```

Bonnes pratiques à intégrer :

-   définir une constante pour l'URL de base ;
-   utiliser un délai d'attente (`timeout`) sur chaque requête ;
-   appeler `raise_for_status()` ou vérifier explicitement les codes
    HTTP ;
-   gérer les erreurs de connexion, de délai dépassé et de décodage JSON
    ;
-   ne pas afficher un résultat comme définitif tant que l'analyse n'est
    pas terminée ;
-   limiter le nombre de tentatives de suivi de l'avancement ;
-   ne pas coder en dur un format de réponse non confirmé par un test
    réel.

## 7. Points à vérifier avant de finaliser le script

L'annexe ABES date de 2023. Il faudra confirmer sur le service actuel :

1.  le format exact de la réponse de `/getGeneratedId` ;
2.  le format de la réponse immédiate de `/check` ;
3.  la forme du pourcentage renvoyé par `/getStatus/{id}` et la valeur
    qui signale la fin ;
4.  si le résultat `/{ppn}` est disponible immédiatement après la fin du
    suivi ;
5.  le comportement pour un PPN inconnu, une notice déjà analysée ou une
    analyse en échec ;
6.  les paramètres requis selon le type d'analyse et les éventuelles
    limites d'utilisation du service.

Ces vérifications permettront d'éviter de supposer des détails que le
PDF ne précise pas.

## 8. Référence

ABES. *Documentation QualiMarc, Outil d'analyse des notices
bibliographiques du Sudoc*. Annexe 4 : « Utiliser l'API de QualiMarc »,
2023.

-   PDF :
    https://documentation.abes.fr/aidequalimarc/QualiMarc_Annexe4_API.pdf
-   Base de l'API : https://qualimarc.sudoc.fr/api/v1/
