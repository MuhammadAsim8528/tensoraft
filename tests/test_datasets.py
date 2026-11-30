import csv, io, time, zipfile, json
import pytest
from fastapi.testclient import TestClient
from modelbuilder.datasets import prepare, normalize
from modelbuilder import api

def sample_csv():
    f=io.StringIO(); w=csv.writer(f); w.writerow(["text","label"])
    words="red blue green orange yellow violet brown black white silver gold pink".split()
    for label,topic in [("fruit","apple banana mango"),("vehicle","truck car engine")]:
        for word in words: w.writerow([f"{topic} {word}",label])
    return f.getvalue()
def test_dataset_integrity():
    s=sample_csv(); data,raw,digest=prepare(s)
    assert prepare(s)[2]==digest
    assert data["counts"]==[16,4,4]
    sets=[{normalize(t) for t,_ in split} for split in data["splits"]]
    assert not any(sets[i]&sets[j] for i in range(3) for j in range(i+1,3))
    with pytest.raises(ValueError,match="Conflicting"): prepare(s+"apple banana mango red,vehicle\n")
    with pytest.raises(ValueError,match="header"): prepare("label,text\nfruit,apple\n")
def test_custom_dataset_roundtrip(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path); monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    with TestClient(api.app) as c:
        p=c.post("/api/projects",json={"title":"Data test"}).json(); pid=p["id"]
        body={"expected_revision":1,"csv_text":sample_csv()}
        assert c.post(f"/api/projects/{pid}/dataset",json={**body,"csv_text":"bad,data\n"}).status_code==422
        r=c.post(f"/api/projects/{pid}/dataset",json=body); assert r.status_code==201,r.text
        d=r.json(); assert d["project"]["rev"]==2 and d["dataset"]["labels"]==["fruit","vehicle"]
        assert c.post(f"/api/projects/{pid}/dataset",json=body).status_code==409
        assert c.get(f"/api/projects/{pid}/dataset").json()["id"]==d["dataset"]["id"]
        patch={"width":16,"heads":2,"layers":1,"epochs":8,"expected_revision":2}
        r=c.put(f"/api/projects/{pid}/spec",json=patch); assert r.status_code==200,r.text
        assert r.json()["config"]["dataset_id"]==d["dataset"]["id"]
        r=c.post(f"/api/projects/{pid}/runs",json={"expected_revision":3,"request_key":"custom-fixture-run"}); assert r.status_code==202,r.text
        rid=r.json()["id"]
        end=time.monotonic()+90
        while time.monotonic()<end:
            run=c.get(f"/api/projects/{pid}/runs").json()[0]
            if run["state"] not in ("queued","running","cancel_requested"): break
            time.sleep(.3)
        assert run["state"]=="succeeded",run
        assert run["metrics"]["test"]["count"]==4
        pred=c.post(f"/api/runs/{rid}/predict",json={"text":"apple banana"}); assert pred.status_code==200,pred.text
        assert set(pred.json()["scores"])=={"fruit","vehicle"}
        out=c.get(f"/api/runs/{rid}/export")
        with zipfile.ZipFile(io.BytesIO(out.content)) as z:
            assert json.loads(z.read("labels.json"))==["fruit","vehicle"]
            assert not any("dataset" in x.lower() for x in z.namelist())
        restored=c.post(f"/api/projects/{pid}/restore",json={"source_revision":1,"expected_revision":3})
        assert restored.status_code==200 and "dataset_id" not in restored.json()["config"]
