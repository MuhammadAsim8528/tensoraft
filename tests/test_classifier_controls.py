import io,json,os,time,zipfile
from pathlib import Path
import pytest
import torch
from fastapi.testclient import TestClient
from modelbuilder import api
from modelbuilder.engine import Encoder,classification_metrics,encoder_settings,bert_settings
from modelbuilder.families import preview

def csv_text():
    return "text,label\n"+"\n".join(f"{topic} {color},{label}" for label,topic in [("billing","refund invoice payment"),("shipping","delivery parcel tracking")] for color in "red blue green orange yellow violet brown black white silver gold pink".split())

def terminal(client,pid,rid,timeout=120):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        row=next(x for x in client.get(f"/api/projects/{pid}/runs").json() if x["id"]==rid)
        if row["state"] not in ("queued","running","cancel_requested"):return row
        time.sleep(.2)
    raise AssertionError("Training timed out")

def test_classification_metrics_and_legacy_defaults():
    m=classification_metrics(torch.tensor([0,1,1,0]),torch.tensor([0,0,1,1]),2)
    assert m["confusion_matrix"]==[[1,1],[1,1]]
    assert m["accuracy"]==m["macro_f1"]==.5
    cfg={"width":16,"heads":2,"layers":2,"epochs":1}
    d=encoder_settings(cfg)
    assert d["sequence_length"]==24 and d["pooling"]=="mean" and d["blocks"][1]["activation"]=="relu"
    model=Encoder(10,cfg,2)
    assert not torch.equal(model.encoder.layers[0].linear1.weight,model.encoder.layers[1].linear1.weight)
    assert bert_settings({})["train_block_1"] and not bert_settings({})["train_block_0"]

def test_independent_encoder_blocks_roundtrip(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path);monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    cfg={"method":"scratch","width":16,"heads":2,"layers":2,"epochs":3,
         "encoder":{"sequence_length":48,"pooling":"max","batch_size":8,"learning_rate":.003,"weight_decay":0.0,"seed":7,
         "blocks":[{"ffn_multiplier":2,"activation":"relu","dropout":.1,"norm_first":False},{"ffn_multiplier":4,"activation":"gelu","dropout":.2,"norm_first":True}]}}
    with TestClient(api.app) as c:
        plan=c.post("/api/design/preview",json=cfg)
        assert plan.status_code==200,plan.text
        assert plan.json()["config"]==cfg
        assert c.post("/api/design/preview",json={**cfg,"encoder":{**cfg["encoder"],"blocks":[]}}).status_code==422
        assert c.post("/api/design/preview",json={**cfg,"bert":{}}).status_code==422
        assert c.post("/api/design/preview",json={**cfg,"encoder":{**cfg["encoder"],"seed":True}}).status_code==422
        model=Encoder(10,cfg,2)
        assert model.position.num_embeddings==48 and model.pooling=="max"
        assert model.encoder.layers[0].linear1.out_features==32
        assert model.encoder.layers[1].linear1.out_features==64 and model.encoder.layers[1].norm_first
        assert model.encoder.layers[0].dropout.p==.1 and model.encoder.layers[1].dropout.p==.2
        p=c.post("/api/projects",json={"title":"Encoder technical test","config":cfg}).json();pid=p["id"]
        assert c.post(f"/api/projects/{pid}/dataset",json={"expected_revision":1,"csv_text":csv_text()}).status_code==201
        r=c.post(f"/api/projects/{pid}/runs",json={"expected_revision":2,"request_key":"encoder-details-run"})
        assert r.status_code==202,r.text
        rid=r.json()["id"];result=terminal(c,pid,rid)
        assert result["state"]=="succeeded",result
        m=result["metrics"];assert m["encoder"]==cfg["encoder"] and m["initial_hash"]!=m["trained_hash"]
        assert m["parameters"]<=plan.json()["estimated_max_parameters"]
        assert sum(sum(row) for row in m["test"]["confusion_matrix"])==4
        expected=c.post(f"/api/runs/{rid}/predict",json={"text":"invoice refund"}).json()
        out=c.get(f"/api/runs/{rid}/export")
        assert out.status_code==200,out.text
        folder=tmp_path/"extracted";folder.mkdir()
        with zipfile.ZipFile(io.BytesIO(out.content)) as z:z.extractall(folder)
        import importlib.util
        spec=importlib.util.spec_from_file_location("portable_encoder",folder/"engine.py");module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        assert module.predict(folder,"invoice refund")==expected
        nb=c.get(f"/api/projects/{pid}/notebook?revision=2").json()
        legacy={k:cfg[k] for k in ("method","width","heads","layers","epochs")}
        legacy["epochs"]=4;legacy["expected_revision"]=2
        updated=c.put(f"/api/projects/{pid}/spec",json=legacy)
        assert updated.status_code==200 and updated.json()["config"]["encoder"]==cfg["encoder"]
        legacy.update(layers=1,expected_revision=3)
        reduced=c.put(f"/api/projects/{pid}/spec",json=legacy)
        assert reduced.status_code==200 and reduced.json()["config"]["encoder"]["blocks"]==cfg["encoder"]["blocks"][:1]
        cells="\n".join("".join(cell["source"]) for cell in nb["cells"] if cell["cell_type"]=="code")
        assert "'sequence_length': 48" in cells and "'norm_first': True" in cells
        print("ENCODER_EVIDENCE="+json.dumps({"parameters":m["parameters"],"test":m["test"],"baseline_validation":m["baseline_validation"],"encoder":m["encoder"],"seconds":m["seconds"]}))

def test_bert_group_selection():
    from transformers import BertConfig,BertForSequenceClassification
    from modelbuilder.pretrained import set_trainable
    model=BertForSequenceClassification(BertConfig(vocab_size=128,hidden_size=128,num_hidden_layers=2,num_attention_heads=2,intermediate_size=512,num_labels=2))
    opts=bert_settings({"bert":{"train_embeddings":False,"train_block_0":False,"train_block_1":False,"train_pooler":False}})
    groups=set_trainable(model,opts)
    assert sum(p.numel() for p in model.parameters() if p.requires_grad)==258
    assert [k for k,v in groups.items() if v["trainable"]]==["classifier"]
    opts=bert_settings({"bert":{"train_embeddings":True,"train_block_0":True,"train_block_1":True,"train_pooler":True}})
    groups=set_trainable(model,opts)
    assert all(p.requires_grad for p in model.parameters()) and all(x["trainable"] for x in groups.values())

@pytest.mark.skipif(os.environ.get("TENSORAFT_TEST_PINNED_BERT")!="1",reason="Opt-in cached pinned checkpoint integration test")
def test_real_bert_selective_finetune(tmp_path,monkeypatch):
    from modelbuilder import pretrained
    root=Path(__file__).resolve().parent.parent
    cache=root/"local-data"/"hf-cache"
    path=pretrained.base(cache)
    assert pretrained.sha(path/"model.safetensors")==pretrained.WEIGHT_SHA
    monkeypatch.setattr(pretrained,"base",lambda _:path)
    monkeypatch.setattr(api,"DATA",tmp_path);monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    cfg={"method":"pretrained_bert","width":32,"heads":4,"layers":1,"epochs":2,
         "bert":{"sequence_length":32,"batch_size":4,"learning_rate":.0005,"weight_decay":0.0,"seed":8,"classifier_dropout":0.0,"train_embeddings":False,"train_block_0":True,"train_block_1":False,"train_pooler":False}}
    with TestClient(api.app) as c:
        plan=c.post("/api/design/preview",json=cfg)
        assert plan.status_code==200,plan.text
        p=c.post("/api/projects",json={"title":"Pinned BERT technical test","config":cfg}).json();pid=p["id"]
        assert c.post(f"/api/projects/{pid}/dataset",json={"expected_revision":1,"csv_text":csv_text()}).status_code==201
        r=c.post(f"/api/projects/{pid}/runs",json={"expected_revision":2,"request_key":"bert-details-run"})
        assert r.status_code==202,r.text
        rid=r.json()["id"];result=terminal(c,pid,rid)
        assert result["state"]=="succeeded",result
        m=result["metrics"];assert m["bert"]==cfg["bert"] and m["initial_hash"]!=m["trained_hash"]
        assert m["frozen_parameters_verified"] and m["base_weight_sha256"]==pretrained.WEIGHT_SHA
        assert set(k for k,v in m["parameter_groups"].items() if v["trainable"])=={"bert.encoder.layer.0","classifier"}
        assert m["parameters"]<=plan.json()["estimated_max_parameters"]
        assert m["trainable_parameters"]<=plan.json()["estimated_max_trainable_parameters"]
        expected=c.post(f"/api/runs/{rid}/predict",json={"text":"invoice refund"});assert expected.status_code==200,expected.text
        out=c.get(f"/api/runs/{rid}/export");assert out.status_code==200,out.text
        folder=tmp_path/"extracted";folder.mkdir()
        with zipfile.ZipFile(io.BytesIO(out.content)) as z:
            assert "LICENSE.txt" in z.namelist()
            z.extractall(folder)
        assert pretrained.predict_pretrained(folder,"invoice refund")==expected.json()
        print("BERT_EVIDENCE="+json.dumps({"parameters":m["parameters"],"trainable":m["trainable_parameters"],"groups":m["parameter_groups"],"test":m["test"],"seconds":m["seconds"],"bert":m["bert"],"base":m["base_model"],"sha256":m["base_weight_sha256"]}))
