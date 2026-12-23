"""Wrappers subprocess autour de rclone : lsjson / cat / mkdir / copyto / deletefile.

Toutes les fonctions lèvent RcloneError en cas d'échec, avec la sortie stderr
de rclone tronquée dans le message (pour rendre les erreurs WebDAV lisibles).
"""

from __future__ import annotations

import json
import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO

TAILLE_CHUNK_NEXTCLOUD = "5M"
"""Taille des morceaux d'upload Nextcloud (chunked upload).

5 Mio reste sous la limite Cloudflare (100 Mo par requête sur les plans
Free/Pro) et sous la limite par défaut de Nextcloud (10 Mio). Ajustable via
la variable d'environnement RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE (lue nativement
par rclone : dans ce cas le flag n'est pas passé).
"""


class RcloneError(RuntimeError):
    """Échec d'une commande rclone (message enrichi de la stderr)."""


def _stderr(resultat: subprocess.CompletedProcess) -> str:
    """Extrait la stderr (bytes ou str) d'un CompletedProcess, aplatie, tronquée à 300 car."""
    err = resultat.stderr or ""
    if isinstance(err, bytes):
        err = err.decode(errors="replace")
    return " ".join(err.split())[:300]


def lsjson(remote: str, chemin: str) -> list[dict]:
    """Listing récursif d'un remote rclone, comme liste de dictionnaires.

    Aucun contenu n'est téléchargé à ce stade. Lève RcloneError si échec.
    """
    cmd = ["rclone", "lsjson", f"{remote}:{chemin}", "--recursive"]
    resultat = subprocess.run(cmd, capture_output=True, text=True)
    if resultat.returncode != 0:
        raise RcloneError(f"rclone lsjson {remote}:{chemin} a échoué : {_stderr(resultat)}")
    return json.loads(resultat.stdout or "[]")


def fichier_existe(remote: str, chemin: str) -> bool:
    """Vérifie qu'un fichier distant existe sans récursivité."""
    cmd = ["rclone", "lsjson", f"{remote}:{chemin}"]
    resultat = subprocess.run(cmd, capture_output=True, text=True)
    if resultat.returncode != 0:
        raise RcloneError(f"rclone lsjson {remote}:{chemin} : {_stderr(resultat)}")
    try:
        entrees = json.loads(resultat.stdout or "[]")
    except json.JSONDecodeError as e:
        raise RcloneError(f"rclone lsjson {remote}:{chemin} : JSON invalide") from e
    return any(not entree.get("IsDir") for entree in entrees)


def cat(remote: str, chemin: str, destination: BinaryIO) -> None:
    """Télécharge un fichier du remote vers un descripteur ouvert en écriture.

    Le flux est streamé vers le disque : jamais de chargement en RAM.
    Lève RcloneError si le téléchargement échoue.
    """
    resultat = subprocess.run(
        ["rclone", "cat", f"{remote}:{chemin}"],
        stdout=destination,
        stderr=subprocess.PIPE,
    )
    if resultat.returncode != 0:
        raise RcloneError(f"rclone cat {remote}:{chemin} : {_stderr(resultat)}")


def mkdir(remote: str, chemin: str) -> None:
    """Crée un dossier distant (idempotent : « existe déjà » est un succès).

    Lève RcloneError si la création échoue vraiment.
    """
    resultat = subprocess.run(["rclone", "mkdir", f"{remote}:{chemin}"], capture_output=True)
    if resultat.returncode != 0:
        raise RcloneError(f"rclone mkdir {remote}:{chemin} : {_stderr(resultat)}")


@lru_cache(maxsize=1)
def _flag_chunk_supporte() -> str | None:
    """Nom du flag d'upload chunké supporté par ce rclone, ou None si aucun.

    rclone >= 1.65 : --webdav-nextcloud-chunk-size ; plus ancien (ex. 1.60
    d'Ubuntu 24.04) : --webdav-chunk-size ; < 1.57 : rien. Détecté via
    « rclone help backend webdav » et « rclone config providers » (les deux
    formats d'aide, avec tirets ou underscores).
    """
    sorties = []
    for cmd in (["rclone", "help", "backend", "webdav"], ["rclone", "config", "providers"]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            sorties.append((r.stdout or "") + (r.stderr or ""))
        except Exception:
            continue
    sortie = "\n".join(sorties)
    for nom in ("webdav-nextcloud-chunk-size", "webdav-chunk-size"):
        if f"--{nom}" in sortie or nom in sortie or nom.replace("-", "_") in sortie:
            return f"--{nom}"
    if "nextcloud-chunk-size" in sortie or "nextcloud_chunk_size" in sortie:
        return "--webdav-nextcloud-chunk-size"  # « config providers » sans préfixe webdav_
    return None


def _est_flag_chunk(arg: str) -> bool:
    return arg.startswith("--webdav-nextcloud-chunk-size") or arg.startswith("--webdav-chunk-size")


def avertir_si_chunk_inactif() -> None:
    """Avertit une fois si ce rclone ne sait pas faire d'upload chunké Nextcloud.

    Sans chunking, les gros fichiers partent en un seul PUT et prennent un
    « 413 Payload Too Large » derrière un proxy comme Cloudflare (100 Mo max).
    """
    if os.environ.get("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE"):
        return
    if _flag_chunk_supporte() is None:
        print(
            "Attention : ce rclone ne supporte pas l'upload chunké Nextcloud — les fichiers "
            "volumineux seront envoyés en un seul PUT et risquent un « 413 Payload Too Large » "
            "derrière un proxy (Cloudflare : 100 Mo max). Envisage rclone >= 1.65 "
            "(curl https://rclone.org/install.sh | sudo bash) ou un sous-domaine DNS-only."
        )


def indice_413(message: str) -> str:
    """Ajoute un indice au message d'erreur s'il contient un 413 (proxy type Cloudflare)."""
    if "413" in message:
        return message + (
            "  [indice] 413 = corps de requête trop grand pour le proxy (Cloudflare : 100 Mo max) :"
            " l'upload chunké n'est pas actif — vérifie « rclone version » (chunking depuis v1.57,"
            " >= 1.65 recommandé) ou passe par un sous-domaine DNS-only hors proxy."
        )
    return message


def _flags_chunk() -> list[str]:
    """Flag d'upload chunké Nextcloud (évite les 413 Cloudflare sur les gros fichiers).

    Aucun flag si RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE est définie (rclone la lit
    nativement) ou si ce rclone ne connaît aucun flag de chunking.
    """
    if os.environ.get("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE"):
        return []
    nom = _flag_chunk_supporte()
    if nom is None:
        return []
    return [f"{nom}={TAILLE_CHUNK_NEXTCLOUD}"]


def _run_upload(cmd: list[str]) -> subprocess.CompletedProcess:
    """Exécute une commande d'upload (copyto), avec repli si le flag chunk est inconnu.

    Si rclone rejette le flag (très vieille version), on relance la commande
    sans le flag plutôt que d'échouer bêtement.
    """
    resultat = subprocess.run(cmd, capture_output=True)
    if resultat.returncode != 0 and b"unknown flag" in (resultat.stderr or b""):
        sans_flag = [c for c in cmd if not _est_flag_chunk(c)]
        resultat = subprocess.run(sans_flag, capture_output=True)
    return resultat


def copyto(local: Path, remote: str, chemin: str) -> None:
    """Copie un fichier local vers un chemin distant exact. Lève RcloneError si échec.

    L'upload est chunké (morceaux de 5 Mio par défaut) pour passer sous la
    limite de taille de requête des proxys (Cloudflare : 100 Mo → 413 sinon).
    """
    cmd = ["rclone", "copyto", str(local), f"{remote}:{chemin}", *_flags_chunk()]
    resultat = _run_upload(cmd)
    if resultat.returncode != 0:
        raise RcloneError(f"rclone copyto vers {remote}:{chemin} : {_stderr(resultat)}")


def deletefile(remote: str, chemin: str) -> None:
    """Supprime un fichier distant exact. Lève RcloneError si échec."""
    resultat = subprocess.run(
        ["rclone", "deletefile", f"{remote}:{chemin}"], capture_output=True
    )
    if resultat.returncode != 0:
        raise RcloneError(f"rclone deletefile {remote}:{chemin} : {_stderr(resultat)}")


def copy(src: str, dst: str, dry_run: bool = False) -> None:
    """Copie récursivement un dossier remote vers un autre (jamais de suppression).

    La sortie de rclone n'est pas capturée : la progression s'affiche en direct
    (utile dans tmux). Mode verbeux (-v : chaque fichier copié/ignoré est logué,
    stats sur une ligne toutes les 10 s). Idempotent : rclone ignore les fichiers
    déjà copiés (même taille + même modtime). Lève RcloneError si échec.
    Upload chunké comme copyto.
    """
    cmd = [
        "rclone", "copy", src, dst,
        "--create-empty-src-dirs",
        "-v", "--stats-one-line", "--stats", "10s",
        *_flags_chunk(),
    ]
    if dry_run:
        cmd.append("--dry-run")
    resultat = subprocess.run(cmd)
    if resultat.returncode != 0:
        raise RcloneError(f"rclone copy {src} -> {dst} a échoué (code {resultat.returncode})")
