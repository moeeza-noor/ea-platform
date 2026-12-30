"""MFA, session revocation, workspace MFA policy, encryption at rest and verifiable workspace deletion."""
import io
import zipfile
from pathlib import Path

from conftest import PASSWORD, make_client, register

SECRET_DOC = "Board minutes: the acquisition of Northwind closes in March. Codename BLUEHERON."


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _enrol(client, h):
    from app.core import totp
    setup = client.post("/api/auth/mfa/setup", headers=h).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    assert client.post("/api/auth/mfa/enable", json={"code": "000000"}, headers=h).status_code == 422
    r = client.post("/api/auth/mfa/enable", json={"code": totp.code_at(setup["secret"])}, headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["session"]["mfa"] is True and len(data["recovery_codes"]) == 8
    assert all(len(c.replace("-", "")) == 20 for c in data["recovery_codes"])  # 80 bits each
    return setup["secret"], data


def test_mfa_enrolment_login_replay_and_recovery(tmp_path):
    from app.core import totp
    with make_client(tmp_path) as client:
        h, _ = register(client)
        secret, data = _enrol(client, h)
        # enabling MFA ends sessions created without it
        assert client.get("/api/auth/me", headers=h).status_code == 401
        h2 = _auth(data["access_token"])
        assert client.get("/api/auth/me", headers=h2).json()["user"]["mfa_enabled"] is True

        # the secret is not stored in clear
        from app.core.db import new_session
        from app.core.models import User
        db = new_session()
        u = db.query(User).one()
        assert secret not in (u.mfa_secret_enc or "") and u.mfa_recovery_hashes and data["recovery_codes"][0] not in u.mfa_recovery_hashes
        db.close()

        r = client.post("/api/auth/login", json={"email": "owner@acme.test", "password": PASSWORD})
        assert r.json().get("mfa_required") is True and "access_token" not in r.json()
        challenge = r.json()["mfa_token"]
        # the challenge is not a session
        assert client.get("/api/auth/me", headers=_auth(challenge)).status_code == 401
        assert client.post("/api/auth/login/mfa", json={"mfa_token": challenge, "code": "123456"}).status_code == 401

        # pretend enrolment happened a minute ago, so the current code is fresh (instead of sleeping 30 s)
        db = new_session()
        db.query(User).update({User.mfa_last_step: totp.current_step() - 2})
        db.commit()
        db.close()
        code = totp.code_at(secret)
        r = client.post("/api/auth/login/mfa", json={"mfa_token": challenge, "code": code})
        assert r.status_code == 200 and r.json()["session"]["mfa"] is True
        assert client.post("/api/auth/login/mfa", json={"mfa_token": challenge, "code": code}).status_code == 401

        from app.core.deps import limiter
        limiter.reset()  # 5 second-factor attempts per minute per user; this test uses more
        rc = data["recovery_codes"][0]
        r = client.post("/api/auth/login/mfa", json={"mfa_token": challenge, "code": rc.upper()})
        assert r.status_code == 200
        assert client.post("/api/auth/login/mfa", json={"mfa_token": challenge, "code": rc}).status_code == 401
        h3 = _auth(r.json()["access_token"])
        audit = client.get("/api/audit", headers=h3).json()
        assert any(a["action"] == "mfa.recovery_code_used" for a in (audit if isinstance(audit, list) else audit["items"]))

        # turning MFA off needs the password and a valid second factor
        assert client.post("/api/auth/mfa/disable", json={"code": data["recovery_codes"][1], "password": "wrong"},
                           headers=h3).status_code == 400
        r = client.post("/api/auth/mfa/disable", json={"code": data["recovery_codes"][1], "password": PASSWORD}, headers=h3)
        assert r.status_code == 200 and r.json()["user"]["mfa_enabled"] is False
        assert "access_token" in client.post("/api/auth/login", json={"email": "owner@acme.test", "password": PASSWORD}).json()


def test_password_change_and_logout_everywhere_revoke_sessions(tmp_path):
    with make_client(tmp_path) as client:
        h, _ = register(client)
        h = _auth(client.post("/api/auth/workspaces", json={"name": "Second Co"}, headers=h).json()["access_token"])
        other = _auth(client.post("/api/auth/login", json={"email": "owner@acme.test", "password": PASSWORD}).json()["access_token"])
        r = client.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "An0therStr0ngOne"}, headers=h)
        assert r.status_code == 200
        assert client.get("/api/auth/me", headers=other).status_code == 401
        assert client.get("/api/auth/me", headers=h).status_code == 401
        fresh = _auth(r.json()["access_token"])
        assert client.get("/api/auth/me", headers=fresh).status_code == 200
        # the event is in both workspaces' audit logs
        for w in r.json()["workspaces"]:
            log = client.get("/api/audit", headers={**fresh, "X-Tenant-Id": w["id"]}).json()
            assert any(a["action"] == "user.password_change" for a in log), w["name"]
        assert client.post("/api/auth/logout-everywhere", headers=fresh).status_code == 200
        assert client.get("/api/auth/me", headers=fresh).status_code == 401


def test_workspace_mfa_policy(tmp_path):
    with make_client(tmp_path) as client:
        h, data = register(client)
        # cannot require MFA before using it yourself (no lock-out)
        assert client.patch("/api/admin/workspace", json={"require_mfa": True}, headers=h).status_code == 422
        r = client.post("/api/admin/users", json={"email": "member@acme.test", "role": "architect"}, headers=h)
        temp = r.json()["temporary_password"]
        _, enrolled = _enrol(client, h)
        h = _auth(enrolled["access_token"])
        assert client.patch("/api/admin/workspace", json={"require_mfa": True}, headers=h).status_code == 200

        m = client.post("/api/auth/login", json={"email": "member@acme.test", "password": temp}).json()
        assert m["mfa_required_by_workspace"] is True
        mh = _auth(m["access_token"])
        r = client.get("/api/entities", headers=mh)
        assert r.status_code == 403 and "MFA_REQUIRED" in r.json()["detail"]
        assert client.get("/api/auth/me", headers=mh).status_code == 200  # can still reach set-up
        _, menrolled = _enrol(client, mh)
        assert client.get("/api/entities", headers=_auth(menrolled["access_token"])).status_code == 200
        # nobody can turn MFA off while a workspace requires it
        sec = client.get("/api/admin/workspace/security", headers=h).json()
        assert sec["require_mfa"] and all(x["mfa_enabled"] for x in sec["members"])


def test_uploaded_files_are_encrypted_at_rest(tmp_path):
    from app.core import crypto
    with make_client(tmp_path) as client:
        ha, _ = register(client, "a@bank.test", "Bank A")
        hb, _ = register(client, "b@other.test", "Other B")
        r = client.post("/api/documents", files={"file": ("minutes.txt", SECRET_DOC.encode(), "text/plain")}, headers=ha)
        assert r.status_code == 200, r.text
        files = [p for p in (tmp_path / "storage").rglob("*") if p.is_file()]
        assert len(files) == 1
        blob = files[0].read_bytes()
        assert blob.startswith(crypto.MAGIC) and b"BLUEHERON" not in blob and b"Northwind" not in blob

        # another workspace's key cannot open it, even with the master key
        from app.core.db import new_session, set_tenant_context
        from app.core.models import Tenant
        db = new_session()
        set_tenant_context(db, None, bypass=True)
        a, b = db.query(Tenant).filter_by(name="Bank A").one(), db.query(Tenant).filter_by(name="Other B").one()
        assert a.data_key_enc and a.data_key_enc != b.data_key_enc
        try:
            crypto.decrypt_file_bytes(db, b, blob, files[0].name)
            raise AssertionError("cross-tenant decryption succeeded")
        except crypto.CryptoError:
            pass
        db.close()

        # the customer's export contains the original file
        z = zipfile.ZipFile(io.BytesIO(client.get("/api/admin/export", headers=ha).content))
        doc = [n for n in z.namelist() if n.startswith("documents/")]
        assert z.read(doc[0]).decode() == SECRET_DOC


def test_master_key_rotation(tmp_path):
    from app.core import config, crypto
    import os
    k1, k2 = crypto.generate_key(), crypto.generate_key()
    with make_client(tmp_path, extra={"DATA_ENCRYPTION_KEY": k1}) as client:
        h, _ = register(client)
        client.post("/api/documents", files={"file": ("minutes.txt", SECRET_DOC.encode(), "text/plain")}, headers=h)
        os.environ.update({"DATA_ENCRYPTION_KEY": k2, "DATA_ENCRYPTION_OLD_KEYS": k1})
        config.get_settings.cache_clear()
        z = zipfile.ZipFile(io.BytesIO(client.get("/api/admin/export", headers=h).content))
        assert SECRET_DOC in [z.read(n).decode() for n in z.namelist() if n.startswith("documents/")]
        # the data key was re-wrapped with the new key, so the old one can be retired
        os.environ.pop("DATA_ENCRYPTION_OLD_KEYS")
        config.get_settings.cache_clear()
        z = zipfile.ZipFile(io.BytesIO(client.get("/api/admin/export", headers=h).content))
        assert SECRET_DOC in [z.read(n).decode() for n in z.namelist() if n.startswith("documents/")]
        # a wrong key fails closed
        os.environ["DATA_ENCRYPTION_KEY"] = crypto.generate_key()
        config.get_settings.cache_clear()
        try:
            client.get("/api/admin/export", headers=h)
            raise AssertionError("export with the wrong key succeeded")
        except crypto.CryptoError:
            pass


def test_close_reopen_and_purge_workspace(tmp_path):
    from conftest import say
    with make_client(tmp_path) as client:
        h, data = register(client, "a@bank.test", "Bank A")
        hb, _ = register(client, "b@other.test", "Other B")
        slug, tid = data["current_workspace"]["slug"], data["current_workspace"]["id"]
        conv = client.post("/api/conversations", json={}, headers=h).json()["id"]
        say(client, h, conv, "We use Salesforce for CRM and SAP S/4HANA for ERP.")
        client.post("/api/documents", files={"file": ("minutes.txt", SECRET_DOC.encode(), "text/plain")}, headers=h)
        convb = client.post("/api/conversations", json={}, headers=hb).json()["id"]
        say(client, hb, convb, "We use Workday for HR.")

        assert client.post("/api/admin/workspace/close", json={"confirm_slug": "wrong", "password": PASSWORD}, headers=h).status_code == 422
        assert client.post("/api/admin/workspace/close", json={"confirm_slug": slug, "password": "nope"}, headers=h).status_code == 400
        r = client.post("/api/admin/workspace/close", json={"confirm_slug": slug, "password": PASSWORD}, headers=h)
        assert r.status_code == 200 and r.json()["status"] == "pending_deletion"
        # read and export still work; writes do not
        assert client.get("/api/entities", headers=h).status_code == 200
        assert client.get("/api/admin/export", headers=h).status_code == 200
        assert client.post("/api/conversations", json={}, headers=h).status_code in (200, 403)
        r = client.post(f"/api/conversations/{conv}/messages", json={"content": "We also use Oracle."}, headers=h)
        assert r.status_code == 403 and "deletion" in r.json()["detail"]

        assert client.post("/api/admin/workspace/reopen", headers=h).json()["status"] == "active"
        client.post("/api/admin/workspace/close", json={"confirm_slug": slug, "password": PASSWORD}, headers=h)

        from app.core.db import new_session, set_tenant_context
        from app.core.models import DeletionRecord, Tenant
        from app.services import lifecycle
        db = new_session()
        assert lifecycle.purge_due(db) == {"purged": 0, "due": 0}  # grace period not over
        set_tenant_context(db, None, bypass=True)
        t = db.get(Tenant, tid)
        t.settings = {**t.settings, "closure": {**t.settings["closure"], "purge_after": "2000-01-01T00:00:00+00:00"}}
        db.commit()
        assert lifecycle.purge_due(db)["purged"] == 1

        set_tenant_context(db, None, bypass=True)
        assert db.get(Tenant, tid) is None
        leftovers = {tbl.name: n for tbl in lifecycle.tenant_tables()
                     if (n := db.execute(tbl.select().where(tbl.c.tenant_id == tid)).first())}
        assert not leftovers, leftovers
        rec = db.query(DeletionRecord).one()
        assert rec.deleted_tenant_id == tid and rec.summary["rows"]["ea_entities"] >= 2 and rec.summary["files"] == 1
        assert rec.summary["data_key_destroyed"] is True and rec.requested_by == "a@bank.test"
        db.close()
        assert not (tmp_path / "storage" / tid).exists()
        assert client.get("/api/auth/me", headers=h).status_code == 403  # the token's workspace is gone
        relog = client.post("/api/auth/login", json={"email": "a@bank.test", "password": PASSWORD}).json()
        assert relog["workspaces"] == [] and relog["current_workspace"] is None
        # the other customer is untouched
        names = [e["name"] for e in client.get("/api/entities", headers=hb).json()]
        assert "Workday" in names
