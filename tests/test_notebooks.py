import hashlib,json,os,zipfile
from pathlib import Path
import pytest
from modelbuilder.notebooks import build_notebook
from modelbuilder.corpus import prepare_corpus
from modelbuilder.datasets import prepare
ROOT=Path(__file__).resolve().parent.parent

def execute_notebook(tmp_path,monkeypatch,method,text,cfg):
    if method=="scratch_lm":
        _,_,digest=prepare_corpus(text);name="corpus.txt"
    else:
        _,_,digest=prepare(text);name="dataset.csv"
    (tmp_path/name).write_text(text,encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    nb=build_notebook(cfg,7,digest,ROOT/"modelbuilder")
    assert nb["metadata"]["tensoraft"]["revision"]==7
    serialized=json.dumps(nb,ensure_ascii=False)
    assert all(line not in serialized for line in text.splitlines() if line!="text,label")
    namespace={}
    for cell in nb["cells"]:
        if cell["cell_type"]=="code": exec(compile("".join(cell["source"]),"portable-notebook","exec"),namespace)
    assert namespace["metrics"]["initial_hash"]!=namespace["metrics"]["trained_hash"]
    assert namespace["metrics"]["device"]==namespace["DEVICE"]
    dest=tmp_path/"reloaded";dest.mkdir()
    with zipfile.ZipFile(namespace["archive"]) as z:
        p=json.loads(z.read("notebook-provenance.json"))
        assert p["trust"]=="user_runner_reported" and p["dataset_digest"]==digest and p["revision"]==7
        assert p["config"]["method"]==method
        for n,h in p["source_sha256"].items():
            assert hashlib.sha256(z.read("training-source/"+n)).hexdigest()==h
        assert name not in z.namelist()
        z.extractall(dest)
    return dest,namespace

def test_decoder_notebook_real_cpu(tmp_path,monkeypatch):
    cfg={"method":"scratch_lm","width":16,"heads":2,"layers":1,"epochs":1}
    corpus="\n".join(f"The {a} discovers {b} near a remote planet." for a in ["probe","rover","astronaut","satellite","ship"] for b in ["ice","rocks","dust","water"])
    dest,ns=execute_notebook(tmp_path,monkeypatch,"scratch_lm",corpus,cfg)
    from modelbuilder.language_model import generate_lm
    assert generate_lm(dest,"test input",max_new_tokens=8)==ns["reload_check"]

@pytest.mark.skipif(os.environ.get("TENSORAFT_TEST_PINNED_BERT")!="1",reason="Opt-in cached BERT checkpoint notebook integration")
def test_bert_notebook_real_cpu(tmp_path,monkeypatch):
    monkeypatch.setenv("TENSORAFT_HF_CACHE",str(ROOT/"local-data"/"hf-cache"))
    cfg={"method":"pretrained_bert","width":32,"heads":4,"layers":1,"epochs":1,"bert":{"train_block_1":False,"train_pooler":False}}
    text="text,label\n"+"\n".join(f"{topic} {color},{label}" for label,topic in [("billing","refund invoice"),("shipping","delivery parcel")] for color in "red blue green orange yellow violet brown black white silver gold pink".split())
    dest,ns=execute_notebook(tmp_path,monkeypatch,"pretrained_bert",text,cfg)
    from modelbuilder.pretrained import predict_pretrained
    assert ns["metrics"]["trainable_parameters"]==258 and ns["metrics"]["frozen_parameters_verified"]
    assert predict_pretrained(dest,"test input")==ns["reload_check"]

def test_notebook_rejects_missing_required_data():
    cfg={"method":"scratch_lm","width":16,"heads":2,"layers":1,"epochs":1}
    with pytest.raises(ValueError,match="compatible dataset"):build_notebook(cfg,1,None,ROOT/"modelbuilder")


def test_custom_encoder_notebook(tmp_path,monkeypatch):
    cfg={"method":"scratch","width":16,"heads":2,"layers":2,"epochs":1,"encoder":{"sequence_length":48,"pooling":"first","blocks":[{"activation":"relu","ffn_multiplier":2},{"activation":"gelu","ffn_multiplier":4,"norm_first":True}]}}
    text="text,label\n"+"\n".join(f"{topic} {color},{label}" for label,topic in [("fruit","apple banana"),("vehicle","truck engine")] for color in "red blue green orange yellow violet brown black white silver gold pink".split())
    dest,ns=execute_notebook(tmp_path,monkeypatch,"scratch",text,cfg)
    from modelbuilder.engine import predict
    assert ns["metrics" ]["encoder" ]["sequence_length" ]==48
    assert ns["metrics"]["encoder"]["blocks"][1]["ffn_multiplier"]==4
    assert predict(dest,"test input")==ns["reload_check"]

def test_notebook_rejects_dataset_digest_mismatch(tmp_path,monkeypatch):
    cfg={"method":"scratch_lm","width":16,"heads":2,"layers":1,"epochs":1}
    corpus="\n".join(f"An isolated {a} discovers {b} near a remote planet." for a in ["probe","rover","astronaut","satellite","ship"] for b in ["ice","rocks","dust","water"])
    _,_,digest=prepare_corpus(corpus)
    (tmp_path/"corpus.txt").write_text(corpus.replace("remote planet","distant planet"),encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    nb=build_notebook(cfg,2,digest,ROOT/"modelbuilder")
    namespace={}
    cells=[x for x in nb["cells"] if x["cell_type"]=="code"]
    for cell in cells[:2]: exec(compile("".join(cell["source"]),"portable-notebook","exec"),namespace)
    with pytest.raises(ValueError,match="differs from the pinned"):exec(compile("".join(cells[2]["source"]),"portable-notebook","exec"),namespace)
    assert not list(tmp_path.glob("tensoraft-result-*"))
