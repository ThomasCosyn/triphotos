"""Tests des wrappers rclone (subprocess mocké, pas de binaire rclone requis)."""

import json
import subprocess
from pathlib import Path

import pytest

from photos_importer import rclone


def test_lsjson_ok(monkeypatch):
    def faux_run(cmd, **kwargs):
        assert cmd[:3] == ["rclone", "lsjson", "drive:Photos"]
        assert "--recursive" in cmd
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps([{"Path": "a.jpg", "Size": 10, "ModTime": "2024-07-15T10:30:00Z"}]),
            stderr="",
        )

    monkeypatch.setattr(rclone.subprocess, "run", faux_run)
    entrees = rclone.lsjson("drive", "Photos")
    assert entrees[0]["Path"] == "a.jpg"


def test_lsjson_echec_leve_rcloneerror_avec_stderr(monkeypatch):
    monkeypatch.setattr(
        rclone.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom 401"),
    )
    with pytest.raises(rclone.RcloneError, match="boom 401"):
        rclone.lsjson("drive", "Photos")


def test_lsjson_sortie_vide(monkeypatch):
    monkeypatch.setattr(
        rclone.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout="", stderr=""),
    )
    assert rclone.lsjson("nc", "Photos") == []


def test_fichier_existe_sans_recursivite(monkeypatch):
    def faux_run(cmd, **kwargs):
        assert cmd == ["rclone", "lsjson", "nc:Photos/a.jpg"]
        return subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps([{"Path": "a.jpg", "Size": 10}]), stderr=""
        )

    monkeypatch.setattr(rclone.subprocess, "run", faux_run)
    assert rclone.fichier_existe("nc", "Photos/a.jpg") is True


def test_fichier_existe_false_si_absent_ou_dossier(monkeypatch):
    monkeypatch.setattr(
        rclone.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps([{"Path": "Photos", "IsDir": True}]), stderr=""
        ),
    )
    assert rclone.fichier_existe("nc", "Photos") is False


def test_fichier_existe_leve_une_erreur_reseau(monkeypatch):
    monkeypatch.setattr(
        rclone.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 1, stderr="boom 401"),
    )
    with pytest.raises(rclone.RcloneError, match="401"):
        rclone.fichier_existe("nc", "Photos/a.jpg")


def test_cat_ecrit_dans_le_flux(tmp_path, monkeypatch):
    def faux_run(cmd, stdout=None, stderr=None, **kwargs):
        assert cmd == ["rclone", "cat", "drive:Photos/a.jpg"]
        stdout.write("contenu streamé".encode())
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(rclone.subprocess, "run", faux_run)
    dest = tmp_path / "out.bin"
    with open(dest, "wb") as f:
        rclone.cat("drive", "Photos/a.jpg", f)  # succès : ne lève rien, retourne None
    assert dest.read_bytes() == "contenu streamé".encode()


def test_cat_echec_leve_avec_stderr(tmp_path, monkeypatch):
    monkeypatch.setattr(
        rclone.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 1, stderr=b"not found"),
    )
    with open(tmp_path / "out.bin", "wb") as f:
        with pytest.raises(rclone.RcloneError, match="not found"):
            rclone.cat("drive", "Photos/a.jpg", f)


def test_mkdir_et_copyto_levent_avec_stderr(monkeypatch):
    def faux_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stderr=b"HTTP 403 Forbidden")

    monkeypatch.setattr(rclone.subprocess, "run", faux_run)
    with pytest.raises(rclone.RcloneError, match="403"):
        rclone.mkdir("nc", "Photos/2024/07")
    with pytest.raises(rclone.RcloneError, match="403"):
        rclone.copyto(Path("/tmp/x.jpg"), "nc", "Photos/2024/07/x.jpg")


def test_mkdir_et_copyto_ok(monkeypatch):
    monkeypatch.setattr(
        rclone.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stderr=b""),
    )
    assert rclone.mkdir("nc", "Photos/2024/07") is None
    assert rclone.copyto(Path("/tmp/x.jpg"), "nc", "Photos/2024/07/x.jpg") is None


def test_deletefile_utilise_le_chemin_exact(monkeypatch):
    captured = {}

    def faux_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stderr=b"")

    monkeypatch.setattr(rclone.subprocess, "run", faux_run)
    rclone.deletefile("nc", "Photos/a.heic")
    assert captured["cmd"] == ["rclone", "deletefile", "nc:Photos/a.heic"]


def test_deletefile_leve_une_erreur_avec_stderr(monkeypatch):
    monkeypatch.setattr(
        rclone.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 1, stderr="DELETE refusé"),
    )
    with pytest.raises(rclone.RcloneError, match="DELETE refusé"):
        rclone.deletefile("nc", "Photos/a.heic")


def test_copyto_passe_le_flag_chunk(monkeypatch):
    captured = {}

    def faux_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stderr=b"")

    monkeypatch.setattr(rclone.subprocess, "run", faux_run)
    monkeypatch.setattr(rclone, "_flag_chunk_supporte", lambda: "--webdav-nextcloud-chunk-size")
    monkeypatch.delenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE", raising=False)
    rclone.copyto(Path("/tmp/x.jpg"), "nc", "Photos/x.jpg")
    assert "--webdav-nextcloud-chunk-size=5M" in captured["cmd"]


def test_flag_chunk_ancien_rclone(monkeypatch):
    """rclone < 1.65 (ex. 1.60 d'Ubuntu 24.04) : l'ancien nom de flag est utilisé."""
    monkeypatch.setattr(rclone, "_flag_chunk_supporte", lambda: "--webdav-chunk-size")
    monkeypatch.delenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE", raising=False)
    assert rclone._flags_chunk() == ["--webdav-chunk-size=5M"]


def test_flag_chunk_absent_si_non_supporte(monkeypatch):
    monkeypatch.setattr(rclone, "_flag_chunk_supporte", lambda: None)
    monkeypatch.delenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE", raising=False)
    assert rclone._flags_chunk() == []


def test_flag_chunk_desactive_si_env_definie(monkeypatch):
    monkeypatch.setattr(rclone, "_flag_chunk_supporte", lambda: "--webdav-nextcloud-chunk-size")
    monkeypatch.setenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE", "50M")
    assert rclone._flags_chunk() == []
    monkeypatch.delenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE")
    assert rclone._flags_chunk() == ["--webdav-nextcloud-chunk-size=5M"]


def test_run_upload_repli_si_flag_inconnu(monkeypatch):
    """rclone ne connaît pas le flag chunk : on relance sans, sans échouer."""
    appels = []

    def faux_run(cmd, **kwargs):
        appels.append(list(cmd))
        if any(rclone._est_flag_chunk(c) for c in cmd):
            return subprocess.CompletedProcess(cmd, 1, stderr=b"unknown flag: --webdav-...")
        return subprocess.CompletedProcess(cmd, 0, stderr=b"")

    monkeypatch.setattr(rclone.subprocess, "run", faux_run)
    monkeypatch.delenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE", raising=False)
    cmd = ["rclone", "copyto", "a", "nc:b", "--webdav-nextcloud-chunk-size=5M"]
    resultat = rclone._run_upload(cmd)
    assert resultat.returncode == 0
    assert len(appels) == 2
    assert not any(rclone._est_flag_chunk(c) for c in appels[1])


def test_avertir_si_chunk_inactif(monkeypatch, capsys):
    monkeypatch.delenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE", raising=False)
    monkeypatch.setattr(rclone, "_flag_chunk_supporte", lambda: None)
    rclone.avertir_si_chunk_inactif()
    assert "413" in capsys.readouterr().out
    monkeypatch.setattr(rclone, "_flag_chunk_supporte", lambda: "--webdav-chunk-size")
    rclone.avertir_si_chunk_inactif()
    assert capsys.readouterr().out == ""
    monkeypatch.setattr(rclone, "_flag_chunk_supporte", lambda: None)
    monkeypatch.setenv("RCLONE_WEBDAV_NEXTCLOUD_CHUNK_SIZE", "50M")
    rclone.avertir_si_chunk_inactif()
    assert capsys.readouterr().out == ""


def test_detection_flag_chunk_selon_aide_rclone(monkeypatch):
    """La détection lit « rclone help backend webdav » (résultat mis en cache)."""
    rclone._flag_chunk_supporte.cache_clear()

    def faux_help(cmd, **kwargs):
        if cmd[:3] == ["rclone", "help", "backend"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="--webdav-nextcloud-chunk-size")
        return subprocess.CompletedProcess(cmd, 0, stdout="{}")  # config providers

    monkeypatch.setattr(rclone.subprocess, "run", faux_help)
    assert rclone._flag_chunk_supporte() == "--webdav-nextcloud-chunk-size"
    rclone._flag_chunk_supporte.cache_clear()

    def faux_help_ancien(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="--webdav-chunk-size")

    monkeypatch.setattr(rclone.subprocess, "run", faux_help_ancien)
    assert rclone._flag_chunk_supporte() == "--webdav-chunk-size"
    rclone._flag_chunk_supporte.cache_clear()

    def faux_providers_json(cmd, **kwargs):
        # « rclone config providers » : nom avec underscores dans le JSON
        if cmd[:2] == ["rclone", "config"]:
            return subprocess.CompletedProcess(cmd, 0, stdout='"nextcloud_chunk_size"')
        return subprocess.CompletedProcess(cmd, 0, stdout="rien")

    monkeypatch.setattr(rclone.subprocess, "run", faux_providers_json)
    assert rclone._flag_chunk_supporte() == "--webdav-nextcloud-chunk-size"
    rclone._flag_chunk_supporte.cache_clear()

    def faux_help_rien(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="pas de chunk ici")

    monkeypatch.setattr(rclone.subprocess, "run", faux_help_rien)
    assert rclone._flag_chunk_supporte() is None
    rclone._flag_chunk_supporte.cache_clear()
