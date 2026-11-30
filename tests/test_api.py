import time
from fastapi.testclient import TestClient
from modelbuilder import api

def test_project_revisions_security_and_training(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path)
    monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    with TestClient(api.app) as client:
        assert client.get("/api/health",headers={"host":"attacker.example"}).status_code==403
        assert client.post("/api/projects",headers={"origin":"https://attacker.example"},json={"title":"blocked"}).status_code==403
        p=client.post("/api/projects",json={"title":"API test","objective":"Synthetic test"}).json()
        pid=p["id"]
        assert p["rev"]==1
        patch={"width":16,"heads":2,"layers":1,"epochs":8,"expected_revision":1}
        assert client.put(f"/api/projects/{pid}/spec",json=patch).status_code==200
        assert client.put(f"/api/projects/{pid}/spec",json=patch).status_code==409
        restored=client.post(f"/api/projects/{pid}/restore",json={"source_revision":1,"expected_revision":2}).json()
        assert restored["rev"]==3 and restored["config"]==p["config"]
        assert len(client.get(f"/api/projects/{pid}/revisions").json())==3
        req={"expected_revision":3,"request_key":"api-test-request"}
        r=client.post(f"/api/projects/{pid}/runs",json=req)
        assert r.status_code==202,r.text
        rid=r.json()["id"]
        assert client.post(f"/api/projects/{pid}/runs",json=req).json()["id"]==rid
        assert client.post(f"/api/projects/{pid}/runs",json={**req,"expected_revision":2}).status_code==409
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            r=client.get(f"/api/projects/{pid}/runs").json()[0]
            if r["state"] in ("succeeded","failed","cancelled","interrupted"): break
            time.sleep(.5)
        assert r["state"]=="succeeded",r
        assert client.post(f"/api/runs/{rid}/predict",json={"text":"refund invoice"}).status_code==200
        assert client.get(f"/api/runs/{rid}/export").content.startswith(b"PK")
        health=client.get("/api/health").json()
        assert health["run_counts"]["succeeded"]==1
        assert any(e["kind"]=="spec.restored" for e in health["recent_events"])
