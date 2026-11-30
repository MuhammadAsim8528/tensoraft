import json
from pathlib import Path
from fastapi.testclient import TestClient
from modelbuilder import api

def test_project_lifecycle_and_compute(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path)
    monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    with TestClient(api.app) as c:
        p=c.post("/api/projects",json={"title":"Original","objective":"Classify"}).json()
        pid=p["id"]; assert p["status"]=="active" and p["metadata_revision"]==1
        change={"title":"Renamed","objective":"New brief","expected_metadata_revision":1}
        r=c.patch("/api/projects/"+pid,json=change)
        assert r.status_code==200 and r.json()["rev"]==1 and r.json()["metadata_revision"]==2
        assert c.patch("/api/projects/"+pid,json=change).status_code==409
        assert c.post("/api/projects/"+pid+"/lifecycle",json={"action":"trash","expected_metadata_revision":2,"confirmation":"wrong"}).status_code==422
        r=c.post("/api/projects/"+pid+"/lifecycle",json={"action":"trash","expected_metadata_revision":2,"confirmation":"Renamed"})
        assert r.status_code==200 and r.json()["status"]=="trashed"
        assert c.get("/api/projects").json()==[]
        assert c.get("/api/projects?status=trashed").json()[0]["id"]==pid
        assert c.post("/api/projects/"+pid+"/runs",json={"expected_revision":1,"request_key":"trash-block"}).status_code==409
        assert c.get("/api/projects/"+pid+"/notebook?revision=1").status_code==409
        r=c.post("/api/projects/"+pid+"/lifecycle",json={"action":"restore","expected_metadata_revision":3})
        assert r.status_code==200 and r.json()["title"]=="Renamed"
        assert c.get("/api/projects/"+pid+"/notebook?revision=2").status_code==409
        nb=c.get("/api/projects/"+pid+"/notebook?revision=1")
        assert nb.status_code==200 and nb.json()["nbformat"]==4
        namespace={}
        monkeypatch.chdir(tmp_path)
        for cell in nb.json()["cells"]:
            if cell["cell_type"]=="code":
                exec(compile("".join(cell["source"]),"exported-notebook","exec"),namespace)
        assert namespace["metrics"]["initial_hash"]!=namespace["metrics"]["trained_hash"]
        assert Path(namespace["archive"]).is_file()
        info=c.get("/api/compute").json()
        assert info["local"]["disk_free_bytes"]>0
        assert all(x["state"]!="connected" for x in info["providers"])
        assert c.get("/assets/settings.js").status_code==200
