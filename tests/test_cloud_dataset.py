"""Cloud dataset fingerprint workflow with actual portable CPU training."""
import base64,json,uuid
from pathlib import Path
from test_cloud_stage import env,embedded,call,payload,event,create,USER_A,USER_B,PID,RID
from test_dataset_contract_gate import sample

ROUTE="POST /api/projects/{id}/dataset"
def test_dataset_privacy_revision_and_real_training(env,tmp_path,monkeypatch):
    ns,aws=env;create(ns)
    body={"expected_revision":1,"csv_text":sample(),"consent":True}
    assert call(ns,ROUTE,USER_B,body,PID)["statusCode"]==404
    assert call(ns,ROUTE,body={**body,"consent":False},pid=PID)["statusCode"]==422
    r=call(ns,ROUTE,body=body,pid=PID)
    assert r["statusCode"]==200,r
    p=payload(r);assert p["revision"]==2 and p["dataset"]["counts"]==[16,4,4]
    digest=p["dataset"]["digest"]
    assert "invoice red" not in repr(aws.tables["projects"].rows)
    assert call(ns,ROUTE,body=body,pid=PID)["statusCode"]==409
    run_body={"id":RID,"expected_revision":2,"provider":"local","consent":True,"data_source":"attached"}
    r=call(ns,"POST /api/projects/{id}/runs",body=run_body,pid=PID);assert r["statusCode"]==201,r
    assert payload(r)["dataset_digest"]==digest
    r=call(ns,"GET /api/projects/{id}/runs/{run}/notebook",pid=PID,rid=RID)
    assert r["statusCode"]==200 and "invoice red" not in r["body"]
    nb=json.loads(r["body"]);monkeypatch.chdir(tmp_path)
    (tmp_path/"dataset.csv").write_text(sample(),encoding="utf-8")
    scope={}
    for cell in nb["cells"]:
        if cell["cell_type"]=="code":exec(compile("".join(cell["source"]),"dataset-notebook","exec"),scope)
    assert scope["EXPECTED_DIGEST"]==digest and scope["metrics"]["initial_hash"]!=scope["metrics"]["trained_hash"]
    assert call(ns,ROUTE,body={"expected_revision":2,"csv_text":None,"consent":True},pid=PID)["statusCode"]==200
    # The old run retains its own immutable dataset binding.
    assert call(ns,"POST /api/projects/{id}/runs",body=run_body,pid=PID)["statusCode"]==201
    e=event("PUT /api/projects/{id}/runs/{run}/artifact",USER_A,pid=PID,rid=RID)
    e.update(headers={"content-type":"application/zip"},isBase64Encoded=True,body=base64.b64encode(Path(scope["archive"]).read_bytes()).decode())
    assert ns["handler"](e,None)["statusCode"]==200

def test_attached_data_requires_valid_receipt(env):
    ns,aws=env;create(ns)
    assert call(ns,ROUTE,body={"expected_revision":1,"csv_text":"text,label\ninvalid","consent":True},pid=PID)["statusCode"]==422
    assert call(ns,"POST /api/projects/{id}/runs",body={"id":RID,"expected_revision":1,"provider":"local","consent":True,"data_source":"attached"},pid=PID)["statusCode"]==409
    assert not aws.tables["runs"].rows
