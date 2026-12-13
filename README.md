# Pronote Downloader

Télécharge **tous** les fichiers de ton Pronote depuis le début de l'année scolaire et les range automatiquement dans **un dossier par matière**.

- Connexion par **QR code**, une seule fois : ensuite le script se connecte tout seul.
- Télécharge les pièces jointes du **Contenu et ressources pédagogiques** (cours) et du **Travail à faire** (devoirs). Les informations / sondages sont disponibles avec `--infos`.
- Les **liens** sont enregistrés en raccourcis `.url`.
- **Aucun doublon** : un fichier déjà téléchargé n'est jamais retéléchargé.
- Téléchargement de **toutes les matières** ou seulement de certaines.

> Outil non officiel, basé sur la bibliothèque [pronotepy](https://github.com/bain3/pronotepy). Il ne télécharge que **tes propres** documents, avec **ton** compte. Si Pronote change son fonctionnement, il peut cesser de marcher jusqu'à une mise à jour.

---

## 1. Installation

Il faut Python 3 (testé avec 3.12 ; prévu pour 3.15).

1. Place ces fichiers dans un même dossier : `pronote_downloader.py`, `requirements.txt`, `README.md`.
2. Ouvre un terminal dans ce dossier et installe les dépendances :

```
pip install -r requirements.txt
```

Sous Windows, si `pip` n'est pas reconnu : `py -m pip install -r requirements.txt`.

---

## 2. Première connexion (une seule fois)

### 2.1 Générer le QR code dans Pronote

1. Connecte-toi à Pronote (navigateur) avec ton compte élève.
2. Cherche la rubrique de l'**application mobile** (dans « Mes données » / « Compte », le nom exact dépend de la version) et clique sur **Générer un QR code**.
3. Choisis un **code PIN à 4 chiffres** et retiens-le.
4. Fais une **capture d'écran** du QR code (recadre bien autour du code) et enregistre-la sous le nom **`qrcode.png`**, à côté du script.

⚠ Le QR code **expire au bout de quelques minutes** (une dizaine environ) : fais la capture et lance la commande suivante tout de suite.

### 2.2 Lancer la connexion

```
python pronote_downloader.py connexion
```

Le script lit `qrcode.png`, te demande ton code PIN, se connecte et enregistre un jeton dans **`credentials.json`**. C'est ce fichier qui rend la connexion « permanente » : tu n'auras plus besoin du QR code.

Tu peux supprimer `qrcode.png` après la connexion réussie.

> 🔒 **`credentials.json` donne accès à ton compte Pronote.** Ne le partage jamais, ne le mets pas sur GitHub ni dans un cloud partagé.

### Comment fonctionne le jeton ?

Pronote **renouvelle le jeton à chaque connexion** et l'ancien devient inutilisable. Le script réenregistre donc automatiquement `credentials.json` à chaque lancement. Conséquences :

- Ne copie pas `credentials.json` sur plusieurs ordinateurs : seul le dernier à s'être connecté fonctionnera.
- Ne lance pas deux copies du script en même temps.
- Si le jeton ne marche plus (long arrêt, interruption brutale pendant la connexion, QR code regénéré, etc.), refais l'étape 2 avec un **nouveau** QR code.

---

## 3. Utilisation

```
python pronote_downloader.py <commande> [options]
```

Si tu n'écris aucune commande, c'est `telecharger` qui est lancée.

### Les commandes

| Commande | Rôle |
|---|---|
| `connexion` | Première connexion avec `qrcode.png` (à faire une seule fois). |
| `matieres` | Affiche les matières qui contiennent des fichiers, avec leur nombre de fichiers et de liens. Ne télécharge rien. |
| `telecharger` | Télécharge les fichiers (tout, ou seulement certaines matières). |
| `scanner` | Analyse Pronote **sans rien télécharger** et indique quels fichiers ont été **ajoutés depuis le dernier scan**, et combien ne sont pas encore téléchargés. |
| `marquer` | Marque tout ce qui existe actuellement sur Pronote comme **déjà téléchargé**, sans rien télécharger. |

### Exemples

Tout télécharger, depuis le début de l'année :

```
python pronote_downloader.py telecharger
```

Voir d'abord quelles matières existent (et comment elles s'écrivent) :

```
python pronote_downloader.py matieres
```

Télécharger **une seule matière** :

```
python pronote_downloader.py telecharger --matiere "Mathématiques"
```

Télécharger **plusieurs matières** (répète l'option) :

```
python pronote_downloader.py telecharger -m "Mathématiques" -m "Physique" -m "Histoire"
```

Choisir les matières dans une liste numérotée :

```
python pronote_downloader.py telecharger --choisir
```

Voir ce qui serait téléchargé, sans rien écrire :

```
python pronote_downloader.py telecharger --simuler
```

Télécharger seulement une période :

```
python pronote_downloader.py telecharger --depuis 2026-11-01 --jusqua 2026-12-15
```

Voir ce qui a été ajouté sur Pronote depuis la dernière fois, sans rien télécharger :

```
python pronote_downloader.py scanner
```

- Le **premier scan** sert de point de départ (il affiche seulement les totaux ; ajoute `--liste` pour tout voir).
- Aux scans suivants, le script liste, par matière, les éléments **ajoutés depuis le scan précédent** (nom, type, date) et affiche le nombre de fichiers **déjà téléchargés** et **à télécharger**.
- Chaque scan est mémorisé dans `dernier_scan.json`. Avec `--ne-pas-memoriser`, le scan n'est pas enregistré et le prochain se comparera toujours au précédent.
- Le scan accepte `-m` / `--matiere`, `--choisir`, `--depuis`, `--jusqua`, `--sans-devoirs`, `--infos`.

Marquer tous les fichiers actuels comme déjà téléchargés (par exemple si tu les as déjà récupérés à la main) :

```
python pronote_downloader.py marquer
```

Ensuite, `telecharger` ne récupérera que les fichiers ajoutés sur Pronote **après** ce marquage. Tu peux aussi marquer une seule matière (`marquer -m "Histoire"`) ou voir combien d'éléments seraient marqués sans rien enregistrer (`marquer --simuler`).

### Choix de la matière : comment ça marche ?

- La comparaison ignore les **majuscules et les accents** : `mathematiques`, `Mathématiques` et `MATHEMATIQUES` sont équivalents.
- Il suffit d'écrire **une partie du nom** : `--matiere phys` trouve « Physique-Chimie ».
- `maths` fonctionne aussi pour « Mathématiques ».
- Si le nom ne correspond à rien, le script affiche les matières disponibles et des suggestions.
- Si une partie de nom correspond à plusieurs matières, elles sont toutes téléchargées. Utilise le nom complet pour être précis.
- Les noms exacts sont ceux que Pronote utilise : la commande `matieres` te les donne.

### Toutes les options

Options de `telecharger` :

| Option | Effet |
|---|---|
| `-m NOM`, `--matiere NOM` | Ne télécharge que cette matière. Répétable. |
| `--choisir` | Affiche les matières numérotées et te laisse choisir. |
| `--simuler` | N'écrit rien, affiche seulement ce qui serait téléchargé. |
| `--forcer` | Ignore la mémoire des fichiers déjà téléchargés et vérifie tout à nouveau (les fichiers identiques déjà présents ne sont pas dupliqués). |

Options de `scanner` : `-m NOM` / `--matiere NOM`, `--choisir`, `--liste` (affiche aussi les listes complètes), `--ne-pas-memoriser` et `--fichier-scan CHEMIN` (défaut : `dernier_scan.json`), plus les options de période ci-dessous.

Options de `marquer` : `-m NOM` / `--matiere NOM`, `--choisir` et `--simuler`, qui fonctionnent comme pour `telecharger`, plus les options de période ci-dessous.

Options communes à `telecharger` et `matieres` :

| Option | Effet |
|---|---|
| `--depuis AAAA-MM-JJ` | Date de début (défaut : début de l'année scolaire). |
| `--jusqua AAAA-MM-JJ` | Date de fin (défaut : fin de l'année scolaire). |
| `--sans-devoirs` | Ne parcourt pas le « Travail à faire » (seulement le contenu et ressources pédagogiques). |
| `--infos` | Inclut aussi les pièces jointes des informations / sondages (rangées dans `_Informations`). |
| `--debug` | Enregistre les réponses brutes de Pronote dans `Pronote/_debug/` (utile pour diagnostiquer un problème). |

Options communes à toutes les commandes :

| Option | Effet |
|---|---|
| `--dossier CHEMIN` | Dossier de destination (défaut : `Pronote` à côté du script). |
| `--identifiants CHEMIN` | Fichier de connexion (défaut : `credentials.json`). |
| `--etat CHEMIN` | Registre des fichiers déjà téléchargés (défaut : `telechargements.json`, à côté du script). |
| `--qr CHEMIN` | Image du QR code (défaut : `qrcode.png`). |
| `--code-compte CODE` | Code de sécurité du compte, seulement si la double authentification est activée. |

Option de `connexion` :

| Option | Effet |
|---|---|
| `--pin 1234` | Donne le code PIN directement (sinon il est demandé, sans s'afficher à l'écran). |

---

## 4. Résultat

```
Pronote/
├── Mathématiques/
│   ├── cours_chapitre_1.pdf
│   ├── exercices.pdf
│   └── khan-academy.org_maths.url
├── Physique-Chimie/
│   └── tp1.pdf
├── Histoire/
│   └── ...
├── _Informations/            (seulement avec --infos)
```

À côté du script, trois fichiers privés : `credentials.json` (connexion), `telechargements.json` (registre des fichiers déjà téléchargés) et `dernier_scan.json` (mémoire du dernier scan).

- Un dossier par matière, avec les fichiers de la matière directement dedans.
- Les noms de fichiers sont ceux de Pronote, nettoyés des caractères interdits sous Windows. Si deux fichiers **différents** portent le même nom, le second devient `nom (2).pdf`.
- Les liens deviennent des raccourcis `.url` : un double-clic ouvre la page dans le navigateur.
- Si une pièce jointe n'est rattachée à aucune matière, elle va dans `Sans matière`.

---

## 5. Comment les doublons sont évités

Le fichier **`telechargements.json`**, rangé **à côté du script** (et non dans le dossier `Pronote`), note chaque téléchargement **dès qu'il est terminé**. Il mémorise :

1. une **clé stable** pour chaque pièce jointe téléchargée (ou marquée avec `marquer`) : matière + date de première publication + nom du fichier. (L'identifiant interne que Pronote donne aux fichiers change à chaque connexion, il ne peut donc pas servir de référence.) ;
2. l'**empreinte (SHA-256) du contenu** de chaque fichier, par matière ;
3. les **liens** déjà enregistrés.

Conséquences :

- Relancer le script ne retélécharge **rien** de ce qui a déjà été récupéré : seuls les nouveaux fichiers arrivent. Tu peux donc le lancer chaque semaine.
- Tu peux **déplacer, renommer ou supprimer** les fichiers téléchargés, ou même le dossier `Pronote` entier : ils ne seront **jamais** retéléchargés, car le registre ne dépend pas de leur emplacement.
- Un **même fichier posté plusieurs fois** sur Pronote (dans plusieurs cours ou devoirs) n'est compté et téléchargé **qu'une seule fois**, avec la date de sa première publication.
- Si un même document est ajouté de nouveau avec un autre identifiant, son contenu identique est détecté et il n'est conservé qu'une fois par matière.
- Tu peux interrompre avec `Ctrl+C` sans rien perdre.
- Pour tout retélécharger, utilise `--forcer` ou supprime `telechargements.json`.
- Si un enseignant renomme un fichier ou le rattache à une autre date, il est considéré comme nouveau.
- Garde `telechargements.json` : si tu le perds, le script ne saura plus ce qui a été téléchargé. Un registre créé par une version précédente du script (qui se basait sur les identifiants Pronote) ne fonctionne plus : relance `marquer` ou `telecharger` pour le reconstruire.

## 6. Problèmes fréquents

| Message / symptôme | Solution |
|---|---|
| `Aucun QR code lisible dans l'image` | Recadre la capture autour du QR code, évite les reflets, et vérifie qu'il n'a pas expiré. |
| `Code PIN incorrect pour ce QR code` | Le PIN doit être celui choisi à la génération de ce QR code précis. |
| `Connexion avec le jeton enregistré impossible` | Le jeton est périmé : génère un nouveau QR code et relance `connexion`. |
| Le script demande un code de sécurité | Ton compte a la double authentification : ajoute `--code-compte XXXX`. |
| `Aucune matière ne correspond à ...` | Lance `matieres` pour voir les noms exacts. |
| Il manque des fichiers, ou une matière s'appelle « Sans matière » | Relance avec `--debug` : les réponses brutes de Pronote sont enregistrées dans `Pronote/_debug/` et permettent de voir ce qui diffère dans ton établissement. |
| Des échecs sont listés à la fin | Relance simplement la commande : seuls les fichiers manquants sont retentés. |
| Le téléchargement est long | Normal pour une année entière : le script parcourt les semaines une par une. Les exécutions suivantes sont aussi longues à parcourir, mais ne retéléchargent rien. |

---

## 7. Limites

- Messagerie (pièces jointes des messages), notes et bulletins ne sont pas téléchargés.
- Le script est écrit pour un compte **élève** (les comptes parents sont reconnus par l'adresse du QR code, mais non testés).
- Ce script a été testé avec un faux serveur Pronote (extraction, tri par matière, anti-doublons, lecture du QR code). La connexion à un vrai serveur dépend de ton établissement et de la version de pronotepy : si quelque chose ne va pas, `--debug` aide à comprendre.
