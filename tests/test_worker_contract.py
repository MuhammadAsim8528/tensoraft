import pytest
from cloud.worker_contract import worker_transition,WorkerConflict,MAX_ATTEMPTS,LEASE_SECONDS

TOKEN="a"*64
OTHER="b"*64
def row():return {"provider":"local","state":"planned"}
def step(r,action,now=100,**data):return {**r,**worker_transition(r,action,data,now)}
def claimed():
    return step(step(row(),"queue",consent=True),"claim",token=TOKEN)
def test_lifecycle_and_fencing():
    r=claimed();assert r["worker_epoch"]==1
    assert TOKEN not in r.values()
    with pytest.raises(WorkerConflict):step(r,"claim",token=OTHER)
    with pytest.raises(WorkerConflict):step(r,"heartbeat",epoch=1,token=OTHER)
    r=step(r,"heartbeat",110,epoch=1,token=TOKEN)
    assert r["worker_lease_until"]==110+LEASE_SECONDS
    r=step(r,"finish",120,epoch=1,token=TOKEN,artifact_sha256="c"*64)
    assert r["state"]=="worker_result_ready"
    with pytest.raises(WorkerConflict):step(r,"finish",121,epoch=1,token=TOKEN,artifact_sha256="d"*64)
def test_cancel_priority():
    r=step(claimed(),"cancel",110)
    with pytest.raises(WorkerConflict):step(r,"finish",120,epoch=1,token=TOKEN,artifact_sha256="c"*64)
    assert step(r,"ack_cancel",120,epoch=1,token=TOKEN)["state"]=="cancelled"
def test_expiry_and_retry():
    r=claimed()
    with pytest.raises(WorkerConflict):step(r,"expire",101)
    with pytest.raises(WorkerConflict):step(r,"heartbeat",190,epoch=1,token=TOKEN)
    r=step(r,"expire",190)
    assert r["state"]=="worker_reconcile"
    with pytest.raises(WorkerConflict):step(r,"retry",191,confirmed_stopped=False)
    r=step(r,"retry",191,confirmed_stopped=True)
    r=step(r,"claim",192,token=OTHER)
    assert r["worker_epoch"]==2
    with pytest.raises(WorkerConflict):step(r,"heartbeat",193,epoch=1,token=TOKEN)
def test_retry_bound():
    r=claimed()
    for i in range(MAX_ATTEMPTS):
        now=100+i*100
        r=step(r,"fail",now+1,epoch=i+1,token=TOKEN,reason="training_failed")
        if i<MAX_ATTEMPTS-1:
            r=step(r,"retry",now+2,confirmed_stopped=True)
            r=step(r,"claim",now+100,token=TOKEN)
    with pytest.raises(WorkerConflict):step(r,"retry",400,confirmed_stopped=True)
def test_remote_provider_cannot_use_local_worker():
    with pytest.raises(WorkerConflict):step({"provider":"kaggle","state":"planned"},"queue",consent=True)

def test_bounded_monotonic_progress():
    r=claimed()
    p={"epoch":2,"loss_milli":350,"accuracy_bps":8500}
    r=step(r,"heartbeat",110,epoch=1,token=TOKEN,progress=p)
    assert r["worker_progress"]==p
    with pytest.raises(WorkerConflict):step(r,"heartbeat",111,epoch=1,token=TOKEN,progress={**p,"epoch":1})
    with pytest.raises(ValueError):step(r,"heartbeat",111,epoch=1,token=TOKEN,progress={**p,"accuracy_bps":10001})
    with pytest.raises(ValueError):step(r,"heartbeat",111,epoch=1,token=TOKEN,progress={**p,"loss_milli":True})
