"""Fotos de imóveis (upload, capa, remoção, acesso público/privado) e primeiros passos."""
import base64

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import routes
from app.api.routes import api, public
from app.config import settings
from app.core import auth
from app.db import get_session
from app.models import PropertyPhoto, User

from .conftest import make_lead, make_property

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


def durl(raw, mime="image/jpeg"):
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


@pytest.fixture
def client(session, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "secret_key", "k")
    routes._public_hits.clear()
    auth._attempts.clear()
    session.add(User(email="cor@x.test", name="C", role="corretora", password_hash=auth.hash_password("senha-muito-boa")))
    session.commit()
    app = FastAPI()
    app.include_router(public)
    app.include_router(api)
    app.dependency_overrides[get_session] = lambda: session
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": "cor@x.test", "password": "senha-muito-boa"}).status_code == 200
    return c


def test_upload_cover_delete(client, session):
    p = make_property(session)
    r1 = client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(JPEG)}).json()
    r2 = client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(PNG, "image/png")}).json()
    assert len(r2["photos"]) == 2 and r2["photos"][0] == r1["photos"][0]
    second = r2["photos"][1]
    r3 = client.post(f"/api/properties/{p.id}/photos/{second}/cover").json()
    assert r3["photos"][0] == second
    r4 = client.request("DELETE", f"/api/properties/{p.id}/photos/{second}").json()
    assert r4["photos"] == [r1["photos"][0]]


def test_rejects_invalid_and_large_images(client, session):
    p = make_property(session)
    assert client.post(f"/api/properties/{p.id}/photos", json={"data_url": "data:text/html;base64,PGI+"}).status_code == 400
    assert client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(b"<svg></svg>", "image/svg+xml")}).status_code == 400
    big = b"\xff\xd8\xff" + b"\x00" * (routes.MAX_PHOTO_BYTES + 10)
    assert client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(big)}).status_code in (413, 422)
    assert client.post(f"/api/properties/{p.id}/photos", json={"data_url": "data:image/jpeg;base64,@@@"}).status_code == 400


def test_photo_limit(client, session, monkeypatch):
    monkeypatch.setattr(routes, "MAX_PHOTOS", 2)
    p = make_property(session)
    for _ in range(2):
        client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(JPEG)})
    assert client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(JPEG)}).status_code == 400


def test_photo_visibility(client, session):
    p = make_property(session, published=False)
    pid = client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(JPEG)}).json()["photos"][0]
    r = client.get(f"/api/public/photos/{pid}")
    assert r.status_code == 200 and r.content == JPEG and "private" in r.headers["cache-control"]
    anon = TestClient(client.app)
    assert anon.get(f"/api/public/photos/{pid}").status_code == 404  # não publicado: só logado
    p.published = True
    session.commit()
    r = anon.get(f"/api/public/photos/{pid}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and "public" in r.headers["cache-control"]
    assert anon.get("/api/public/properties").json()[0]["photos"] == [pid]


def test_photos_removed_with_property(client, session):
    p = make_property(session, is_fictitious=True)
    client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(JPEG)})
    session.delete(p)
    session.flush()
    assert session.query(PropertyPhoto).count() == 0


def test_onboarding_steps(client, session):
    make_property(session, is_fictitious=True)
    steps = {s["key"]: s["done"] for s in client.get("/api/onboarding").json()["steps"]}
    assert steps == {"demo": False, "property": False, "photo": False, "publish": False, "clients": False, "links": None}
    session.query(__import__("app.models", fromlist=["Property"]).Property).delete()
    p = make_property(session, is_fictitious=False, published=True)
    make_lead(session, is_fictitious=False)
    client.post(f"/api/properties/{p.id}/photos", json={"data_url": durl(JPEG)})
    steps = {s["key"]: s["done"] for s in client.get("/api/onboarding").json()["steps"]}
    assert all(v for k, v in steps.items() if k != "links")
