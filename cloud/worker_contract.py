"""Pure worker protocol; no provider calls. A lease never implies execution has stopped."""
import hashlib
import secrets

LEASE_SECONDS=90
MAX_JOB_SECONDS=900
MAX_ATTEMPTS=3
ACTIVE_WORKER_STATES={"worker_running","worker_cancel_requested"}
WORKER_STATES=ACTIVE_WORKER_STATES|{"worker_queued","worker_reconcile","worker_result_ready","worker_failed"}
class WorkerConflict(ValueError):pass

def token_hash(token):
    if not isinstance(token,str) or len(token)!=64 or any(c not in "0123456789abcdef" for c in token):
        raise WorkerConflict("Invalid lease token")
    return hashlib.sha256(token.encode()).hexdigest()

def worker_transition(row,action,data,now):
    """Return a patch and optional new lease token; caller persists via CAS."""
    state=row["state"];epoch=int(row.get("worker_epoch",0));attempt=int(row.get("worker_attempt",0))
    patch={"worker_version":int(row.get("worker_version",0))+1}
    def change(new,**fields):
        patch.update(state=new,**fields)
    def require_lease():
        if state not in ACTIVE_WORKER_STATES or data.get("epoch")!=epoch or type(data.get("epoch")) is not int:
            raise WorkerConflict("Stale or inactive lease")
        if not secrets.compare_digest(token_hash(data.get("token")),row.get("worker_token_hash","")):
            raise WorkerConflict("Stale or inactive lease")
        if now>=int(row["worker_lease_until"]) or now>=int(row["worker_deadline"]):
            raise WorkerConflict("Lease expired; reconcile before restarting")
    if action=="queue":
        if row["provider"]!="local" or state!="planned" or data.get("consent") is not True:raise WorkerConflict("Approve a planned local run")
        change("worker_queued")
    elif action=="claim":
        if state!="worker_queued" or attempt>=MAX_ATTEMPTS:raise WorkerConflict("No claimable job")
        # Worker generates token before request so an ambiguous claim can be retried safely.
        digest=token_hash(data.get("token"))
        change("worker_running",worker_epoch=epoch+1,worker_attempt=attempt+1,
            worker_token_hash=digest,worker_lease_until=now+LEASE_SECONDS,worker_deadline=now+MAX_JOB_SECONDS,worker_progress={},worker_failure="")
    elif action=="heartbeat":
        require_lease()
        change(state,worker_lease_until=min(now+LEASE_SECONDS,int(row["worker_deadline"])))
        if "progress" in data:
            progress=data["progress"]
            if not isinstance(progress,dict) or set(progress)!={"epoch","loss_milli","accuracy_bps"}:raise ValueError("Invalid progress")
            bounds={"epoch":(1,12),"loss_milli":(0,1000000),"accuracy_bps":(0,10000)}
            for name,(low,high) in bounds.items():
                if type(progress[name]) is not int or not low<=progress[name]<=high:raise ValueError("Invalid progress value")
            if progress["epoch"]<int(row.get("worker_progress",{}).get("epoch",0)):raise WorkerConflict("Progress cannot move backward")
            patch["worker_progress"]=progress
    elif action=="cancel":
        if state=="worker_queued":change("cancelled")
        elif state=="worker_running":change("worker_cancel_requested")
        else:raise WorkerConflict("Job cannot be cancelled in this state")
    elif action=="ack_cancel":
        require_lease()
        if state!="worker_cancel_requested":raise WorkerConflict("Cancellation was not requested")
        change("cancelled",worker_token_hash="",worker_lease_until=0)
    elif action=="finish":
        require_lease()
        if state!="worker_running":raise WorkerConflict("Cancellation takes precedence")
        digest=data.get("artifact_sha256")
        if not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid artifact checksum")
        change("worker_result_ready",worker_result_sha256=digest,worker_token_hash="",worker_lease_until=0)
    elif action=="fail":
        require_lease()
        if state!="worker_running":raise WorkerConflict("Cancellation takes precedence")
        reason=data.get("reason")
        if reason not in ("training_failed","deadline","dataset_mismatch","source_mismatch","dependency_missing"):raise ValueError("Unknown failure category")
        change("worker_failed",worker_failure=reason,worker_token_hash="",worker_lease_until=0)
    elif action=="expire":
        if state not in ACTIVE_WORKER_STATES or now<min(int(row["worker_lease_until"]),int(row["worker_deadline"])):
            raise WorkerConflict("Lease is not expired")
        change("worker_reconcile",worker_token_hash="",worker_lease_until=0)
    elif action=="retry":
        if state not in ("worker_reconcile","worker_failed") or data.get("confirmed_stopped") is not True or attempt>=MAX_ATTEMPTS:
            raise WorkerConflict("Confirm old worker stopped; retry limit applies")
        change("worker_queued")
    else:raise ValueError("Unknown worker action")
    return patch
