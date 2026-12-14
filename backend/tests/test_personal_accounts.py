import hashlib

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import main, accounts
from app.models import User, Account


def test_personal_workspace(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path / "test.db"), connect_args={"check_same_thread": False})
    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "SessionLocal", sessions)
    monkeypatch.setenv("EVADE_CREDENTIAL_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("EVADE_AD_HOST", raising=False)
    monkeypatch.setattr(main, "probe_eva", lambda key: None)
    with TestClient(main.app) as client:
        with sessions() as db:
            db.add(User(name="admin", token_hash=hashlib.sha256(b"bootstrap").hexdigest(), is_admin=True))
            db.commit()
        admin = {"Authorization": "Bearer bootstrap"}
        headers = []
        ids = []
        for login in ("alice", "bob"):
            payload = dict(login=login, password="example long password")
            assert client.post("/admin/accounts", headers=admin, json=payload).status_code == 201
            assert client.post("/auth/login/local", json=dict(payload, password="wrong")).status_code == 401
            result = client.post("/auth/login/local", json=payload).json()
            ids.append(result["user"]["id"])
            h = {"Authorization": "Bearer " + result["session"]}
            headers.append(h)
            assert client.post("/admin/accounts", headers=h, json=payload).status_code == 403
            assert client.get("/tasks", headers=h).status_code == 403
            assert not client.get("/integrations/eva", headers=h).json()["connected"]
            assert client.put("/integrations/eva", headers=h, json={"token": "private-key-" + login}).is_success
            assert client.get("/me/team", headers=h).json()["members"] is None
            assert client.put("/me/team", headers=h, json={"members": ["CmfPerson:" + login]}).is_success
        with sessions() as db:
            assert main.retrieve_eva_credential(db, ids[0]) == "private-key-alice"
            assert main.retrieve_eva_credential(db, ids[1]) == "private-key-bob"
        assert client.get("/me/team", headers=headers[0]).json()["members"] == ["CmfPerson:alice"]
        assert client.post("/auth/session", headers=headers[1]).is_success
        assert client.get("/me/team", headers={"X-EvaDE-User": ids[0]}).status_code == 409
        assert client.post("/auth/login/ad", json=payload).status_code == 503
        monkeypatch.setattr(accounts, "directory", lambda *_: "ad:example")
        a = client.post("/auth/login/ad", json=payload).json()["user"]
        assert a["id"] not in ids and not a["is_admin"]
        assert client.post("/auth/login/ad", json=payload).json()["user"] == a
        with sessions() as db:
            assert db.get(Account, "ad:example").password_hash is None
