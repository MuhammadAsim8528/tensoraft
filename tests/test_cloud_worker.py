"""Cloud worker contract, tenant separation, and real subprocess CPU training."""
import base64,json,hashlib,uuid
from pathlib import Path
import pytest
from test_cloud_stage import env,embedded,call,payload,event,create,create_run,USER_A,USER_B,PID,RID,error
from modelbuilder.managed_worker import run_worker,build_result

ROUTE="POST /api/projects/{id}/runs/{run}/worker"
TOKEN="a"*64
def op(ns,action,user=USER_A,**data):return call(ns,ROUTE,user,{"action":action,**data},PID,RID)
def setup(ns):
    assert create(ns)["statusCode"]==201
    assert create_run(ns,provider="local")["statusCode"]==201

def test_worker_claim_replay_and_fencing(env,monkeypatch):
    ns,aws=env;setup(ns)
    assert op(ns,"queue",USER_B,consent=True)["statusCode"]==404
    assert op(ns,"queue",consent=True)["statusCode"]==200
    assert op(ns,"claim",token=TOKEN)["statusCode"]==200
    r=op(ns,"claim",token=TOKEN);assert r["statusCode"]==200
    p=payload(r);assert p["worker_attempt"]==1 and p["worker_epoch"]==1
    assert TOKEN not in r["body"] and "worker_token_hash" not in r["body"]
    assert op(ns,"claim",token="b"*64)["statusCode"]==409
    assert op(ns,"heartbeat",epoch=1,token="b"*64)["statusCode"]==409
    assert op(ns,"cancel")["statusCode"]==200
    assert op(ns,"finish",epoch=1,token=TOKEN,artifact_sha256="c"*64)["statusCode"]==409
    assert op(ns,"ack_cancel",epoch=1,token=TOKEN)["statusCode"]==200
    assert payload(op(ns,"status"))["state"]=="cancelled"

def test_stale_update_rejected(env,monkeypatch):
    ns,aws=env;setup(ns);op(ns,"queue",consent=True)
    table=aws.tables["runs"];original=table.update_item
    def race(**kw):
        # Another claimant won immediately before our conditional write.
        row=table.rows[table.key(kw["Key"])]
        row.update(state="worker_running",worker_version=row["worker_version"]+1)
        return original(**kw)
    monkeypatch.setattr(table,"update_item",race)
    assert op(ns,"claim",token=TOKEN)["statusCode"]==409

def test_expired_claim_requires_reconciliation(env,monkeypatch):
    ns,aws=env;setup(ns);op(ns,"queue",consent=True)
    p=payload(op(ns,"claim",token=TOKEN))
    monkeypatch.setattr(ns["time"],"time",lambda:p["worker_lease_until"]+1)
    assert op(ns,"heartbeat",epoch=1,token=TOKEN)["statusCode"]==409
    assert payload(op(ns,"expire"))["state"]=="worker_reconcile"
    assert op(ns,"retry",confirmed_stopped=False)["statusCode"]==409
    assert payload(op(ns,"retry",confirmed_stopped=True))["state"]=="worker_queued"
    assert payload(op(ns,"claim",token="b"*64))["worker_epoch"]==2
    assert op(ns,"heartbeat",epoch=1,token=TOKEN)["statusCode"]==409

def test_real_worker_cpu_subprocess(env,tmp_path):
    ns,aws=env;setup(ns);op(ns,"queue",consent=True)
    class Transport:
        def action(self,action,**data):
            r=op(ns,action,**data);assert r["statusCode"]==200,r
            return payload(r)
        def upload(self,path):
            e=event("PUT /api/projects/{id}/runs/{run}/artifact",USER_A,pid=PID,rid=RID)
            e.update(headers={"content-type":"application/zip"},isBase64Encoded=True,body=base64.b64encode(path.read_bytes()).decode())
            r=ns["handler"](e,None);assert r["statusCode"]==200,r
            return payload(r)
    out=tmp_path/"worker-output"
    assert run_worker(Transport(),out)=="artifact_received_unverified"
    assert (out/"result.zip").is_file()
    metrics=json.loads((out/"model"/"metrics.json").read_text(encoding="utf-8"))
    assert metrics["initial_hash"]!=metrics["trained_hash"]
    assert len(aws.objects)==1
    p=payload(op(ns,"status"))
    assert p["worker_result_sha256"]==hashlib.sha256((out/"result.zip").read_bytes()).hexdigest()
    assert p["state"]=="artifact_received_unverified"

def test_worker_confirms_cancel_after_process_stops(env,tmp_path,monkeypatch):
    from modelbuilder import managed_worker as w
    ns,aws=env;setup(ns);op(ns,"queue",consent=True)
    class Process:
        returncode=None
        def poll(self):return self.returncode
        def terminate(self):self.returncode=-1
        def wait(self,timeout):return self.returncode
    process=Process()
    monkeypatch.setattr(w.subprocess,"Popen",lambda *a,**k:process)
    class Transport:
        def action(self,action,**data):
            if action=="heartbeat":op(ns,"cancel")
            if action=="ack_cancel":assert process.poll() is not None
            r=op(ns,action,**data);assert r["statusCode"]==200,r
            return payload(r)
        def upload(self,path):pytest.fail("Cancelled job must not upload")
    assert run_worker(Transport(),tmp_path/"cancelled")=="cancelled"
    assert payload(op(ns,"status"))["state"]=="cancelled"
    assert not aws.objects
