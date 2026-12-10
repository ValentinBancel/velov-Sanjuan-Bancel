"""Fixtures partagées : un petit modèle entraîné une seule fois par session de tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from velov.data import simulate
from velov.train import train

# Clé de test (S8) : 43 caractères, comme secrets.token_urlsafe(32). N'existe que dans les tests.
TEST_API_KEY = "test-velov-0123456789abcdefghijklmnopqrstuv"


@pytest.fixture(autouse=True)
def api_key(monkeypatch) -> str:
    """Chaque test démarre l'API avec une clé configurée ; un test peut la retirer ou la changer."""
    monkeypatch.setenv("API_KEY", TEST_API_KEY)
    return TEST_API_KEY


@pytest.fixture
def auth_headers(api_key) -> dict:
    return {"X-API-Key": api_key}


@pytest.fixture(scope="session")
def model_dir(tmp_path_factory) -> Path:
    workdir = tmp_path_factory.mktemp("model")
    data_path = workdir / "history.csv"
    simulate(days=20, n_stations=3, seed=0).to_csv(data_path, index=False)
    out = workdir / "models"
    train(data_path, out, version="0.0.0-test", test_days=3)
    return out


@pytest.fixture
def client(model_dir, monkeypatch, auth_headers):
    """Client authentifié : il envoie la bonne clé d'API à chaque requête."""
    monkeypatch.setenv("MODEL_DIR", str(model_dir))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from velov.api.main import app

    with TestClient(app, headers=auth_headers) as c:  # le "with" déclenche le lifespan (chargement du modèle)
        yield c


@pytest.fixture
def valid_payload() -> dict:
    return {
        "station_id": 2,
        "timestamp": "2026-10-06T08:00:00+02:00",  # 8 h à Lyon, soit 6 h UTC
        "capacity": 20,
        "bikes_available": 12,
        "temperature": 14.5,
        "is_raining": False,
    }
