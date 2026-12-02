"""Loopback-only alpha. SQLite is a local development adapter, not production multi-tenancy."""
import json, sqlite3, threading, uuid, zipfile, time
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from .project_lifecycle import migrate,require_active,router as project_router
from .notebooks import build_notebook
from .compute import capabilities
from .local_queue import LocalQueue,OwnerLock,QUEUE_LIMIT,PENDING,PENDING_MARKS
from pydantic import BaseModel, Field
from typing import Literal
from .engine import train, predict, validate
from .datasets import prepare
import csv, hashlib
ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/"local-data"; DATA.mkdir(exist_ok=True)
DB=DATA/"state.db"
LOCK=threading.Lock(); STARTED=time.monotonic()
@contextmanager
def db():
    con=sqlite3.connect(DB,timeout=10); con.row_factory=sqlite3.Row
    try:
        with con: yield con
    finally: con.close()
def init():
    with db() as c:
        c.executescript("""CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,title TEXT NOT NULL,objective TEXT NOT NULL,rev INTEGER NOT NULL,config TEXT NOT NULL); CREATE TABLE IF NOT EXISTS revisions(project_id TEXT NOT NULL,rev INTEGER NOT NULL,config TEXT NOT NULL,PRIMARY KEY(project_id,rev)); CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,rev INTEGER NOT NULL,state TEXT NOT NULL,config TEXT NOT NULL,progress TEXT,metrics TEXT,error TEXT,request_key TEXT UNIQUE);""")
        migrate(c)
        c.execute("CREATE TABLE IF NOT EXISTS datasets(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, digest TEXT NOT NULL, metadata TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, entity TEXT NOT NULL, detail TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
@asynccontextmanager
async def lifespan(app):
    owner=OwnerLock(DB)
    try:
        init()
        q=LocalQueue(db,audit,execute_run,LOCK)
    except BaseException:
        owner.close()
        raise
    app.state.owner=owner
    app.state.queue=q
    try:
        yield
    finally:
        if not q.close():
            raise RuntimeError("Worker did not stop; database lock retained until process exit")
        owner.close()
app=FastAPI(title="Tensoraft local alpha",lifespan=lifespan,docs_url=None,redoc_url=None)
@app.middleware("http")
async def local_only(request:Request,call_next):
    host=request.headers.get("host","")
    origin=request.headers.get("origin")
    if host not in ("127.0.0.1:8765","localhost:8765","testserver") or (origin and origin not in ("http://127.0.0.1:8765","http://localhost:8765")):
        return JSONResponse({"detail":"Local origin only"},status_code=403)
    try:
        if int(request.headers.get("content-length","0"))>2_200_000: return JSONResponse({"detail":"Request too large"},status_code=413)
    except ValueError: return JSONResponse({"detail":"Invalid content length"},status_code=400)
    return await call_next(request)
class Create(BaseModel):
    title:str=Field(min_length=1,max_length=100)
    objective:str=Field(default="",max_length=2000)
class Config(BaseModel):
    width:int=32; heads:int=4; layers:int=1; epochs:int=8
    method:Literal["scratch","pretrained_bert"]="scratch"
class Patch(Config):
    expected_revision:int=Field(ge=1)
class Launch(BaseModel):
    expected_revision:int=Field(ge=1)
    request_key:str=Field(min_length=8,max_length=100)
class Input(BaseModel):
    text:str=Field(min_length=1,max_length=2000)
def audit(c,kind,entity,detail):
    c.execute("INSERT INTO audit(kind,entity,detail) VALUES(?,?,?)",(kind,entity,json.dumps(detail)))
class DatasetUpload(BaseModel):
    expected_revision:int=Field(ge=1)
    csv_text:str=Field(min_length=1,max_length=1_000_000)
class Restore(BaseModel):
    expected_revision:int=Field(ge=1)
    source_revision:int=Field(ge=1)
@app.get("/api/health")
def health(request:Request):
    with db() as c:
        counts={r[0]:r[1] for r in c.execute("SELECT state,COUNT(*) FROM runs GROUP BY state")}
        events=[dict(r) for r in c.execute("SELECT seq,kind,entity,recorded_at FROM audit ORDER BY seq DESC LIMIT 20")]
    return {"mode":"local alpha","database":"reachable","uptime_seconds":round(time.monotonic()-STARTED),"active_run":request.app.state.queue.active,"queue_limit":QUEUE_LIMIT,"queue_available":not request.app.state.queue.closed,"run_counts":counts,"recent_events":events}
def project(pid):
    with db() as c: row=c.execute("SELECT * FROM projects WHERE id=?",(pid,)).fetchone()
    if not row: raise HTTPException(404,"Project not found")
    d=dict(row); d["config"]=json.loads(d["config"]); return d
def run(rid):
    with db() as c:
        row=c.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
        position=c.execute("SELECT COUNT(*) FROM runs WHERE state='queued' AND rowid<=(SELECT rowid FROM runs WHERE id=?)",(rid,)).fetchone()[0] if row and row["state"]=="queued" else None
    if not row: raise HTTPException(404,"Run not found")
    d=dict(row)
    for k in ("config","progress","metrics"):
        d[k]=json.loads(d[k]) if d[k] else None
    d["queue_position"]=position
    return d
@app.get("/")
def home():
    return FileResponse(ROOT/"web"/"index.html",headers={"Cache-Control":"no-store"})
@app.get("/assets/{name}")
def asset(name:str):
    types={"mark.svg":"image/svg+xml","workbench.css":"text/css","workbench.js":"application/javascript","ui.js":"application/javascript","settings.js":"application/javascript"}
    if name not in types: raise HTTPException(404,"Asset not found")
    return FileResponse(ROOT/"web"/name,media_type=types[name],headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
@app.get("/api/projects")
def list_projects(status:Literal["active","archived","trashed"]="active"):
    with db() as c: ids=[r[0] for r in c.execute("SELECT id FROM projects WHERE status=? ORDER BY rowid DESC LIMIT 100",(status,))]
    return [project(i) for i in ids]
@app.post("/api/projects",status_code=201)
def create(p:Create):
    pid=str(uuid.uuid4()); cfg=json.dumps(Config().model_dump())
    with db() as c:
        if not p.title.strip(): raise HTTPException(422,"Project name is required")
        c.execute("INSERT INTO projects(id,title,objective,rev,config) VALUES(?,?,?,?,?)",(pid,p.title.strip(),p.objective,1,cfg))
        c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,1,cfg))
        audit(c,"project.created",pid,{"revision":1})
    return project(pid)
@app.put("/api/projects/{pid}/spec")
def patch(pid:str,p:Patch):
    cfg=p.model_dump(exclude={"expected_revision"})
    try:
        validate(cfg)
        if cfg["method"]=="pretrained_bert" and cfg["epochs"]>4: raise ValueError("Pretrained CPU route supports at most four epochs")
    except ValueError as e: raise HTTPException(422,str(e))
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        require_active(c,pid)
        row=c.execute("SELECT config FROM projects WHERE id=? AND rev=?",(pid,p.expected_revision)).fetchone()
        if not row: raise HTTPException(409,"Revision conflict; reload")
        prev=json.loads(row[0])
        if "dataset_id" in prev: cfg["dataset_id"]=prev["dataset_id"]
        cur=c.execute("UPDATE projects SET config=?,rev=rev+1 WHERE id=? AND rev=?",(json.dumps(cfg),pid,p.expected_revision))
        if cur.rowcount!=1: raise HTTPException(409,"Revision conflict; reload")
        c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,p.expected_revision+1,json.dumps(cfg)))
        audit(c,"spec.updated",pid,{"revision":p.expected_revision+1})
    return project(pid)
@app.get("/api/projects/{pid}/revisions")
def revisions(pid:str):
    project(pid)
    with db() as c: return [{"revision":r[0],"config":json.loads(r[1])} for r in c.execute("SELECT rev,config FROM revisions WHERE project_id=? ORDER BY rev DESC",(pid,))]
@app.post("/api/projects/{pid}/restore")
def restore(pid:str,p:Restore):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        require_active(c,pid)
        row=c.execute("SELECT config FROM revisions WHERE project_id=? AND rev=?",(pid,p.source_revision)).fetchone()
        if not row: raise HTTPException(404,"Revision not found")
        cur=c.execute("UPDATE projects SET config=?,rev=rev+1 WHERE id=? AND rev=?",(row[0],pid,p.expected_revision))
        if cur.rowcount!=1: raise HTTPException(409,"Revision conflict; reload")
        c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,p.expected_revision+1,row[0]))
        audit(c,"spec.restored",pid,{"source":p.source_revision,"revision":p.expected_revision+1})
    return project(pid)
def get_dataset(pid,did):
    with db() as c: row=c.execute("SELECT digest,metadata FROM datasets WHERE id=? AND project_id=?",(did,pid)).fetchone()
    if not row: raise HTTPException(404,"Dataset not found")
    return {"id":did,"digest":row["digest"],**json.loads(row["metadata"])}
@app.get("/api/projects/{pid}/dataset")
def dataset_info(pid:str):
    p=project(pid); did=p["config"].get("dataset_id")
    return get_dataset(pid,did) if did else {"mode":"synthetic","labels":["billing","shipping","account","technical"],"counts":[400,100,100]}
@app.post("/api/projects/{pid}/dataset",status_code=201)
def upload_dataset(pid:str,p:DatasetUpload):
    try: data,raw,digest=prepare(p.csv_text)
    except (ValueError,csv.Error) as e: raise HTTPException(422,str(e))
    did=str(uuid.uuid4()); folder=DATA/"datasets"; folder.mkdir(exist_ok=True)
    target=folder/(did+".json")
    try:
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            require_active(c,pid)
            row=c.execute("SELECT config FROM projects WHERE id=? AND rev=?",(pid,p.expected_revision)).fetchone()
            if not row: raise HTTPException(409,"Revision conflict; reload")
            if c.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]>=30: raise HTTPException(429,"Local dataset version limit reached")
            target.write_bytes(raw)
            meta={"mode":"uploaded","labels":data["labels"],"counts":data["counts"],"duplicates_removed":data["duplicates_removed"]}
            c.execute("INSERT INTO datasets VALUES(?,?,?,?)",(did,pid,digest,json.dumps(meta)))
            cfg=json.loads(row[0]); cfg["dataset_id"]=did
            c.execute("UPDATE projects SET config=?,rev=rev+1 WHERE id=? AND rev=?",(json.dumps(cfg),pid,p.expected_revision))
            c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,p.expected_revision+1,json.dumps(cfg)))
            audit(c,"dataset.imported",did,{"revision":p.expected_revision+1,"digest":digest})
    except Exception:
        target.unlink(missing_ok=True); raise
    return {"project":project(pid),"dataset":get_dataset(pid,did)}
@app.get("/api/projects/{pid}/runs")
def runs(pid:str):
    project(pid)
    with db() as c: ids=[r[0] for r in c.execute("SELECT id FROM runs WHERE project_id=? ORDER BY rowid DESC LIMIT 100",(pid,))]
    return [run(i) for i in ids]
def execute_run(rid,cfg,progress,cancel):
    if cancel(): raise InterruptedError("Cancellation requested")
    dataset=None
    if cfg.get("dataset_id"):
        info=get_dataset(run(rid)["project_id"],cfg["dataset_id"])
        raw=(DATA/"datasets"/(info["id"]+".json")).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=info["digest"]: raise ValueError("Dataset integrity mismatch")
        dataset=json.loads(raw)
    if cfg.get("method")=="pretrained_bert":
        from .pretrained import train_pretrained,predict_pretrained
        m=train_pretrained(DATA/rid,cfg,dataset,DATA/"hf-cache",progress,cancel)
        if cancel(): raise InterruptedError("Cancellation requested")
        predict_pretrained(DATA/rid,"test input")
    else:
        m=train(DATA/rid,cfg,progress,cancel,dataset)
        if cancel(): raise InterruptedError("Cancellation requested")
        predict(DATA/rid,"test input")
    return m
@app.post("/api/projects/{pid}/runs",status_code=202)
def launch(pid:str,p:Launch,request:Request):
    q=request.app.state.queue
    with LOCK:
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            prior=c.execute("SELECT id,project_id,rev FROM runs WHERE request_key=?",(p.request_key,)).fetchone()
            if prior:
                if prior["project_id"]!=pid or prior["rev"]!=p.expected_revision: raise HTTPException(409,"Idempotency conflict")
                rid=prior["id"]
            else:
                if q.closed: raise HTTPException(503,"Local queue unavailable; restart and reconcile")
                require_active(c,pid)
                pr=c.execute("SELECT * FROM projects WHERE id=?",(pid,)).fetchone()
                if pr["rev"]!=p.expected_revision: raise HTTPException(409,"Revision conflict")
                if c.execute("SELECT COUNT(*) FROM runs").fetchone()[0]>=100: raise HTTPException(429,"Local alpha run cap reached")
                if c.execute(f"SELECT COUNT(*) FROM runs WHERE state IN ({PENDING_MARKS})",PENDING).fetchone()[0]>=QUEUE_LIMIT: raise HTTPException(429,"Local queue limit reached")
                rid=str(uuid.uuid4()); cfg=json.loads(pr["config"])
                if cfg.get("method")=="pretrained_bert" and not cfg.get("dataset_id"): raise HTTPException(422,"Upload a dataset before pretrained adaptation")
                c.execute("INSERT INTO runs(id,project_id,rev,state,config,request_key) VALUES(?,?,?,?,?,?)",(rid,pid,pr["rev"],"queued",pr["config"],p.request_key))
                audit(c,"run.queued",rid,{"revision":pr["rev"]})
        q.dispatch_locked()
        return run(rid)
@app.post("/api/runs/{rid}/resume",status_code=202)
def resume(rid:str,request:Request):
    q=request.app.state.queue
    with LOCK:
        if q.closed: raise HTTPException(503,"Local queue unavailable")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT project_id,state FROM runs WHERE id=?",(rid,)).fetchone()
            if not row: raise HTTPException(404,"Run not found")
            require_active(c,row["project_id"])
            if row["state"]!="held": raise HTTPException(409,"Only held runs can resume")
            c.execute("UPDATE runs SET state='queued',error=NULL WHERE id=?",(rid,))
            audit(c,"run.queued",rid,{"reason":"user_resumed"})
        q.dispatch_locked()
        return run(rid)
@app.post("/api/runs/{rid}/cancel")
def cancel(rid:str,request:Request):
    q=request.app.state.queue
    with LOCK:
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT state FROM runs WHERE id=?",(rid,)).fetchone()
            if not row: raise HTTPException(404,"Run not found")
            state=row["state"]
            if state in ("queued","held"):
                state="cancelled"
                c.execute("UPDATE runs SET state=?,error=NULL WHERE id=?",(state,rid))
                audit(c,"run.cancelled",rid,{"reason":"before_execution"})
            elif state in ("running","cancel_requested"):
                if q.active!=rid or q.cancel_event is None: raise HTTPException(409,"Worker not available; restart to reconcile")
                if state=="running":
                    state="cancel_requested"
                    c.execute("UPDATE runs SET state=? WHERE id=?",(state,rid))
                    audit(c,"run.cancel_requested",rid,{})
        if state=="cancel_requested": q.cancel_event.set()
        return {"requested":state in ("cancelled","cancel_requested"),"state":state}
@app.post("/api/runs/{rid}/predict")
def inference(rid:str,p:Input):
    if run(rid)["state"]!="succeeded": raise HTTPException(409,"No verified model")
    if run(rid)["config"].get("method")=="pretrained_bert":
        from .pretrained import predict_pretrained
        return predict_pretrained(DATA/rid,p.text)
    return predict(DATA/rid,p.text)
@app.get("/api/runs/{rid}/export")
def export(rid:str):
    if run(rid)["state"]!="succeeded": raise HTTPException(409,"No verified model")
    out=DATA/rid; dest=out/"release.zip"
    with LOCK:
        if not dest.exists():
            temp=out/"release.tmp"
            with zipfile.ZipFile(temp,"w",zipfile.ZIP_DEFLATED) as z:
                if run(rid)["config"].get("method")=="pretrained_bert":
                    from .pretrained import predict_pretrained
                    predict_pretrained(out,"test input")
                    manifest=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
                    for f in (*manifest["sha256"],"manifest.json"): z.write(out/f,f)
                    z.writestr("README.txt","Tensoraft BERT-Tiny partial fine-tune. See LICENSE.txt and provenance.json. Install torch and transformers. Load this directory using AutoModelForSequenceClassification and AutoTokenizer with local_files_only=True, trust_remote_code=False, use_safetensors=True for the model. Labels in labels.json. No training dataset included.")
                else:
                    for f in ("config.json","vocab.json","labels.json","metrics.json","manifest.json","model.safetensors"): z.write(out/f,f)
                    z.write(ROOT/"modelbuilder"/"engine.py","engine.py")
                    z.writestr("README.txt","Install torch and safetensors. Import engine.predict; call predict('.', 'invoice refund'). Review the metrics and data provenance. No production-quality guarantee.")
            temp.replace(dest)
    return FileResponse(dest,filename="model-"+rid[:8]+".zip")

app.include_router(project_router(db=lambda:db(),audit=audit,project=project,lock=LOCK))
@app.get("/api/compute")
def compute():
    return capabilities(ROOT)
@app.get("/api/projects/{pid}/notebook")
def notebook(pid:str,revision:int):
    p=project(pid)
    if p["status"]!="active" or p["rev"]!=revision: raise HTTPException(409,"Review the current active project revision")
    cfg=p["config"]; digest=get_dataset(pid,cfg["dataset_id"])["digest"] if cfg.get("dataset_id") else None
    try: nb=build_notebook(cfg,revision,digest,ROOT/"modelbuilder")
    except ValueError as e: raise HTTPException(422,str(e))
    return Response(json.dumps(nb,ensure_ascii=False),media_type="application/x-ipynb+json",headers={"Content-Disposition":"attachment; filename=tensoraft-rev-"+str(revision)+".ipynb","Cache-Control":"no-store"})
