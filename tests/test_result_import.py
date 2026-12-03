"""Real notebook-to-project round trips with an adversarial archive test."""
import io,json,os,zipfile
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from modelbuilder import api
from modelbuilder.families import canonical_config
from modelbuilder.result_import import MAX_ARCHIVE,archive_files
from test_notebooks import execute_notebook

def sample():
    return "text,label\n"+"\n".join(f"{topic} {color},{label}" for label,topic in [("billing","refund invoice"),("shipping","delivery parcel")] for color in "red blue green orange yellow violet brown black white silver gold pink".split())

def corpus():
    return "\n".join(f"The {a} discovers {b} near a remote planet." for a in ["probe","rover","astronaut","satellite","ship"] for b in ["ice","rocks","dust","water"])

def mutate(blob,fn):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:files={n:z.read(n) for n in z.namelist()}
    fn(files); out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
        for n,v in files.items():z.writestr(n,v)
    return out.getvalue()

@pytest.mark.parametrize("method",["scratch","scratch_lm","pretrained_bert"])
def test_notebook_return(tmp_path,monkeypatch,method):
    if method=="pretrained_bert" and os.environ.get("TENSORAFT_TEST_PINNED_BERT")!="1":pytest.skip("Opt-in cached checkpoint")
    root=Path(__file__).resolve().parent.parent
    data=tmp_path/"store";data.mkdir()
    monkeypatch.setattr(api,"DATA",data);monkeypatch.setattr(api,"DB",data/"state.db")
    if method=="pretrained_bert":
        cache=root/"local-data"/"hf-cache"
        monkeypatch.setenv("TENSORAFT_HF_CACHE",str(cache))
        import shutil
        shutil.copytree(cache,data/"hf-cache",symlinks=False)
    cfg={"method":method,"width":16,"heads":2,"layers":1,"epochs":1}
    if method=="pretrained_bert":cfg["bert"]={"train_block_1":False,"train_pooler":False}
    text=corpus() if method=="scratch_lm" else sample()
    cfg=canonical_config(cfg)
    work=tmp_path/"notebook";work.mkdir()
    _,ns=execute_notebook(work,monkeypatch,method,text,cfg)
    blob=Path(ns["archive"]).read_bytes()
    with TestClient(api.app) as c:
        p=c.post("/api/projects",json={"title":"Import test","config":cfg}).json();pid=p["id"]
        r=c.post(f"/api/projects/{pid}/dataset",json={"expected_revision":1,"text_corpus" if method=="scratch_lm" else "csv_text":text});assert r.status_code==201,r.text
        for rev in range(2,7):
            r=c.put(f"/api/projects/{pid}/spec",json={**cfg,"expected_revision":rev});assert r.status_code==200,r.text
        url=f"/api/projects/{pid}/results/import?revision=7"
        def upload(b):return c.post(url,content=b,headers={"Content-Type":"application/zip"})
        bad=mutate(blob,lambda f:f.update({"../escape.txt":b"not allowed"}))
        assert upload(bad).status_code==422
        assert upload(mutate(blob,lambda f:f.update({"model.safetensors":b"corrupt"}))).status_code==422
        assert c.post(url.replace("revision=7","revision=6"),content=blob,headers={"Content-Type":"application/zip"}).status_code==409
        assert c.get(f"/api/projects/{pid}/runs").json()==[]
        r=upload(blob);assert r.status_code==201,r.text
        row=r.json();rid=row["id"];m=row["metrics"]
        assert m["provenance_trust"]=="user_runner_reported" and m["evaluation_origin"]=="local_recomputed"
        assert m["trained_hash"]==ns["metrics"]["trained_hash"]
        assert m["test"]["count"]==ns["metrics"]["test"]["count"]
        assert "initial_hash" not in m and not m["history"]
        assert upload(blob).json()["id"]==rid
        assert len(c.get(f"/api/projects/{pid}/runs").json())==1
        pred=c.post(f"/api/runs/{rid}/predict",json={"text":"test input","max_new_tokens":8})
        assert pred.status_code==200,pred.text
        assert pred.json()==ns["reload_check"]
        assert c.get(f"/api/runs/{rid}/export").status_code==200

def test_duplicate_zip_member():
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as z:
        z.writestr("config.json","{}")
        with pytest.warns(UserWarning):z.writestr("config.json","{}")
    with pytest.raises(ValueError,match="duplicate"):archive_files(out.getvalue())
