"""Tests de la conversion Nextcloud HEIC vers JPEG, sans vrai serveur."""

import pytest
from PIL import Image

from photos_importer import heic, rclone
from photos_importer.cli import convert_heic


def _entree(chemin):
    return {"Path": chemin, "Size": 100, "IsDir": False}


def _desactiver_avertissement(monkeypatch):
    monkeypatch.setattr(rclone, "avertir_si_chunk_inactif", lambda: None)


def test_dry_run_liste_sans_telecharger_ni_ecrire(monkeypatch, capsys):
    monkeypatch.setattr(
        rclone,
        "lsjson",
        lambda remote, source: [
            _entree("2024/07/IMG_0002.HEIC"),
            _entree("2024/07/IMG_0001.heif"),
            _entree("2024/07/ignore.txt"),
            {"Path": "2024/07/dossier", "IsDir": True},
        ],
    )
    monkeypatch.setattr(
        rclone,
        "cat",
        lambda *args: pytest.fail("un dry-run ne doit pas télécharger"),
    )

    code = convert_heic.main(["--source", "Photos", "--limit", "1", "--dry-run"])

    assert code == 0
    out = capsys.readouterr().out
    assert "[plan] 2024/07/IMG_0001.heif -> 2024/07/IMG_0001.jpg" in out
    assert "IMG_0002" not in out
    assert "1 fichier(s) sélectionné(s) sur 2" in out
    assert "aucun fichier modifié" in out


def test_conversion_reelle_upload_jpg_et_conserve_source(monkeypatch, capsys):
    entrees = [_entree("2024/07/IMG_0001.HEIC"), _entree("2024/08/IMG_0002.heif")]
    monkeypatch.setattr(rclone, "lsjson", lambda remote, source: entrees)
    _desactiver_avertissement(monkeypatch)
    monkeypatch.setattr(heic, "HEIC_OK", True)
    telechargements = []
    uploads = []

    def faux_cat(remote, chemin, destination):
        telechargements.append((remote, chemin))
        destination.write(b"heic")

    def fausse_conversion(source, destination):
        assert source.read_bytes() == b"heic"
        destination.write_bytes(b"jpeg")

    def faux_copyto(local, remote, chemin):
        assert local.read_bytes() == b"jpeg"
        uploads.append((remote, chemin))

    monkeypatch.setattr(rclone, "cat", faux_cat)
    monkeypatch.setattr(heic, "convertir_heic", fausse_conversion)
    monkeypatch.setattr(rclone, "copyto", faux_copyto)
    monkeypatch.setattr(
        rclone,
        "deletefile",
        lambda *args: pytest.fail("la conversion par défaut ne supprime pas"),
    )

    code = convert_heic.main(["--nc-remote", "nextcloud", "--source", "Photos"])

    assert code == 0
    assert telechargements == [
        ("nextcloud", "Photos/2024/07/IMG_0001.HEIC"),
        ("nextcloud", "Photos/2024/08/IMG_0002.heif"),
    ]
    assert uploads == [
        ("nextcloud", "Photos/2024/07/IMG_0001.jpg"),
        ("nextcloud", "Photos/2024/08/IMG_0002.jpg"),
    ]
    assert entrees[0]["Path"].endswith(".HEIC")
    out = capsys.readouterr().out
    assert "2 converti(s)" in out
    assert "Originals HEIC/HEIF conservés" in out


def test_jpeg_existant_est_ignore(monkeypatch, capsys):
    monkeypatch.setattr(
        rclone,
        "lsjson",
        lambda remote, source: [_entree("IMG_0001.HEIC"), _entree("IMG_0001.jpg")],
    )

    assert convert_heic.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "0 fichier(s) sélectionné(s) sur 0" in out
    assert "1 JPEG déjà présent(s)" in out
    assert "[plan]" not in out


def test_erreur_conversion_ne_upload_pas_et_retourne_1(monkeypatch, capsys):
    monkeypatch.setattr(rclone, "lsjson", lambda remote, source: [_entree("a.heic")])
    _desactiver_avertissement(monkeypatch)
    monkeypatch.setattr(heic, "HEIC_OK", True)
    monkeypatch.setattr(rclone, "cat", lambda remote, chemin, dest: dest.write(b"heic"))
    monkeypatch.setattr(
        heic,
        "convertir_heic",
        lambda source, destination: (_ for _ in ()).throw(RuntimeError("HEIC corrompu")),
    )
    monkeypatch.setattr(
        rclone,
        "copyto",
        lambda *args: pytest.fail("un JPEG invalide ne doit pas être uploadé"),
    )

    assert convert_heic.main([]) == 1
    out = capsys.readouterr().out
    assert "conversion : HEIC corrompu" in out
    assert "1 erreur(s)" in out


def test_dependance_heic_manquante_ne_telecharge_pas(monkeypatch, capsys):
    monkeypatch.setattr(rclone, "lsjson", lambda remote, source: [_entree("a.heic")])
    monkeypatch.setattr(heic, "HEIC_OK", False)
    monkeypatch.setattr(
        rclone,
        "cat",
        lambda *args: pytest.fail("le téléchargement ne doit pas commencer"),
    )

    assert convert_heic.main([]) == 1
    assert "pipx inject photos-importer pillow-heif" in capsys.readouterr().out


def test_limit_negatif_est_refuse():
    with pytest.raises(SystemExit):
        convert_heic.main(["--limit", "-1"])


def test_conversion_heic_reelle_en_jpeg(tmp_path):
    pillow_heif = pytest.importorskip("pillow_heif")
    source = tmp_path / "photo.heic"
    destination = tmp_path / "photo.jpg"
    fichier = pillow_heif.HeifFile()
    fichier.add_from_pillow(Image.new("RGB", (12, 8), (20, 40, 60)))
    exif = Image.Exif()
    exif[36867] = "2024:07:15 10:30:00"
    fichier.save(source, exif=exif)

    heic.convertir_heic(source, destination)

    with Image.open(destination) as image:
        assert image.format == "JPEG"
        assert image.mode == "RGB"
        assert image.size == (12, 8)
        assert image.getexif().get(36867) == "2024:07:15 10:30:00"


def _configurer_conversion_simple(monkeypatch, appels):
    monkeypatch.setattr(rclone, "lsjson", lambda remote, source: [_entree("a.heic")])
    _desactiver_avertissement(monkeypatch)
    monkeypatch.setattr(heic, "HEIC_OK", True)

    def faux_cat(remote, chemin, destination):
        appels.append("download")
        destination.write(b"heic")

    def fausse_conversion(source, destination):
        appels.append("convert")
        destination.write_bytes(b"jpeg")

    def faux_copyto(local, remote, chemin):
        appels.append("upload")

    monkeypatch.setattr(rclone, "cat", faux_cat)
    monkeypatch.setattr(heic, "convertir_heic", fausse_conversion)
    monkeypatch.setattr(rclone, "copyto", faux_copyto)


def test_delete_originals_supprime_apres_upload_et_verification(monkeypatch):
    appels = []
    _configurer_conversion_simple(monkeypatch, appels)

    def fichier_existe(remote, chemin):
        appels.append(("verify", remote, chemin))
        return True

    def deletefile(remote, chemin):
        appels.append(("delete", remote, chemin))

    monkeypatch.setattr(rclone, "fichier_existe", fichier_existe)
    monkeypatch.setattr(rclone, "deletefile", deletefile)

    code = convert_heic.main(["--nc-remote", "nextcloud", "--delete-originals"])

    assert code == 0
    assert appels == [
        "download",
        "convert",
        "upload",
        ("verify", "nextcloud", "Photos/a.jpg"),
        ("delete", "nextcloud", "Photos/a.heic"),
    ]


def test_delete_originals_ne_supprime_pas_si_upload_echoue(monkeypatch):
    appels = []
    _configurer_conversion_simple(monkeypatch, appels)

    def upload_echoue(local, remote, chemin):
        raise rclone.RcloneError("upload refusé")

    monkeypatch.setattr(rclone, "copyto", upload_echoue)
    monkeypatch.setattr(
        rclone,
        "fichier_existe",
        lambda *args: pytest.fail("aucune vérification après un upload échoué"),
    )
    monkeypatch.setattr(
        rclone,
        "deletefile",
        lambda *args: pytest.fail("aucune suppression après un upload échoué"),
    )

    assert convert_heic.main(["--delete-originals"]) == 1


def test_delete_originals_conserve_source_si_jpeg_introuvable(monkeypatch, capsys):
    appels = []
    _configurer_conversion_simple(monkeypatch, appels)
    monkeypatch.setattr(rclone, "fichier_existe", lambda remote, chemin: False)
    monkeypatch.setattr(
        rclone,
        "deletefile",
        lambda *args: pytest.fail("le HEIC doit être conservé si le JPEG est introuvable"),
    )

    assert convert_heic.main(["--delete-originals"]) == 1
    assert "original conservé" in capsys.readouterr().out


def test_delete_originals_signale_echec_suppression(monkeypatch, capsys):
    appels = []
    _configurer_conversion_simple(monkeypatch, appels)
    monkeypatch.setattr(rclone, "fichier_existe", lambda remote, chemin: True)

    def suppression_echoue(remote, chemin):
        raise rclone.RcloneError("DELETE refusé")

    monkeypatch.setattr(rclone, "deletefile", suppression_echoue)

    assert convert_heic.main(["--delete-originals"]) == 1
    out = capsys.readouterr().out
    assert "1 converti(s)" in out
    assert "0 original(aux) supprimé(s)" in out
    assert "DELETE refusé" in out


def test_delete_originals_dry_run_ne_supprime_pas(monkeypatch, capsys):
    monkeypatch.setattr(rclone, "lsjson", lambda remote, source: [_entree("a.heic")])
    monkeypatch.setattr(
        rclone,
        "cat",
        lambda *args: pytest.fail("un dry-run ne télécharge pas"),
    )
    monkeypatch.setattr(
        rclone,
        "deletefile",
        lambda *args: pytest.fail("un dry-run ne supprime pas"),
    )

    assert convert_heic.main(["--delete-originals", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "a.heic -> a.jpg puis supprimer a.heic" in out
    assert "aucun fichier modifié ou supprimé" in out


def test_delete_existing_dry_run_limit_ne_supprime_pas(monkeypatch, capsys):
    monkeypatch.setattr(
        rclone,
        "lsjson",
        lambda remote, source: [
            _entree("a.heic"),
            _entree("a.jpg"),
            _entree("b.heic"),
            _entree("b.jpg"),
            _entree("c.heic"),
        ],
    )
    monkeypatch.setattr(
        rclone,
        "deletefile",
        lambda *args: pytest.fail("un dry-run ne supprime pas"),
    )

    code = convert_heic.main(["--delete-existing-originals", "--limit", "1", "--dry-run"])

    assert code == 0
    out = capsys.readouterr().out
    assert "supprimer a.heic" in out
    assert "supprimer b.heic" not in out
    assert "c.heic ->" not in out
    assert "1 fichier(s) sélectionné(s) sur 2" in out


def test_delete_existing_verifie_jpeg_puis_supprime_sans_conversion(monkeypatch):
    appels = []
    monkeypatch.setattr(
        rclone,
        "lsjson",
        lambda remote, source: [_entree("a.heic"), _entree("a.jpg")],
    )
    monkeypatch.setattr(heic, "HEIC_OK", False)

    def fichier_existe(remote, chemin):
        appels.append(("verify", chemin))
        return True

    def deletefile(remote, chemin):
        appels.append(("delete", chemin))

    monkeypatch.setattr(rclone, "fichier_existe", fichier_existe)
    monkeypatch.setattr(rclone, "deletefile", deletefile)
    monkeypatch.setattr(
        rclone,
        "cat",
        lambda *args: pytest.fail("le nettoyage ne reconvertit pas"),
    )

    assert convert_heic.main(["--delete-existing-originals"]) == 0
    assert appels == [("verify", "Photos/a.jpg"), ("delete", "Photos/a.heic")]


def test_delete_existing_conserve_source_si_jpeg_a_disparu(monkeypatch):
    monkeypatch.setattr(
        rclone,
        "lsjson",
        lambda remote, source: [_entree("a.heic"), _entree("a.jpg")],
    )
    monkeypatch.setattr(rclone, "fichier_existe", lambda remote, chemin: False)
    monkeypatch.setattr(
        rclone,
        "deletefile",
        lambda *args: pytest.fail("ne pas supprimer si le JPEG a disparu"),
    )

    assert convert_heic.main(["--delete-existing-originals"]) == 1


def test_options_suppression_sont_mutuellement_exclusives():
    with pytest.raises(SystemExit):
        convert_heic.main(["--delete-originals", "--delete-existing-originals"])


def test_cibles_ambigues_sont_conservees(monkeypatch):
    monkeypatch.setattr(
        rclone,
        "lsjson",
        lambda remote, source: [_entree("a.heic"), _entree("a.heif")],
    )

    conversions, existants, conflits = convert_heic.lister_conversions("nc", "Photos")

    assert conversions == []
    assert existants == []
    assert conflits == [("a.heic", "a.jpg"), ("a.heif", "a.jpg")]
