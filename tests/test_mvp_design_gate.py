"""Baseline stress probes. AWS interactions are mocked; no live resource mutation."""
import base64,json,uuid,io,zipfile
from test_cloud_stage import env,embedded,call,payload,create,create_run,event,USER_A,USER_B,PID,RID

def test_quota_and_pagination_stress(env):
    ns,aws=env
    ids=[str(uuid.UUID(int=i+1)) for i in range(100)]
    for pid in ids:
        assert create(ns,pid=pid)["statusCode"]==201
        assert create(ns,pid=pid)["statusCode"]==201
    assert create(ns,pid=str(uuid.uuid4()))["statusCode"]==409
    assert aws.tables["projects"].rows[(USER_A,"~quota")]["project_count"]==100
    found=[];cursor=None
    for _ in range(6):
        e=event("GET /api/projects",USER_A)
        if cursor:e["queryStringParameters"]={"cursor":cursor}
        r=ns["handler"](e,None);assert r["statusCode"]==200
        d=payload(r);found.extend(p["id"] for p in d["projects"]);cursor=d["next_cursor"]
        if not cursor:break
    assert sorted(found)==sorted(ids) and len(found)==100
    assert payload(call(ns,"GET /api/projects",USER_B))["projects"]==[]

def test_replayed_runs_and_cross_owner_stress(env):
    ns,aws=env;create(ns)
    for _ in range(100):assert create_run(ns)["statusCode"]==201
    assert aws.tables["projects"].rows[(USER_A,PID)]["run_count"]==1
    routes=["GET /api/projects/{id}/runs/{run}/notebook","POST /api/projects/{id}/runs/{run}/cancel","GET /api/projects/{id}/runs/{run}/artifact","PUT /api/projects/{id}/runs/{run}/artifact"]
    for _ in range(25):
        for route in routes:
            assert call(ns,route,USER_B,pid=PID,rid=RID)["statusCode"]==404
    assert payload(call(ns,"GET /api/projects/{id}/runs",pid=PID))["runs"][0]["state"]=="planned"

def test_archive_and_malformed_request_probes(env):
    ns,_=env;create(ns);create_run(ns)
    bad_inputs=["{","[]","null",'{"id":"x","id":"y"}','{"title":NaN}']
    for raw in bad_inputs:
        e=event("POST /api/projects",USER_A);e["body"]=raw
        assert ns["handler"](e,None)["statusCode"] in (400,413,422)
    for files in [[("../escape",b"x")],[("model.safetensors",b"0"*8100000)],[("manifest.json",b"{}"),("manifest.json",b"{}")]]:
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
            for name,content in files:z.writestr(name,content)
        e=event("PUT /api/projects/{id}/runs/{run}/artifact",USER_A,pid=PID,rid=RID)
        e.update(headers={"content-type":"application/zip"},isBase64Encoded=True,body=base64.b64encode(out.getvalue()).decode())
        assert ns["handler"](e,None)["statusCode"]==422
    assert payload(call(ns,"GET /api/projects/{id}/runs",pid=PID))["runs"][0]["state"]=="planned"
