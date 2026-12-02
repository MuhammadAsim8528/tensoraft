import time,io,zipfile
from fastapi.testclient import TestClient
from modelbuilder import api
def test_assets(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path); monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    with TestClient(api.app) as c:
        assert "Tensoraft | Model workbench" in c.get("/").text
        for name in ("mark.svg","workbench.css","workbench.js","ui.js","layout.js","model_views.js","settings.js"):
            r=c.get("/assets/"+name)
            assert r.status_code==200 and r.headers["cache-control"]=="no-store"
        assert c.get("/assets/api.py").status_code==404
        p=c.post("/api/projects",json={"title":"Pretrained mode validation"}).json()
        r=c.put("/api/projects/"+p["id"]+"/spec",json={"width":32,"heads":4,"layers":1,"epochs":4,"method":"pretrained_bert","expected_revision":1})
        assert r.status_code==200 and r.json()["config"]["method"]=="pretrained_bert"
        assert c.post("/api/projects/"+p["id"]+"/runs",json={"expected_revision":2,"request_key":"no-data-bert"}).status_code==422
