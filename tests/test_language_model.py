import io,json,time,zipfile
import pytest
from fastapi.testclient import TestClient
from modelbuilder import api
from modelbuilder.corpus import prepare_corpus

def documents():
    return "\n".join(f"{subject} travels across {place}. The {subject} explores the {place}." for subject in ["astronaut","rover","probe","satellite","comet","spacecraft"] for place in ["moon","orbit","mars","sky"])

def test_corpus_split_and_bounds():
    text=documents()
    d,raw,digest=prepare_corpus(text)
    assert d["counts"]==[16,4,4]
    assert digest==prepare_corpus(text)[2]
    sets=[set(x) for x in d["splits"]]
    assert not any(sets[i]&sets[j] for i in range(3) for j in range(i+1,3))
    assert prepare_corpus(text+"\n"+text.splitlines()[0].upper())[0]["duplicates_removed"]==1
    with pytest.raises(ValueError): prepare_corpus("one\ntwo")
    with pytest.raises(ValueError): prepare_corpus(text+"\n"+"a"*1001)

def test_language_model_api(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path);monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    config={"method":"scratch_lm","width":16,"heads":2,"layers":1,"epochs":3,"decoder":{"context_length":128,"ffn_multiplier":2,"activation":"relu","batch_size":4,"learning_rate":0.003,"seed":42}}
    with TestClient(api.app) as c:
        assert any(x["id"]=="scratch_lm" for x in c.get("/api/model-families").json())
        plan=c.post("/api/design/preview",json=config)
        assert plan.status_code==200 and plan.json()["family"]["task"]=="Text generation"
        assert c.post("/api/design/preview",json={**config,"heads":3}).status_code==422
        p=c.post("/api/projects",json={"title":"Decoder test","objective":"Text continuation","config":config}).json();pid=p["id"]
        assert p["config"]==config
        assert c.get(f"/api/projects/{pid}/dataset").json()["mode"]=="missing"
        assert c.post(f"/api/projects/{pid}/runs",json={"expected_revision":1,"request_key":"lm-no-data"}).status_code==422
        r=c.post(f"/api/projects/{pid}/dataset",json={"expected_revision":1,"text_corpus":documents()})
        assert r.status_code==201,r.text
        assert r.json()["dataset"]["format"]=="corpus" and r.json()["project"]["rev"]==2
        incompatible={k:v for k,v in config.items() if k!="decoder"};incompatible.update(method="scratch",expected_revision=2)
        assert c.put(f"/api/projects/{pid}/spec",json=incompatible).status_code==409
        nb=c.get(f"/api/projects/{pid}/notebook?revision=2")
        assert nb.status_code==200 and nb.json()["metadata"]["tensoraft"]["method"]=="scratch_lm"
        r=c.post(f"/api/projects/{pid}/runs",json={"expected_revision":2,"request_key":"lm-api-real"})
        assert r.status_code==202,r.text
        rid=r.json()["id"]
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            r=c.get(f"/api/projects/{pid}/runs").json()[0]
            if r["state"] not in ("queued","running","cancel_requested"):break
            time.sleep(.3)
        assert r["state"]=="succeeded",r
        m=r["metrics"]
        assert m["task"]=="causal_lm" and m["initial_hash"]!=m["trained_hash"]
        assert m["test"]["count"]>0 and m["test"]["perplexity"]>0
        assert m["decoder"]==config["decoder"] and m["context_length"]==128
        assert m["parameters"]<=plan.json()["estimated_max_parameters"]
        req={"text":"The astronaut","max_new_tokens":8,"temperature":0.}
        output=c.post(f"/api/runs/{rid}/predict",json=req)
        assert output.status_code==200,output.text
        g=output.json()
        assert g["kind"]=="generation" and isinstance(g["continuation"],str) and 0<=g["generated_tokens"]<=8
        assert c.post(f"/api/runs/{rid}/predict",json=req).json()==g
        assert c.post(f"/api/runs/{rid}/predict",json={**req,"max_new_tokens":33}).status_code==422
        out=c.get(f"/api/runs/{rid}/export")
        assert out.status_code==200,out.text
        with zipfile.ZipFile(io.BytesIO(out.content)) as z:
            assert {"model.safetensors","config.json","tokenizer.json","recipe.json","manifest.json"}<=set(z.namelist())
            assert not any("corpus" in n or "dataset" in n for n in z.namelist())
            saved=json.loads(z.read("config.json"))
            assert saved["activation_function"]=="relu" and saved["n_inner"]==32 and saved["n_positions"]==128
            export=tmp_path/"independent-reload";export.mkdir();z.extractall(export)
        from modelbuilder.language_model import generate_lm,verified_model
        assert generate_lm(export,"The astronaut",8,0.)==g
        model,_,_=verified_model(export)
        import torch
        with torch.inference_mode():
            a=model(input_ids=torch.tensor([[1,10,11,12]]),use_cache=False).logits
            b=model(input_ids=torch.tensor([[1,10,11,13]]),use_cache=False).logits
        assert torch.allclose(a[:,:3],b[:,:3],atol=1e-5)
        target=export/"tokenizer.json";target.write_text("{}",encoding="utf-8")
        with pytest.raises(ValueError,match="checksum"): verified_model(export)
        restored=c.put(f"/api/projects/{pid}/spec",json={**incompatible,"detach_dataset":True})
        assert restored.status_code==200 and "dataset_id" not in restored.json()["config"]
        original=c.post(f"/api/projects/{pid}/restore",json={"source_revision":2,"expected_revision":3})
        assert original.status_code==200 and original.json()["config"]["method"]=="scratch_lm" and original.json()["config"]["dataset_id"]
        evidence={"metrics":m,"generation":g,"artifact_names":sorted(z.namelist())}
        print("LM_SMOKE_EVIDENCE="+json.dumps(evidence,ensure_ascii=True))
