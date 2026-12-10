"""MODEL_URI (S7) : téléchargement d'un dossier modèle depuis S3, sans réseau (client factice)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from velov.api.model_source import download_prefix, parse_s3_uri


class FakeS3:
    """Imite list_objects_v2 (paginé) et download_file à partir d'un dossier local."""

    def __init__(self, root: Path, extra_keys: list[str] | None = None):
        self.root = root
        self.extra_keys = extra_keys or []

    def get_paginator(self, name: str):
        assert name == "list_objects_v2"
        return self

    def paginate(self, Bucket: str, Prefix: str):  # noqa: N803 (signature boto3)
        keys = [p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()]
        keys += self.extra_keys
        yield {"Contents": [{"Key": k} for k in keys if k.startswith(Prefix)]}

    def download_file(self, bucket: str, key: str, filename: str) -> None:
        shutil.copy(self.root / key, filename)


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("s3://velov-models-b07/models/v3", ("velov-models-b07", "models/v3/")),
        ("s3://velov-models-b07/models/v3/", ("velov-models-b07", "models/v3/")),
        ("s3://velov-models-b07", ("velov-models-b07", "")),
    ],
)
def test_parse_s3_uri(uri, expected):
    assert parse_s3_uri(uri) == expected


@pytest.mark.parametrize("uri", ["models/v3", "https://bucket/models", "s3:///models/v3"])
def test_parse_s3_uri_refuse(uri):
    with pytest.raises(ValueError):
        parse_s3_uri(uri)


def test_download_prefix_vide(tmp_path):
    (tmp_path / "bucket").mkdir()
    with pytest.raises(FileNotFoundError):
        download_prefix("s3://b/models/v9", tmp_path / "out", client=FakeS3(tmp_path / "bucket"))


def test_download_prefix_ignore_le_dossier_console(model_dir, tmp_path):
    bucket = tmp_path / "bucket"
    shutil.copytree(model_dir, bucket / "models" / "v1")
    fake = FakeS3(bucket, extra_keys=["models/v1/"])
    out = download_prefix("s3://b/models/v1", tmp_path / "out", client=fake)
    assert sorted(p.name for p in out.iterdir()) == sorted(p.name for p in model_dir.iterdir())


def test_api_charge_depuis_model_uri(model_dir, tmp_path, monkeypatch, auth_headers):
    """Même contrôle d'empreinte qu'en local : /ready passe, /v1/model donne la version."""
    bucket = tmp_path / "bucket"
    shutil.copytree(model_dir, bucket / "models" / "v1")
    fake = FakeS3(bucket)

    import velov.api.model_source as ms

    real = ms.download_prefix
    monkeypatch.setattr(ms, "download_prefix", lambda uri, dest: real(uri, dest, client=fake))
    monkeypatch.setenv("MODEL_URI", "s3://b/models/v1")
    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "absent"))  # MODEL_URI doit l'emporter
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from velov.api.main import app

    with TestClient(app, headers=auth_headers) as c:
        assert c.get("/ready").status_code == 200
        assert c.get("/v1/model").json()["model_version"] == "0.0.0-test"
