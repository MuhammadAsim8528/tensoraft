import json
import threading
import time
import uuid
import pytest
from fastapi.testclient import TestClient
from modelbuilder import api
from modelbuilder.local_queue import OwnerLock

def wait_for(predicate,timeout=5):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate(): return
        time.sleep(.02)
    assert predicate(),"Timed out waiting for queue state"

def test_database_owner_lock(tmp_path):
    p=tmp_path/"state.db"
    owner=OwnerLock(p)
    try:
        with pytest.raises(RuntimeError,match="Another local Tensoraft"): OwnerLock(p)
    finally: owner.close()
    OwnerLock(p).close()

def test_fifo_idempotency_and_cancellation(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path); monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    started=threading.Event(); release=threading.Event(); third=threading.Event()
    seen=[]
    def execution(rid,cfg,progress,cancel):
        seen.append(rid)
        if len(seen)==1:
            started.set()
            if not release.wait(5): raise TimeoutError("test release")
        else:
            third.set()
            deadline=time.monotonic()+5
            while not cancel():
                if time.monotonic()>deadline: raise TimeoutError("test cancellation")
                time.sleep(.02)
            raise InterruptedError
        return {"queue_test":True}
    monkeypatch.setattr(api,"execute_run",execution)
    with TestClient(api.app) as c:
        p=c.post("/api/projects",json={"title":"queue test"}).json()
        p2=c.post("/api/projects",json={"title":"other project"}).json()
        def submit(project,key):
            r=c.post(f"/api/projects/{project['id']}/runs",json={"expected_revision":1,"request_key":key})
            assert r.status_code==202,r.text
            return r.json()
        a=submit(p,"queue-test-001")
        assert started.wait(3)
        b=submit(p2,"queue-test-002")
        z=submit(p,"queue-test-003")
        assert b["state"]=="queued" and b["queue_position"]==1
        assert z["state"]=="queued" and z["queue_position"]==2
        assert submit(p2,"queue-test-002")["id"]==b["id"]
        assert c.post("/api/runs/"+b["id"]+"/cancel").json()["state"]=="cancelled"
        assert api.run(z["id"])["queue_position"]==1
        release.set()
        assert third.wait(3)
        assert seen==[a["id"],z["id"]]
        assert c.post("/api/runs/"+z["id"]+"/cancel").json()["state"]=="cancel_requested"
        wait_for(lambda:api.run(z["id"])["state"]=="cancelled")
        assert api.run(a["id"])["state"]=="succeeded"
        assert c.get("/api/health").json()["run_counts"]=={"cancelled":2,"succeeded":1}

def test_restart_holds_pending_and_interrupts_unknown_execution(tmp_path,monkeypatch):
    monkeypatch.setattr(api,"DATA",tmp_path); monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    seen=[]
    def execute(rid,cfg,progress,cancel):
        seen.append(rid)
        return {"queue_test":True}
    monkeypatch.setattr(api,"execute_run",execute)
    with TestClient(api.app) as c:
        p=c.post("/api/projects",json={"title":"recovery"}).json()
    ids={state:str(uuid.uuid4()) for state in ("queued","running","cancel_requested")}
    with api.db() as db:
        for state,rid in ids.items():
            db.execute("INSERT INTO runs(id,project_id,rev,state,config,request_key) VALUES(?,?,?,?,?,?)",(rid,p["id"],p["rev"],state,json.dumps(p["config"]),rid))
    with TestClient(api.app) as c:
        assert api.run(ids["queued"])["state"]=="held"
        assert api.run(ids["running"])["state"]=="interrupted"
        assert api.run(ids["cancel_requested"])["state"]=="interrupted"
        assert seen==[]
        body={"action":"archive","expected_metadata_revision":p["metadata_revision"]}
        assert c.post("/api/projects/"+p["id"]+"/lifecycle",json=body).status_code==409
        assert c.post("/api/runs/"+ids["running"]+"/resume").status_code==409
        assert c.post("/api/runs/"+ids["queued"]+"/resume").status_code==202
        wait_for(lambda:api.run(ids["queued"])["state"]=="succeeded")
        assert seen==[ids["queued"]]
        assert c.post("/api/projects/"+p["id"]+"/lifecycle",json=body).status_code==200


def test_real_training_in_queue(tmp_path,monkeypatch):
    """Exercise two real scratch training jobs via API, not a simulated metric."""
    monkeypatch.setattr(api,"DATA",tmp_path); monkeypatch.setattr(api,"DB",tmp_path/"state.db")
    execute=api.execute_run; started=threading.Event(); release=threading.Event()
    seen=[]
    def gated(rid,cfg,progress,cancel):
        seen.append(rid)
        if len(seen)==1:
            started.set()
            assert release.wait(10)
        return execute(rid,cfg,progress,cancel)
    monkeypatch.setattr(api,"execute_run",gated)
    with TestClient(api.app) as c:
        p=c.post("/api/projects",json={"title":"real queue training"}).json(); pid=p["id"]
        config={"width":16,"heads":2,"layers":1,"epochs":1,"expected_revision":1}
        assert c.put(f"/api/projects/{pid}/spec",json=config).status_code==200
        req={"expected_revision":2,"request_key":"real-queued-first"}
        a=c.post(f"/api/projects/{pid}/runs",json=req).json()
        assert started.wait(5)
        try:
            b=c.post(f"/api/projects/{pid}/runs",json={**req,"request_key":"real-queued-second"}).json()
            assert b["state"]=="queued" and b["queue_position"]==1
        finally: release.set()
        wait_for(lambda:api.run(b["id"])["state"] in ("succeeded","failed","cancelled"),timeout=40)
        assert seen==[a["id"],b["id"]]
        for rid in seen:
            r=api.run(rid)
            assert r["state"]=="succeeded",r
            assert r["metrics"]["initial_hash"]!=r["metrics"]["trained_hash"]
            assert c.post(f"/api/runs/{rid}/predict",json={"text":"invoice refund"}).status_code==200
