"""Conversion de photos HEIC/HEIF en JPEG avec Pillow."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIC_OK = True
except ImportError:
    HEIC_OK = False


def convertir_heic(source: Path, destination: Path, qualite: int = 90) -> None:
    """Convertit une image en JPEG en conservant EXIF, ICC et orientation."""
    if not HEIC_OK:
        raise RuntimeError(
            "pillow-heif est requis : pipx inject photos-importer pillow-heif"
        )

    with Image.open(source) as originale:
        image = ImageOps.exif_transpose(originale)
        exif = image.getexif()
        exif.pop(274, None)
        options: dict[str, object] = {"quality": qualite, "optimize": True}
        if exif:
            options["exif"] = exif.tobytes()
        if image.info.get("icc_profile"):
            options["icc_profile"] = image.info["icc_profile"]
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        image.save(destination, format="JPEG", **options)
