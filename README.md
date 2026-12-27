# photos-importer

Range et importe des photos vers un **Nextcloud auto-hébergé** dans l'arborescence
`Photos/YYYY/MM` (mois zéro-paddé, ex. `Photos/2024/07/IMG_0042.JPG`).

Le dossier `Photos` du serveur n'est **pas** synchronisé par le client desktop
(trop volumineux) : tout passe soit par l'**API WebDAV** de Nextcloud, soit par
**rclone**.

Les commandes couvrent l'import, la copie et la conversion des photos :

| Commande | Rôle |
|---|---|
| `photos-import-folder` | Range un dossier de triage local, en local (`--dest`) ou par upload WebDAV (`--webdav`) |
| `photos-from-phone` | Téléphone branché en USB : copie du DCIM vers le triage, puis upload WebDAV |
| `photos-migrate-gdrive` | Migration Google Drive → Nextcloud, triée par date dans `Photos/YYYY/MM` |
| `photos-copy-folder` | Copie un dossier Drive **tel quel** (sans tri par date) vers tes Fichiers Nextcloud |
| `photos-convert-heic` | Convertit les HEIC/HEIF Nextcloud en JPEG, avec suppression explicite en option |

La date de prise de vue est lue en cascade — EXIF (`DateTimeOriginal` puis
`DateTime`) → pour les vidéos et sons, date via `ffprobe` → modtime distante
(rclone) → date de modification du fichier → instant présent — donc **aucun
fichier n'est jamais sauté** faute de métadonnées.

**Extensions prises en charge** : images `.jpg .jpeg .png .heic .heif .webp
.tif .tiff` ; vidéos `.mp4 .mov .m4v .avi .mkv .mts .m2ts .ts .mpg .mpeg .wmv
.3gp .webm .flv .vob .ogv .dv` ; sons `.wav .mp3 .m4a .aac .flac .ogg .wma`.
Toute autre extension est ignorée (comptée dans les « ignoré(s) »).

## Installation

Paquets système (Ubuntu) :

```bash
sudo apt install libimobiledevice6 libimobiledevice-utils rsync ffmpeg rclone
```

- `libimobiledevice6` / `libimobiledevice-utils` : accès à l'iPhone en USB ;
- `rsync` : copie du DCIM ;
- `ffmpeg` (donc `ffprobe`) : date de tournage des vidéos, **optionnel** ;
- `rclone` : migration Google Drive.

Installation Python (recommandé : `pipx`) :

```bash
pipx install .
pipx inject photos-importer pillow-heif   # optionnel : support HEIC
```

Dépendances Python : `Pillow` et `requests` (installées automatiquement).
`pillow-heif` est nécessaire pour lire les EXIF des `.HEIC` et pour la commande
`photos-convert-heic`.

## Identifiants Nextcloud

Crée un **mot de passe d'application** (jamais le mot de passe principal) :
Nextcloud → Réglages → Sécurité → **Nom de l'appareil**.

Puis un fichier env dédié, en permissions 600 uniquement :

```bash
install -m 600 /dev/null ~/.config/photos-nextcloud.env
cat > ~/.config/photos-nextcloud.env <<'EOF'
NC_URL=https://cloud.example.org/remote.php/dav/files/<ton-user>
NC_USER=<ton-user>
NC_TOKEN=<mot-de-passe-d-application>
EOF
chmod 600 ~/.config/photos-nextcloud.env
```

Ce fichier ne doit jamais être commité. `photos-import-folder` accepte aussi
directement les variables d'environnement `NC_URL` / `NC_USER` / `NC_TOKEN` ou
les options `--webdav`, `--user`, `--token`.

## Configuration rclone (migration Google Drive)

Deux remotes à créer avec `rclone config` :

**1. `drive` — Google Drive, scope read-only** (la migration ne doit jamais
pouvoir modifier le Drive) :

```text
n) New remote
name> drive
Storage> drive
client_id> (laisser vide, celui de rclone convient)
client_secret> (laisser vide)
scope> 1        # 1 = read-only : accès en lecture seule
root_folder_id> (laisser vide)
service_account_file> (laisser vide)
Edit advanced config? n
Use auto config? y   # OAuth dans le navigateur
```

**2. `nc` — Nextcloud en WebDAV** :

```text
n) New remote
name> nc
Storage> webdav
url> https://cloud.example.org/remote.php/dav/files/<ton-user>
vendor> nextcloud
user> <ton-user>
pass> <mot-de-passe-d-application>   # caché par rclone (obscuré dans la config)
```

Vérifie que les deux remotes répondent :

```bash
rclone lsd drive:
rclone lsd nc:
```

## Les commandes

### `photos-import-folder` — ranger un dossier de triage

```bash
# Mode local : ~/Triage -> ~/Photos/YYYY/MM (déplacement)
photos-import-folder ~/Triage

# Mode local explicite, en copie (la source est conservée)
photos-import-folder ~/Triage --dest /srv/nextcloud/data/<user>/files/Photos --copy

# Mode WebDAV : upload vers Nextcloud, suppression du local après upload confirmé
photos-import-folder ~/Triage --webdav
photos-import-folder ~/Triage --webdav --remote-dir Photos --copy
photos-import-folder ~/Triage --webdav --cutoff-date 2024-07-01

# Simulation (rien n'est déplacé, copié, uploadé ni supprimé)
photos-import-folder ~/Triage --webdav --dry-run
```

- En mode WebDAV, un fichier distant de même nom est un doublon (les noms
  `IMG_xxxx` de la pellicule sont uniques) : il est ignoré, et le fichier local
  est supprimé **uniquement** si l'upload a abouti (sauf `--copy`).
- En mode local, la déduplication se fait par empreinte SHA-256 : contenu
  identique = doublon ; nom identique mais contenu différent = suffixe `_1`, `_2`…
- Les vidéos sont uploadées en streaming (PUT WebDAV avec descripteur de
  fichier) : pas de limite mémoire, pas de limite d'upload de l'interface web.
- Code de sortie : `1` si au moins une erreur, `0` sinon.
- Avec `--cutoff-date YYYY-MM-DD`, seuls les fichiers datés de ce jour ou après
  sont rangés ; les fichiers antérieurs sont ignorés et conservés dans la source.

### `photos-from-phone` — téléphone en USB

Branche le téléphone déverrouillé en mode transfert de fichiers (« Faire confiance »
sur iPhone, « Transfert de fichiers / Android Auto » sur Fairphone), puis :

```bash
photos-from-phone                 # DCIM -> ~/Triage, puis upload WebDAV
photos-from-phone --dry-run       # simulation complète (rsync inclus)
photos-from-phone --triage ~/Triage --remote-dir Photos
photos-from-phone --cutoff-date 2024-07-01 --remote-dir Photos
```

Le script découvre le point de montage GVfs
(`/run/user/$UID/gvfs/gphoto2:host=*` ou `mtp:host=*`) — **échec explicite si
aucun téléphone n'est monté** — recherche le `DCIM/` à la racine ou dans un
dossier de stockage MTP comme `Espace de stockage interne partagé/DCIM`, puis le
copie avec `rsync -rltv --ignore-existing` (rien n'est supprimé du téléphone).
Les fichiers `.trashed-*` de la corbeille Android sont exclus du rsync et ignorés
pendant le rangement, y compris s'ils sont déjà dans `~/Triage`. Le script charge
ensuite `~/.config/photos-nextcloud.env` (chmod 600 attendu) puis lance l'upload
WebDAV. `--cutoff-date YYYY-MM-DD` filtre sur la même date que celle utilisée
pour le classement (EXIF, puis dates de repli) ; la date limite est incluse et
les médias plus anciens restent dans `~/Triage`.

### `photos-migrate-gdrive` — migration Google Drive → Nextcloud

```bash
photos-migrate-gdrive --dry-run            # plan, dates estimées (modtime Drive)
photos-migrate-gdrive --limit 50           # lot d'essai
photos-migrate-gdrive                      # tout migrer
photos-migrate-gdrive --source Photos --dest Photos --drive-remote drive --nc-remote nc
```

Flux : listing récursif `rclone lsjson` du Drive et de `Photos/` côté
Nextcloud (aucun téléchargement à ce stade) → index des fichiers déjà migrés
(**même nom + même taille = migré, sauté** — test aussi sur les variantes
`nom_1.ext`, `nom_2.ext`… pour qu'une relance ne recrée jamais de suffixe) →
pour chaque fichier restant :
téléchargement **streamé** dans un unique fichier temporaire (`rclone cat` vers
un descripteur, jamais en RAM), lecture de la date (mêmes fonctions que le
trieur), `rclone mkdir` (idempotent) puis `rclone copyto` vers
`Photos/YYYY/MM/NOM`. Nom en collision avec contenu différent : suffixe `_1`, `_2`…

Un seul fichier temporaire à la fois : la migration est **relançable**, une
interruption reprend où elle s'était arrêtée. En `--dry-run`, les dates
affichées sont estimées (modtime Drive), car lire l'EXIF exige le contenu.

### `photos-copy-folder` — copier un dossier Drive tel quel

Pour recopier un dossier entier (documents, etc.) dans tes Fichiers
Nextcloud **sans tri par date**, avec sa structure :

```bash
# gdrive:Travail -> racine de tes Fichiers Nextcloud (nextcloud:Travail)
photos-copy-folder --drive-remote gdrive --nc-remote nextcloud --source Travail

# dossier avec espaces, vers un sous-dossier précis
photos-copy-folder --drive-remote gdrive --nc-remote nextcloud --source '2015 ski' --dest 'Documents/2015 ski'

# simulation : affiche ce qui serait copié
photos-copy-folder --drive-remote gdrive --nc-remote nextcloud --source Travail --dry-run
```

C'est un `rclone copy` (jamais `sync --delete`) : **idempotent** (les fichiers
déjà copiés — même taille + même modtime — sont ignorés à la relance) et
**aucune suppression** des deux côtés. Les dossiers de destination sont créés
au fur et à mesure : **aucun chemin n'a besoin d'exister à l'avance**. La
commande tourne en verbeux (`-v --stats-one-line --stats 10s`) : chaque
fichier copié/ignoré est logué, avec un résumé sur une ligne toutes les 10 s.
Pratique dans `tmux ... | tee log`.

Note sur les `NOTICE: ... Duplicate object found in source - ignoring` :
Google Drive autorise plusieurs fichiers de **même nom dans le même dossier** ;
rclone n'en copie qu'un (les autres ont le même chemin). Ce ne sont pas des
erreurs — vérifie avec `rclone lsl gdrive:Photos --recursive | wc -l` (source,
doublons compris) vs `rclone lsl nextcloud:Photos --recursive | wc -l` (destination).

### `photos-convert-heic` — convertir les HEIC Nextcloud en JPEG

Le **JPEG** est le meilleur choix pour des photos dans une galerie web : il est
beaucoup plus léger que le PNG et compatible avec tous les navigateurs. Le PNG
reste utile pour la transparence ou une image sans perte, rarement nécessaire
pour des photos d'iPhone.

```bash
# Aperçu récursif : aucun téléchargement et aucune écriture Nextcloud
photos-convert-heic --nc-remote nc --source Photos --dry-run

# Essai réel sur trois photos : crée trois JPEG et conserve les trois HEIC
photos-convert-heic --nc-remote nc --source Photos --limit 3

# Conversion de tous les HEIC/HEIF dont le JPEG manque, sans suppression
photos-convert-heic --nc-remote nc --source Photos
```

La commande parcourt `Photos` récursivement, sans tenir compte de la casse des
extensions `.heic` et `.heif`. Chaque JPEG est créé **dans le même dossier** que
sa source, avec le même nom et l'extension `.jpg`. La qualité JPEG est de 90 ;
l'orientation, les EXIF et le profil colorimétrique ICC sont conservés. Si le
JPEG cible existe déjà, il n'est pas écrasé.

#### Supprimer les HEIC explicitement

La suppression est désactivée par défaut. Deux modes **mutuellement exclusifs**
permettent de la demander en deux étapes.

**Étape 1 — convertir les JPEG manquants, puis supprimer leur HEIC :**

```bash
# Aperçu des conversions et suppressions, sans rien modifier
photos-convert-heic --nc-remote nc --source Photos --delete-originals --limit 3 --dry-run

# Essai sur trois conversions
photos-convert-heic --nc-remote nc --source Photos --delete-originals --limit 3

# Puis traitement de tous les JPEG manquants
photos-convert-heic --nc-remote nc --source Photos --delete-originals
```

Dans ce mode, le HEIC n'est supprimé qu'après l'upload du JPEG et une nouvelle
vérification de sa présence sur Nextcloud. Les anciens couples HEIC/JPEG sont
ignorés par cette étape.

**Étape 2 — nettoyer les HEIC dont le JPEG existait déjà :**

```bash
# Aperçu des trois premiers nettoyages, sans rien supprimer
photos-convert-heic --nc-remote nc --source Photos --delete-existing-originals --limit 3 --dry-run

# Essai sur trois anciens couples
photos-convert-heic --nc-remote nc --source Photos --delete-existing-originals --limit 3

# Puis nettoyage de tous les anciens couples
photos-convert-heic --nc-remote nc --source Photos --delete-existing-originals
```

Cette seconde étape **ne reconvertit pas les images** : utilise-la seulement
après avoir vérifié les JPEG existants. Le JPEG est revérifié juste avant chaque
suppression et reste conservé. Dans les deux modes, `--dry-run` ne supprime
rien, un échec laisse le HEIC en place et les cibles ambiguës partagées par
plusieurs HEIC ne sont jamais nettoyées automatiquement.

Adapte `--nc-remote` si ton remote rclone s'appelle `nextcloud` plutôt que `nc`.
Si `pillow-heif` manque, installe-le avec `pipx inject photos-importer pillow-heif`.

## Ce que les scripts ne font jamais

- **Ne suppriment aucune source sans certitude** : le fichier local n'est
  effacé qu'après un upload WebDAV confirmé (201/204) ; le téléphone n'est
  jamais purgé (`rsync` sans `--delete`, `--ignore-existing`) ; le Drive est
  configuré en scope **read-only**. La suppression des HEIC exige une option
  explicite et une vérification du JPEG juste avant le DELETE.
- **Ne re-traitent rien** à la relance : déduplication par nom/taille (rclone) ou
  par SHA-256 (local), `--ignore-existing` côté rsync. La conversion HEIC ignore
  les JPEG déjà présents et conserve les originaux sauf option de suppression.
- **Ne committent aucun secret** : fichier env en chmod 600, mot de passe
  d'application Nextcloud, mot de passe rclone obscurci dans `~/.config/rclone/`.
- **Ne sautent aucun fichier** faute de date (cascade de repli jusqu'à l'instant
  présent).

## Dépannage

- **Gros fichiers** : l'upload WebDAV est streamé (PUT par blocs) — les limites
  d'upload de l'interface web ne s'appliquent pas au WebDAV. Côté rclone, la
  migration ne garde qu'un fichier temporaire à la fois sur le disque.
- **Google Photos vs Drive** : la migration lit le remote `drive` (Google
  Drive). Les photos de Google Photos qui ne sont pas dans Drive (dossier
  « Photos » de Photos, albums partagés…) ne passent pas par ce chemin —
  exporte-les d'abord (Google Takeout) vers le Drive.
- **EXIF perdu** : avec l'option « Stockage économisé » de Google Photos,
  l'EXIF (dont la date de prise de vue) peut être absent des fichiers
  téléchargés. Le script retombe alors sur la modtime Drive en
  `photos-migrate-gdrive`, et sur la date de modification du fichier en mode
  local — les photos sont rangées, mais dans le mois de la sauvegarde plutôt
  que de la prise de vue.
- **« 413 Payload Too Large » (Cloudflare) sur les grosses vidéos** : Cloudflare
  refuse tout corps de requête > 100 Mo (plans Free/Pro) et rclone envoie sinon
  la vidéo en un seul PUT. Solution : l'upload **chunké** de Nextcloud —
  `photos-migrate-gdrive` et `photos-copy-folder` détectent automatiquement le
  flag supporté par ton rclone et passent `--webdav-nextcloud-chunk-size=5M`
  (rclone >= 1.65) ou `--webdav-chunk-size=5M` (plus ancien, ex. 1.60 d'Ubuntu
  24.04) : morceaux de 5 Mio, sous les deux limites (Cloudflare 100 Mo et
  Nextcloud 10 Mio par défaut). Ajuste avec la variable d'environnement
  `RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE=50M` (lue nativement par rclone ; le flag
  n'est alors plus passé). Sans passer par le code :
  `rclone config update nextcloud nextcloud_chunk_size 5M` (rclone récent) ou
  `rclone config update nextcloud chunk_size 5M` (rclone ancien).
  Alternative radicale : un sous-domaine **DNS-only** (nuage gris, non proxifié)
  pointant vers le serveur, en `url` du remote — penser alors aux limites côté
  serveur (nginx `client_max_body_size`, PHP `upload_max_filesize`/`post_max_size`).
  Les fichiers en erreur ne sont pas marqués migrés : une relance les retente.
- **Écriture directe dans `data/` du serveur** : si tu écris directement dans
  `data/<user>/files/...` (hors WebDAV/rclone), Nextcloud ne voit pas les
  nouveaux fichiers : lance `sudo -u www-data php occ files:scan --all`
  (ou `occ files:scan <user>`).
- **HEIC sans `pillow-heif`** : lors de l'import, avertissement affiché et date de
  modification utilisée en repli ; `photos-convert-heic` refuse de télécharger
  les fichiers. Installe l'extra : `pipx inject photos-importer pillow-heif`.
- **Téléphone non détecté** : vérifie `ls /run/user/$UID/gvfs/` après avoir
  déverrouillé l'iPhone et validé « Faire confiance » ; installe
  `libimobiledevice6 libimobiledevice-utils`.
- **« échec de l'upload » pendant la migration** : le message affiche désormais
  la stderr de rclone (HTTP 401/403, dossier introuvable…). Vérifie le remote
  Nextcloud : `rclone config show nextcloud` — `url` doit contenir
  `/remote.php/dav/files/<user>`, `vendor = nextcloud`, et `pass` doit être le
  **mot de passe d'application**. Teste à la main :
  `echo test > /tmp/t.txt && rclone copyto /tmp/t.txt nextcloud:Photos/t.txt -v`.
- **Migration longue** : par conception, chaque fichier est téléchargé du
  Drive puis renvoyé vers Nextcloud, un seul à la fois (relançable). Lance la
  commande dans `tmux`/`screen` ou la nuit ; la progression `[i/total]` avance,
  et une relance ne re-traite que ce qui manque. Les commandes passent stdout
  en buffering ligne : `... | tee ~/mig.log` affiche la progression en direct
  (sinon le log reste vide à cause du buffering par blocs de Python). Pour
  suivre la progression autrement : `rclone lsl nextcloud:Photos --recursive | wc -l`.

## Développement

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest          # tests unitaires (pas de vrai serveur requis)
ruff check .    # lint
```

Structure : `dates.py` (EXIF/ffprobe/modtime), `dedup.py` (SHA-256, suffixes,
index nom→tailles), `nextcloud_dav.py` (MKCOL/PROPFIND/PUT), `rclone.py`
(lsjson/cat/mkdir/copyto/deletefile), `heic.py` (conversion JPEG), `config.py` (env),
`organize.py` (logique de rangement), `cli/` (les commandes).
