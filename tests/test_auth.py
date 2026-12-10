"""Clé d'API (S8) : /v1/* exige X-API-Key, /health et /ready restent ouverts aux sondes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

V1_ROUTES = [
    ("get", "/v1/model", None),
    ("post", "/v1/predict", "single"),
    ("post", "/v1/predict/batch", "batch"),
]


def _body(kind, payload):
    return {"single": payload, "batch": {"items": [payload]}}.get(kind)


@pytest.fixture
def anonymous(model_dir, monkeypatch):
    """Client SANS clé, sur une API dont la clé est configurée (fixture autouse api_key)."""
    monkeypatch.setenv("MODEL_DIR", str(model_dir))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from velov.api.main import app

    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(("method", "path", "kind"), V1_ROUTES)
def test_v1_refuse_sans_cle(anonymous, valid_payload, method, path, kind):
    r = getattr(anonymous, method)(path, **({"json": _body(kind, valid_payload)} if kind else {}))
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "ApiKey"


@pytest.mark.parametrize(("method", "path", "kind"), V1_ROUTES)
def test_v1_refuse_mauvaise_cle(anonymous, valid_payload, api_key, method, path, kind):
    kwargs = {"headers": {"X-API-Key": api_key[:-1] + "X"}}
    if kind:
        kwargs["json"] = _body(kind, valid_payload)
    assert getattr(anonymous, method)(path, **kwargs).status_code == 401


@pytest.mark.parametrize(("method", "path", "kind"), V1_ROUTES)
def test_v1_accepte_la_bonne_cle(anonymous, valid_payload, auth_headers, method, path, kind):
    kwargs = {"headers": auth_headers}
    if kind:
        kwargs["json"] = _body(kind, valid_payload)
    assert getattr(anonymous, method)(path, **kwargs).status_code == 200


def test_cle_verifiee_avant_le_corps(anonymous):
    """Sans clé, un corps invalide donne 401, pas 422 : on ne renseigne pas un inconnu sur le contrat."""
    assert anonymous.post("/v1/predict", json={"foo": 1}).status_code == 401


def test_sondes_ouvertes_sans_cle(anonymous):
    assert anonymous.get("/health").status_code == 200
    assert anonymous.get("/ready").status_code == 200


def test_la_cle_napparait_pas_dans_les_journaux(anonymous, api_key, caplog):
    anonymous.get("/v1/model", headers={"X-API-Key": "mauvaise-cle-a-ne-pas-journaliser"})
    anonymous.get("/v1/model", headers={"X-API-Key": api_key})
    assert "Requête refusée : clé d'API invalide" in caplog.text
    assert "mauvaise-cle-a-ne-pas-journaliser" not in caplog.text
    assert api_key not in caplog.text


@pytest.mark.parametrize("configured", [None, "change-me"], ids=["absente", "trop-courte"])
def test_sans_cle_valide_cote_serveur_tout_v1_est_ferme(model_dir, monkeypatch, valid_payload, configured):
    """Fermé par défaut : une API mal configurée refuse tout, elle ne s'ouvre pas à tous."""
    monkeypatch.setenv("MODEL_DIR", str(model_dir))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    if configured is None:
        monkeypatch.delenv("API_KEY")
    else:
        monkeypatch.setenv("API_KEY", configured)
    from velov.api.main import app

    with TestClient(app) as c:
        assert c.get("/health").status_code == 200  # vivant...
        assert c.get("/ready").status_code == 503  # ...mais pas prêt : la sonde le voit
        r = c.post("/v1/predict", json=valid_payload, headers={"X-API-Key": configured or ""})
        assert r.status_code == 503
