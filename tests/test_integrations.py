import urllib.parse
from fastapi import FastAPI
from fastapi.testclient import TestClient
from modelbuilder import integrations as i

ORIGIN = "http://127.0.0.1:8765"

def client(monkeypatch):
    keys = {}
    class Vault:
        def delete_password(self, service, name):
            keys.pop(name, None)
    monkeypatch.setattr(i, "read_secret", lambda name: keys.get(name))
    monkeypatch.setattr(i, "write_secret", lambda name, value: keys.__setitem__(name, value))
    monkeypatch.setattr(i, "vault", lambda: Vault())
    monkeypatch.setattr(i, "google_config", lambda: ("test.apps.googleusercontent.com", "test-secret"))
    i.PENDING.clear()
    i.SESSIONS.clear()
    app = FastAPI()
    app.include_router(i.router)
    return TestClient(app, base_url=ORIGIN), keys

def test_credentials_never_returned(monkeypatch):
    c, keys = client(monkeypatch)
    value = "fake-secret-for-test-only"
    path = "/api/integrations/keys/openai"
    assert c.post(path, json={"value":value}).status_code == 403
    assert c.post(path, headers={"origin":"https://untrusted.invalid"}, json={"value":value}).status_code == 403
    assert c.post(path, headers={"origin":ORIGIN}, json={"value":value}).json() == {"state":"stored_unverified"}
    assert keys["openai"] == value
    response = c.get("/api/integrations")
    assert value not in response.text
    assert "test-secret" not in response.text
    assert next(p for p in response.json()["providers"] if p["id"]=="openai")["state"] == "stored_unverified"
    assert c.delete(path, headers={"origin":ORIGIN}).status_code == 200
    assert "openai" not in keys

def test_unknown_provider(monkeypatch):
    c, _ = client(monkeypatch)
    assert c.post("/api/integrations/keys/unknown", headers={"origin":ORIGIN},json={"value":"fake-credential"}).status_code == 404

def test_google_callback_requires_state_and_nonce(monkeypatch):
    c, _ = client(monkeypatch)
    start = c.get("/api/integrations/google/start", follow_redirects=False)
    assert start.status_code == 303
    q = urllib.parse.parse_qs(urllib.parse.urlparse(start.headers["location"]).query)
    state, nonce = q["state"][0], q["nonce"][0]
    assert q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == [i.REDIRECT]
    assert "test-secret" not in start.headers["location"]
    assert c.get("/api/integrations/google/callback?state=wrong&code=fake").status_code == 400
    class Token:
        def raise_for_status(self): pass
        def json(self): return {"id_token":"fake"}
    class Http:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def post(self, url, data):
            assert data["code_verifier"] and data["redirect_uri"]==i.REDIRECT
            return Token()
    monkeypatch.setattr(i.httpx,"Client",Http)
    monkeypatch.setattr(i.id_token,"verify_oauth2_token",lambda *args: {"nonce":nonce,"sub":"test-user","email":"test@example.invalid","email_verified":True})
    result = c.get("/api/integrations/google/callback",params={"state":state,"code":"fake"},follow_redirects=False)
    assert result.status_code==303
    assert c.get("/api/integrations").json()["google"]["identity"]["sub"]=="test-user"
    assert c.get("/api/integrations/google/callback",params={"state":state,"code":"fake"}).status_code==400
    assert c.post("/api/integrations/google/logout",headers={"origin":ORIGIN}).status_code==200
    assert c.get("/api/integrations").json()["google"]["identity"] is None

def test_provider_check_fixed_destination(monkeypatch):
    c, keys = client(monkeypatch)
    keys["openrouter"] = "fake-token-for-testing"
    i.LAST_CHECK.clear()
    seen = {}
    class Reply:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self,*args): pass
    class Http:
        def __init__(self, **kw):
            assert kw["follow_redirects"] is False and kw["trust_env"] is False
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def stream(self, method, url, headers):
            seen.update(method=method,url=url,headers=headers)
            return Reply()
    monkeypatch.setattr(i.httpx,"Client",Http)
    r = c.post("/api/integrations/keys/openrouter/check",headers={"origin":ORIGIN})
    assert r.json()["state"]=="endpoint_accepted"
    assert seen["url"]=="https://openrouter.ai/api/v1/key"
    assert seen["method"]=="GET"
    assert keys["openrouter"] not in r.text
    assert c.post("/api/integrations/keys/openrouter/check",headers={"origin":ORIGIN}).status_code==429
