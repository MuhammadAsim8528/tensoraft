from fastapi import FastAPI
from fastapi.testclient import TestClient
from modelbuilder import assistant as a

ORIGIN = "http://127.0.0.1:8765"
BODY = {"provider":"openrouter","model":"example/model","messages":[{"role":"user","content":"Build a classifier"}],"consent":True}

def client(monkeypatch):
    monkeypatch.setattr(a,"read_secret",lambda provider:"fake-test-key")
    monkeypatch.setattr(a,"LAST",0.0)
    monkeypatch.setattr(a,"BUSY",False)
    app=FastAPI()
    app.include_router(a.router)
    return TestClient(app,base_url=ORIGIN)

def test_requires_consent_and_local_origin(monkeypatch):
    c=client(monkeypatch)
    assert c.post("/api/assistant/ask",json=BODY).status_code==403
    assert c.post("/api/assistant/ask",headers={"origin":ORIGIN},json={**BODY,"consent":False}).status_code==422
    assert c.post("/api/assistant/ask",headers={"origin":ORIGIN},json={**BODY,"provider":"unknown"}).status_code==404
    assert c.post("/api/assistant/ask",headers={"origin":ORIGIN},json={**BODY,"model":"https://other.example?x"}).status_code==422

def test_provider_call_bounded_and_advisory(monkeypatch):
    c=client(monkeypatch)
    class Reply:
        status_code=200
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def iter_bytes(self):
            yield b'{"choices":[{"message":{"content":"Review a small encoder first."}}],"usage":{"total_tokens":50}}'
    class Http:
        def __init__(self,**kw):
            assert not kw["follow_redirects"] and not kw["trust_env"]
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def stream(self,method,url,headers,json):
            assert url=="https://openrouter.ai/api/v1/chat/completions"
            assert headers["Authorization"]=="Bearer fake-test-key"
            assert json["max_tokens"]==1024 and json["stream"] is False
            assert json["messages"][0]["role"]=="system"
            return Reply()
    monkeypatch.setattr(a.httpx,"Client",Http)
    r=c.post("/api/assistant/ask",headers={"origin":ORIGIN},json=BODY)
    assert r.status_code==200
    assert r.json()["advisory_only"] and r.json()["usage"]["total_tokens"]==50
    assert "fake-test-key" not in r.text
    assert c.post("/api/assistant/ask",headers={"origin":ORIGIN},json=BODY).status_code==429

def test_no_key_no_network(monkeypatch):
    c=client(monkeypatch)
    monkeypatch.setattr(a,"read_secret",lambda p:None)
    monkeypatch.delenv("OPENROUTER_API_KEY",raising=False)
    assert c.post("/api/assistant/ask",headers={"origin":ORIGIN},json=BODY).status_code==409
