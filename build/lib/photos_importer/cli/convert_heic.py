"""photos-convert-heic — convertit les HEIC Nextcloud en JPEG."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path, PurePosixPath

from .. import heic, logs_temps_reel, rclone

EXTENSIONS_HEIC = {".heic", ".heif"}
Couple = tuple[str, str]


def construire_parseur() -> argparse.ArgumentParser:
    """Construit le parseur d'arguments de la commande."""
    parseur = argparse.ArgumentParser(
        prog="photos-convert-heic",
        description="Convertit récursivement les HEIC/HEIF Nextcloud en JPEG. "
        "Sans option de suppression, les originaux sont conservés.",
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
        help="ne traiter que les N premiers fichiers sélectionnés (défaut : tous)",
    )
    parseur.add_argument(
        "--dry-run",
        action="store_true",
        help="affiche les actions sans téléchargement, écriture ni suppression",
    )
    suppression = parseur.add_mutually_exclusive_group()
    suppression.add_argument(
        "--delete-originals",
        action="store_true",
        help="supprime chaque HEIC après upload et vérification de son nouveau JPEG",
    )
    suppression.add_argument(
        "--delete-existing-originals",
        action="store_true",
        help="supprime les HEIC dont le JPEG existait déjà, sans les reconvertir",
    )
    return parseur


def _chemin_distant(racine: str, relatif: str) -> str:
    racine = racine.strip("/")
    return f"{racine}/{relatif}" if racine else relatif


def lister_conversions(
    remote: str, source: str
) -> tuple[list[Couple], list[Couple], list[Couple]]:
    """Retourne les JPEG manquants, existants et les cibles ambiguës."""
    entrees = rclone.lsjson(remote, source)
    fichiers = {
        entree["Path"]: entree
        for entree in entrees
        if not entree.get("IsDir") and entree.get("Path")
    }
    sources_par_cible: dict[str, list[str]] = {}
    for chemin in sorted(fichiers):
        if PurePosixPath(chemin).suffix.lower() not in EXTENSIONS_HEIC:
            continue
        cible = PurePosixPath(chemin).with_suffix(".jpg").as_posix()
        sources_par_cible.setdefault(cible, []).append(chemin)

    conversions: list[Couple] = []
    existants: list[Couple] = []
    conflits: list[Couple] = []
    for cible, sources in sorted(sources_par_cible.items()):
        if len(sources) > 1:
            conflits.extend((chemin, cible) for chemin in sources)
        elif cible in fichiers:
            existants.append((sources[0], cible))
        else:
            conversions.append((sources[0], cible))
    return conversions, existants, conflits


def _supprimer_original(remote: str, source: str, cible: str) -> None:
    if not rclone.fichier_existe(remote, cible):
        raise rclone.RcloneError(f"JPEG introuvable avant suppression : {cible}")
    rclone.deletefile(remote, source)


def _nettoyer_existants(remote: str, racine: str, couples: list[Couple]) -> tuple[int, int]:
    supprimes, erreurs = 0, 0
    total = len(couples)
    for i, (chemin, cible) in enumerate(couples, 1):
        source_distant = _chemin_distant(racine, chemin)
        cible_distante = _chemin_distant(racine, cible)
        try:
            _supprimer_original(remote, source_distant, cible_distante)
        except rclone.RcloneError as e:
            print(f"[{i}/{total}] [erreur] {chemin} : original conservé : {e}")
            erreurs += 1
        else:
            supprimes += 1
            print(f"[{i}/{total}] [supprimé] {chemin} — JPEG conservé : {cible}")
    return supprimes, erreurs


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée console. Code de sortie 1 si une opération échoue."""
    logs_temps_reel()
    parseur = construire_parseur()
    args = parseur.parse_args(argv)
    if args.limit < 0:
        parseur.error("--limit doit être positif ou nul")

    source = args.source.strip("/")
    print(f"Listing de {args.nc_remote}:{source or '/'} ...")
    try:
        conversions, existants, conflits = lister_conversions(args.nc_remote, source)
    except rclone.RcloneError as e:
        print(f"[erreur] listing Nextcloud impossible : {e}")
        return 1

    for chemin, cible in conflits:
        print(f"[attention] {chemin} : cible ambiguë {cible}, original conservé")

    if args.delete_existing_originals:
        selection = existants
        total_en_attente = len(existants)
        print(
            f"{len(existants)} ancien(s) couple(s) HEIC/JPEG ; "
            f"{len(conversions)} conversion(s) en attente."
        )
        print(
            "Mode nettoyage : les JPEG seront conservés, "
            "seuls les HEIC sélectionnés seront supprimés."
        )
    else:
        selection = conversions
        total_en_attente = len(conversions)
        print(
            f"{len(conversions)} conversion(s) en attente ; "
            f"{len(existants)} JPEG déjà présent(s)."
        )
        if args.delete_originals:
            print("Mode conversion + suppression après upload et vérification du JPEG.")
        else:
            print("Les fichiers HEIC/HEIF originaux seront conservés.")

    if args.limit:
        selection = selection[: args.limit]
    total = len(selection)
    print(f"{total} fichier(s) sélectionné(s) sur {total_en_attente}.")

    if args.dry_run:
        for i, (chemin, cible) in enumerate(selection, 1):
            if args.delete_existing_originals:
                print(f"[{i}/{total}] [plan] supprimer {chemin} — JPEG conservé : {cible}")
            elif args.delete_originals:
                print(f"[{i}/{total}] [plan] {chemin} -> {cible} puis supprimer {chemin}")
            else:
                print(f"[{i}/{total}] [plan] {chemin} -> {cible}")
        print(f"Simulation : {total} action(s), aucun fichier modifié ou supprimé.")
        return 1 if conflits else 0

    if args.delete_existing_originals:
        supprimes, erreurs = _nettoyer_existants(args.nc_remote, source, selection)
        print(
            f"\nTerminé : {supprimes} original(aux) supprimé(s), {erreurs} erreur(s), "
            f"{len(conflits)} conflit(s). JPEG conservés."
        )
        return 1 if erreurs or conflits else 0

    if selection and not heic.HEIC_OK:
        print("[erreur] pillow-heif est requis : pipx inject photos-importer pillow-heif")
        return 1

    rclone.avertir_si_chunk_inactif()
    convertis, supprimes, erreurs = 0, 0, 0
    with tempfile.TemporaryDirectory(prefix="heic-") as tmpdir:
        for i, (chemin, cible) in enumerate(selection, 1):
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
                if args.delete_originals:
                    try:
                        _supprimer_original(args.nc_remote, source_distant, cible_distante)
                    except rclone.RcloneError as e:
                        print(f"[{i}/{total}] [erreur] {chemin} : original conservé : {e}")
                        erreurs += 1
                    else:
                        supprimes += 1
                        print(f"[{i}/{total}] [supprimé] {chemin}")
            finally:
                tmp_source.unlink(missing_ok=True)
                tmp_cible.unlink(missing_ok=True)

    if args.delete_originals:
        print(
            f"\nTerminé : {convertis} converti(s), {supprimes} original(aux) supprimé(s), "
            f"{len(existants)} déjà présent(s), {erreurs} erreur(s), "
            f"{len(conflits)} conflit(s)."
        )
    else:
        print(
            f"\nTerminé : {convertis} converti(s), {len(existants)} déjà présent(s), "
            f"{erreurs} erreur(s), {len(conflits)} conflit(s). "
            "Originals HEIC/HEIF conservés."
        )
    return 1 if erreurs or conflits else 0


if __name__ == "__main__":
    sys.exit(main())
