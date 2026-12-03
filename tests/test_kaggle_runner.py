import io,json,zipfile
from pathlib import Path
import pytest
from fastapi import HTTPException
from modelbuilder import kaggle_runner as k
ROOT=Path(__file__).resolve().parent.parent
PROJECT={"id":"project-test","status":"active","rev":1,"config":{"method":"scratch","width":16,"heads":2,"layers":1,"epochs":1}}

def test_private_notebook_no_data_or_keys():
    raw=k.package(PROJECT,1,"test_user","NvidiaTeslaT4",ROOT)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert set(z.namelist())=={"kernel-metadata.json","training.ipynb"}
        meta=json.loads(z.read("kernel-metadata.json"))
        assert meta["is_private"]=="true" and meta["enable_internet"]=="false"
        assert meta["enable_gpu"]=="true" and meta["dataset_sources"]==[]
        assert json.loads(z.read("training.ipynb"))["metadata"]["tensoraft"]["revision"]==1

@pytest.mark.parametrize("change", [{"dataset_id":"private-id"},{"method":"scratch_lm"}])
def test_private_dataset_not_submitted(change):
    with pytest.raises(HTTPException) as err:k.package({**PROJECT,"config":{**PROJECT["config"],**change}},1,"test_user","cpu",ROOT)
    assert err.value.status_code==422

def test_submit_idempotent_and_status(monkeypatch,tmp_path):
    calls=[]
    monkeypatch.setattr(k,"connection",lambda:("kaggle",{"KAGGLE_API_TOKEN":"fake"}))
    class Result:
        returncode=0
        stdout=b"test_user/tensoraft has status complete"
    def run(args,**kw):
        assert not kw["shell"] and "fake" not in " ".join(args)
        calls.append(args)
        if args[2]=="push":
            meta=json.loads((Path(args[4])/"kernel-metadata.json").read_text())
            assert meta["is_private"]=="true"
        return Result()
    monkeypatch.setattr(k.subprocess,"run",run)
    a=k.submit(PROJECT,1,"test_user","cpu","request-1",ROOT,tmp_path)
    b=k.submit(PROJECT,1,"test_user","cpu","request-1",ROOT,tmp_path)
    assert a["id"]==b["id"] and len(calls)==1
    assert k.refresh(tmp_path,a["id"])["state"]=="completed"

def test_ambiguous_submit_no_retry(monkeypatch,tmp_path):
    monkeypatch.setattr(k,"connection",lambda:("kaggle",{}))
    calls=[]
    def timeout(*args,**kw):
        calls.append(1)
        raise TimeoutError
    monkeypatch.setattr(k.subprocess,"run",timeout)
    a=k.submit(PROJECT,1,"test_user","cpu","request-1",ROOT,tmp_path)
    assert a["state"]=="unknown"
    assert k.submit(PROJECT,1,"test_user","cpu","request-1",ROOT,tmp_path)["state"]=="unknown"
    assert len(calls)==1
