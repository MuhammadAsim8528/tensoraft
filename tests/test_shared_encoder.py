"""Shared architecture contract and configurable cloud notebook integration."""
import json,itertools,base64,uuid
from pathlib import Path
import pytest
from modelbuilder.encoder_spec import canonical_encoder,TOP_CHOICES
from modelbuilder.families import canonical_config
from test_cloud_stage import env,embedded,call,create,payload,event,USER_A,PID,RID

def test_all_bounded_architectures_match_local():
    names=list(TOP_CHOICES)
    for values in itertools.product(*(TOP_CHOICES[k] for k in names)):
        raw={"method":"scratch",**dict(zip(names,values))}
        assert canonical_encoder(raw)==canonical_config(raw)

def test_custom_cloud_recipe_roundtrip(env,tmp_path,monkeypatch):
    ns,aws=env
    assert create(ns)["statusCode"]==201
    config={"method":"scratch","width":32,"heads":4,"layers":2,"epochs":1,"encoder":{"sequence_length":48,"pooling":"first","blocks":[{"activation":"relu"},{"activation":"gelu","ffn_multiplier":4,"norm_first":True}]}}
    body={"id":RID,"expected_revision":1,"provider":"local","consent":True,"config":config}
    r=call(ns,"POST /api/projects/{id}/runs",body=body,pid=PID)
    assert r["statusCode"]==201,r
    assert payload(r)["config"]==canonical_config(config)
    assert call(ns,"POST /api/projects/{id}/runs",body=body,pid=PID)["statusCode"]==201
    different={**body,"config":{**config,"width":64}}
    assert call(ns,"POST /api/projects/{id}/runs",body=different,pid=PID)["statusCode"]==409
    nb=json.loads(call(ns,"GET /api/projects/{id}/runs/{run}/notebook",pid=PID,rid=RID)["body"])
    monkeypatch.chdir(tmp_path);scope={}
    for cell in nb["cells"]:
        if cell["cell_type"]=="code":exec(compile("".join(cell["source"]),"custom-notebook","exec"),scope)
    assert scope["CONFIG"]==canonical_config(config)
    assert scope["metrics"]["encoder"]["sequence_length"]==48
    assert scope["metrics"]["initial_hash"]!=scope["metrics"]["trained_hash"]
    blob=Path(scope["archive"]).read_bytes()
    e=event("PUT /api/projects/{id}/runs/{run}/artifact",USER_A,pid=PID,rid=RID)
    e.update(headers={"content-type":"application/zip"},isBase64Encoded=True,body=base64.b64encode(blob).decode())
    result=ns["handler"](e,None)
    assert result["statusCode"]==200,result

@pytest.mark.parametrize("patch",[{"width":True},{"width":"16"},{"layers":3},{"method":"scratch_lm"},{"arbitrary_code":"print(1)"},{"encoder":{"pooling":"invalid"}},{"encoder":{"blocks":[{},{}]}}])
def test_invalid_cloud_spec_does_not_create_run(env,patch):
    ns,aws=env;create(ns)
    config={"method":"scratch","width":16,"heads":2,"layers":1,"epochs":1,**patch}
    r=call(ns,"POST /api/projects/{id}/runs",body={"id":str(uuid.uuid4()),"expected_revision":1,"provider":"local","consent":True,"config":config},pid=PID)
    assert r["statusCode"]==422
    assert not aws.tables["runs"].rows
