"""Single-process, persistent local CPU queue. No paid or remote jobs."""
import json
import logging
import os
import threading
import time
from pathlib import Path

log=logging.getLogger(__name__)
PENDING=("queued","held","running","cancel_requested")
PENDING_MARKS=",".join("?" for _ in PENDING)
QUEUE_LIMIT=10
JOB_LIMIT_SECONDS=900

class OwnerLock:
    """OS-owned lock; released automatically if the process dies."""
    def __init__(self,path):
        self.file=open(Path(path).with_suffix(".owner.lock"),"a+b")
        try:
            if self.file.seek(0,2)==0:
                self.file.write(b"0"); self.file.flush()
            self.file.seek(0)
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise RuntimeError("Another local Tensoraft instance owns this database") from None
    def close(self):
        self.file.close()

class LocalQueue:
    def __init__(self,db,audit,execute,lock):
        self.db=db; self.audit=audit; self.execute=execute; self.lock=lock
        self.active=None; self.thread=None; self.cancel_event=None; self.closed=False
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            for row in c.execute("SELECT id,state FROM runs WHERE state IN ('queued','running','cancel_requested')").fetchall():
                state="held" if row["state"]=="queued" else "interrupted"
                reason="Held after restart; resume explicitly" if state=="held" else "Execution interrupted; submit a new run to retry"
                c.execute("UPDATE runs SET state=?,error=? WHERE id=?",(state,reason,row["id"]))
                audit(c,"run."+state,row["id"],{"reason":"restart"})
    def dispatch_locked(self):
        """Caller owns the same lock used by API mutations."""
        if self.closed or self.active is not None: return
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT id,config FROM runs WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
            if not row: return
            rid=row["id"]
            c.execute("UPDATE runs SET state='running',error=NULL WHERE id=? AND state='queued'",(rid,))
            self.audit(c,"run.running",rid,{})
        self.active=rid
        self.cancel_event=threading.Event()
        self.thread=threading.Thread(target=self._work,args=(rid,json.loads(row["config"]),self.cancel_event),name="tensoraft-local-worker",daemon=True)
        try:
            self.thread.start()
        except RuntimeError:
            with self.db() as c:
                c.execute("UPDATE runs SET state='failed',error=? WHERE id=?",("Worker could not start",rid))
                self.audit(c,"run.failed",rid,{"reason":"worker_start"})
            self.active=self.thread=self.cancel_event=None
            raise
    def _work(self,rid,cfg,event):
        deadline=time.monotonic()+JOB_LIMIT_SECONDS
        def cancelled():
            if event.is_set(): return True
            if time.monotonic()>=deadline: raise TimeoutError("Local training deadline exceeded")
            return False
        def progress(item):
            if cancelled(): raise InterruptedError("Cancellation requested")
            with self.db() as c:
                c.execute("UPDATE runs SET progress=? WHERE id=? AND state IN ('running','cancel_requested')",(json.dumps(item),rid))
        state="succeeded"; metrics=None; error=None
        try:
            metrics=self.execute(rid,cfg,progress,cancelled)
            if cancelled(): raise InterruptedError("Cancellation requested")
        except InterruptedError:
            state="cancelled"
        except Exception as e:
            state="failed"; error=type(e).__name__+": "+str(e)[:250]
        with self.lock:
            try:
                with self.db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    row=c.execute("SELECT state FROM runs WHERE id=?",(rid,)).fetchone()
                    if not row or row["state"] not in ("running","cancel_requested"):
                        raise RuntimeError("Run lost its claim")
                    if self.closed:
                        state="interrupted"; error="Service stopped; submit a new run to retry"
                    elif row["state"]=="cancel_requested" or event.is_set():
                        state="cancelled"; error=None
                    c.execute("UPDATE runs SET state=?,metrics=?,error=? WHERE id=?",(state,json.dumps(metrics) if state=="succeeded" else None,error,rid))
                    self.audit(c,"run."+state,rid,{})
            except Exception:
                self.closed=True
                log.exception("Queue stopped after a persistence failure; restart to reconcile")
            finally:
                self.active=self.thread=self.cancel_event=None
            if not self.closed:
                try: self.dispatch_locked()
                except Exception:
                    self.closed=True
                    log.exception("Queue stopped after a dispatch failure; restart to reconcile")
    def close(self):
        with self.lock:
            self.closed=True
            thread=self.thread
            if self.cancel_event: self.cancel_event.set()
        if thread:
            thread.join(timeout=30)
            if thread.is_alive(): return False
        return True
