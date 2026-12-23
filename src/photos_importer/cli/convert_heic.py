"""photos-convert-heic — convertit les HEIC Nextcloud en JPEG sans suppression."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path, PurePosixPath

from .. import heic, logs_temps_reel, rclone

EXTENSIONS_HEIC = {".heic", ".heif"}


def construire_parseur() -> argparse.ArgumentParser:
    """Construit le parseur d'arguments de la commande."""
    parseur = argparse.ArgumentParser(
        prog="photos-convert-heic",
        description="Convertit récursivement les HEIC/HEIF Nextcloud en JPEG, "
        "à côté des originaux, sans jamais les supprimer.",
    )
    parseur.add_argument(
        "--nc-remote",
        default="nc",
        help="nom du remote rclone Nextcloud WebDAV (défaut : nc)",
    )
    parseur.add_argument(
        "--source",
        default="Photos",
        help="dossier Nextcloud à parcourir (défaut : Photos, / pour la racine)",
    )
    parseur.add_argument(
        "--limit",
        type=int,
        default=0,
        help="ne convertir que les N premiers JPEG manquants (défaut : tous)",
    )
    parseur.add_argument(
        "--dry-run",
        action="store_true",
        help="affiche les conversions sans téléchargement ni écriture",
    )
    return parseur


def _chemin_distant(racine: str, relatif: str) -> str:
    racine = racine.strip("/")
    return f"{racine}/{relatif}" if racine else relatif


def lister_conversions(remote: str, source: str) -> tuple[list[tuple[str, str]], int]:
    """Retourne les couples HEIC/JPEG manquants et le nombre de JPEG déjà présents."""
    entrees = rclone.lsjson(remote, source)
    fichiers = {
        entree["Path"]: entree
        for entree in entrees
        if not entree.get("IsDir") and entree.get("Path")
    }
    conversions: list[tuple[str, str]] = []
    cibles_vues: set[str] = set()
    deja_presents = 0

    for chemin in sorted(fichiers):
        if PurePosixPath(chemin).suffix.lower() not in EXTENSIONS_HEIC:
            continue
        cible = PurePosixPath(chemin).with_suffix(".jpg").as_posix()
        if cible in fichiers or cible in cibles_vues:
            deja_presents += 1
            continue
        conversions.append((chemin, cible))
        cibles_vues.add(cible)

    return conversions, deja_presents


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée console. Code de sortie 1 si une conversion échoue."""
    logs_temps_reel()
    parseur = construire_parseur()
    args = parseur.parse_args(argv)
    if args.limit < 0:
        parseur.error("--limit doit être positif ou nul")

    source = args.source.strip("/")
    print(f"Listing de {args.nc_remote}:{source or '/'} ...")
    try:
        conversions, deja_presents = lister_conversions(args.nc_remote, source)
    except rclone.RcloneError as e:
        print(f"[erreur] listing Nextcloud impossible : {e}")
        return 1

    total_en_attente = len(conversions)
    if args.limit:
        conversions = conversions[: args.limit]
    total = len(conversions)
    print(
        f"{total} conversion(s) sélectionnée(s) sur {total_en_attente} en attente ; "
        f"{deja_presents} JPEG déjà présent(s)."
    )
    print("Les fichiers HEIC/HEIF originaux seront conservés.")

    if args.dry_run:
        for i, (chemin, cible) in enumerate(conversions, 1):
            print(f"[{i}/{total}] [plan] {chemin} -> {cible}")
        print(f"Simulation : {total} conversion(s), aucun fichier modifié.")
        return 0

    if conversions and not heic.HEIC_OK:
        print("[erreur] pillow-heif est requis : pipx inject photos-importer pillow-heif")
        return 1

    rclone.avertir_si_chunk_inactif()
    convertis, erreurs = 0, 0
    with tempfile.TemporaryDirectory(prefix="heic-") as tmpdir:
        for i, (chemin, cible) in enumerate(conversions, 1):
            source_distant = _chemin_distant(source, chemin)
            cible_distante = _chemin_distant(source, cible)
            tmp_source = Path(tmpdir) / f"source{PurePosixPath(chemin).suffix.lower()}"
            tmp_cible = Path(tmpdir) / "cible.jpg"
            try:
                try:
                    with open(tmp_source, "wb") as sortant:
                        rclone.cat(args.nc_remote, source_distant, sortant)
                except rclone.RcloneError as e:
                    print(f"[{i}/{total}] [erreur] {chemin} : téléchargement : {e}")
                    erreurs += 1
                    continue

                try:
                    heic.convertir_heic(tmp_source, tmp_cible)
                except Exception as e:
                    print(f"[{i}/{total}] [erreur] {chemin} : conversion : {e}")
                    erreurs += 1
                    continue

                try:
                    rclone.copyto(tmp_cible, args.nc_remote, cible_distante)
                except rclone.RcloneError as e:
                    message = rclone.indice_413(str(e))
                    print(f"[{i}/{total}] [erreur] {chemin} : upload : {message}")
                    erreurs += 1
                    continue

                convertis += 1
                print(f"[{i}/{total}] [ok] {chemin} -> {cible}")
            finally:
                tmp_source.unlink(missing_ok=True)
                tmp_cible.unlink(missing_ok=True)

    print(
        f"\nTerminé : {convertis} converti(s), {deja_presents} déjà présent(s), "
        f"{erreurs} erreur(s). Originals HEIC/HEIF conservés."
    )
    return 1 if erreurs else 0


if __name__ == "__main__":
    sys.exit(main())
