import time, urllib.parse
from fastapi import FastAPI
from fastapi.testclient import TestClient
from modelbuilder import colab, integrations as i

def setup(monkeypatch):
    i.SESSIONS.clear();i.PENDING.clear()
    monkeypatch.setattr(i,"google_config",lambda:("test.apps.googleusercontent.com","secret"))
    app=FastAPI();app.include_router(i.router);app.include_router(colab.router)
    return TestClient(app,base_url="http://127.0.0.1:8765")

def test_separate_scope_and_missing_authorization(monkeypatch):
    c=setup(monkeypatch)
    assert c.get("/api/integrations/colab/resources").status_code==409
    r=c.get("/api/integrations/google/start?mode=colab",follow_redirects=False)
    q=urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)
    assert colab.SCOPE in q["scope"][0].split()
    assert "https://www.googleapis.com/auth/colaboratory" not in q["scope"][0].split()
    assert i.PENDING[q["state"][0]]["mode"]=="colab"

def test_colab_token_not_returned_and_disconnect(monkeypatch):
    c=setup(monkeypatch)
    i.SESSIONS["fake-session"]={"identity":{"sub":"x"},"expires":time.monotonic()+100,"colab":{"token":"private-token","expires":time.monotonic()+100}}
    c.cookies.set(i.SESSION_COOKIE,"fake-session")
    def fetch(token,endpoint):
        assert token=="private-token"
        return {"runtimeSpecs":[{"key":{"accelerator":"T4"},"eligible":True}]} if endpoint=="runtimespecs" else {"runtimes":[{"name":"runtimes/test","runtimeSpec":{"accelerator":"T4"},"connectionInfo":{"token":"private-proxy"}}]}
    monkeypatch.setattr(colab,"fetch",fetch)
    r=c.get("/api/integrations/colab/resources")
    assert r.status_code==200 and "private-proxy" not in r.text and "private-token" not in r.text
    assert r.json()["runtimes"][0]["runtimeSpec"]["accelerator"]=="T4"
    assert c.post("/api/integrations/colab/disconnect",headers={"origin":"http://127.0.0.1:8765"}).status_code==200
    assert c.get("/api/integrations/colab/resources").status_code==409
