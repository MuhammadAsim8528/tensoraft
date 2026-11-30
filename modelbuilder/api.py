"""Loopback-only alpha. SQLite is a local development adapter, not production multi-tenancy."""
import json, sqlite3, threading, uuid, zipfile, time
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from .engine import train, predict, validate
ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/"local-data"; DATA.mkdir(exist_ok=True)
DB=DATA/"state.db"
LOCK=threading.Lock(); ACTIVE={"id":None}; STOP=threading.Event(); STARTED=time.monotonic()
@contextmanager
def db():
    con=sqlite3.connect(DB,timeout=10); con.row_factory=sqlite3.Row
    try:
        with con: yield con
    finally: con.close()
def init():
    with db() as c:
        c.executescript("""CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,title TEXT NOT NULL,objective TEXT NOT NULL,rev INTEGER NOT NULL,config TEXT NOT NULL); CREATE TABLE IF NOT EXISTS revisions(project_id TEXT NOT NULL,rev INTEGER NOT NULL,config TEXT NOT NULL,PRIMARY KEY(project_id,rev)); CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,rev INTEGER NOT NULL,state TEXT NOT NULL,config TEXT NOT NULL,progress TEXT,metrics TEXT,error TEXT,request_key TEXT UNIQUE);""")
        c.execute("CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, entity TEXT NOT NULL, detail TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        c.execute("UPDATE runs SET state='interrupted' WHERE state IN ('running','queued','cancel_requested')")
@asynccontextmanager
async def lifespan(app):
    init(); yield
app=FastAPI(title="Model Builder local alpha",lifespan=lifespan,docs_url=None,redoc_url=None)
@app.middleware("http")
async def local_only(request:Request,call_next):
    host=request.headers.get("host","")
    origin=request.headers.get("origin")
    if host not in ("127.0.0.1:8765","localhost:8765","testserver") or (origin and origin not in ("http://127.0.0.1:8765","http://localhost:8765")):
        return JSONResponse({"detail":"Local origin only"},status_code=403)
    return await call_next(request)
class Create(BaseModel):
    title:str=Field(min_length=1,max_length=100)
    objective:str=Field(default="",max_length=2000)
class Config(BaseModel):
    width:int=32; heads:int=4; layers:int=1; epochs:int=8
class Patch(Config):
    expected_revision:int=Field(ge=1)
class Launch(BaseModel):
    expected_revision:int=Field(ge=1)
    request_key:str=Field(min_length=8,max_length=100)
class Input(BaseModel):
    text:str=Field(min_length=1,max_length=2000)
def audit(c,kind,entity,detail):
    c.execute("INSERT INTO audit(kind,entity,detail) VALUES(?,?,?)",(kind,entity,json.dumps(detail)))
class Restore(BaseModel):
    expected_revision:int=Field(ge=1)
    source_revision:int=Field(ge=1)
@app.get("/api/health")
def health():
    with db() as c:
        counts={r[0]:r[1] for r in c.execute("SELECT state,COUNT(*) FROM runs GROUP BY state")}
        events=[dict(r) for r in c.execute("SELECT seq,kind,entity,recorded_at FROM audit ORDER BY seq DESC LIMIT 20")]
    return {"mode":"local alpha","database":"reachable","uptime_seconds":round(time.monotonic()-STARTED),"active_run":ACTIVE["id"],"run_counts":counts,"recent_events":events}
def project(pid):
    with db() as c: row=c.execute("SELECT * FROM projects WHERE id=?",(pid,)).fetchone()
    if not row: raise HTTPException(404,"Project not found")
    d=dict(row); d["config"]=json.loads(d["config"]); return d
def run(rid):
    with db() as c: row=c.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
    if not row: raise HTTPException(404,"Run not found")
    d=dict(row)
    for k in ("config","progress","metrics"):
        d[k]=json.loads(d[k]) if d[k] else None
    return d
def update(rid,**fields):
    with db() as c:
        c.execute("UPDATE runs SET "+",".join(k+"=?" for k in fields)+" WHERE id=?",(*fields.values(),rid))
        if "state" in fields: audit(c,"run."+fields["state"],rid,{})
@app.get("/")
def home(): return FileResponse(ROOT/"web"/"index.html")
@app.get("/api/projects")
def list_projects():
    with db() as c: ids=[r[0] for r in c.execute("SELECT id FROM projects ORDER BY rowid DESC LIMIT 100")]
    return [project(i) for i in ids]
@app.post("/api/projects",status_code=201)
def create(p:Create):
    pid=str(uuid.uuid4()); cfg=json.dumps(Config().model_dump())
    with db() as c:
        c.execute("INSERT INTO projects VALUES(?,?,?,?,?)",(pid,p.title,p.objective,1,cfg))
        c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,1,cfg))
        audit(c,"project.created",pid,{"revision":1})
    return project(pid)
@app.put("/api/projects/{pid}/spec")
def patch(pid:str,p:Patch):
    cfg=p.model_dump(exclude={"expected_revision"})
    try: validate(cfg)
    except ValueError as e: raise HTTPException(422,str(e))
    with db() as c:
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
        row=c.execute("SELECT config FROM revisions WHERE project_id=? AND rev=?",(pid,p.source_revision)).fetchone()
        if not row: raise HTTPException(404,"Revision not found")
        cur=c.execute("UPDATE projects SET config=?,rev=rev+1 WHERE id=? AND rev=?",(row[0],pid,p.expected_revision))
        if cur.rowcount!=1: raise HTTPException(409,"Revision conflict; reload")
        c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,p.expected_revision+1,row[0]))
        audit(c,"spec.restored",pid,{"source":p.source_revision,"revision":p.expected_revision+1})
    return project(pid)
@app.get("/api/projects/{pid}/runs")
def runs(pid:str):
    project(pid)
    with db() as c: ids=[r[0] for r in c.execute("SELECT id FROM runs WHERE project_id=? ORDER BY rowid DESC LIMIT 50",(pid,))]
    return [run(i) for i in ids]
def worker(rid,cfg):
    try:
        update(rid,state="running")
        m=train(DATA/rid,cfg,lambda item:update(rid,progress=json.dumps(item)),STOP.is_set)
        predict(DATA/rid,"invoice refund") # independently reload before success
        update(rid,state="succeeded",metrics=json.dumps(m))
    except InterruptedError: update(rid,state="cancelled")
    except Exception as e: update(rid,state="failed",error=type(e).__name__+": "+str(e)[:250])
    finally:
        with LOCK: ACTIVE["id"]=None
@app.post("/api/projects/{pid}/runs",status_code=202)
def launch(pid:str,p:Launch):
    with LOCK:
        with db() as c:
            prior=c.execute("SELECT id,project_id,rev FROM runs WHERE request_key=?",(p.request_key,)).fetchone()
            if prior:
                if prior["project_id"]!=pid or prior["rev"]!=p.expected_revision: raise HTTPException(409,"Idempotency conflict")
                return run(prior["id"])
            if ACTIVE["id"]: raise HTTPException(429,"One local run at a time")
            c.execute("BEGIN IMMEDIATE")
            pr=c.execute("SELECT * FROM projects WHERE id=?",(pid,)).fetchone()
            if not pr: raise HTTPException(404,"Project not found")
            if pr["rev"]!=p.expected_revision: raise HTTPException(409,"Revision conflict")
            if c.execute("SELECT COUNT(*) FROM runs").fetchone()[0]>=100: raise HTTPException(429,"Local alpha run cap reached")
            rid=str(uuid.uuid4()); cfg=json.loads(pr["config"])
            c.execute("INSERT INTO runs(id,project_id,rev,state,config,request_key) VALUES(?,?,?,?,?,?)",(rid,pid,pr["rev"],"queued",pr["config"],p.request_key))
            audit(c,"run.queued",rid,{"revision":pr["rev"]})
        STOP.clear(); ACTIVE["id"]=rid
        threading.Thread(target=worker,args=(rid,cfg),daemon=True).start()
        return run(rid)
@app.post("/api/runs/{rid}/cancel")
def cancel(rid:str):
    r=run(rid)
    with LOCK:
        if ACTIVE["id"]==rid and r["state"] in ("running","queued","cancel_requested"): STOP.set()
    return {"requested":STOP.is_set() and ACTIVE["id"]==rid,"state":run(rid)["state"]}
@app.post("/api/runs/{rid}/predict")
def inference(rid:str,p:Input):
    if run(rid)["state"]!="succeeded": raise HTTPException(409,"No verified model")
    return predict(DATA/rid,p.text)
@app.get("/api/runs/{rid}/export")
def export(rid:str):
    if run(rid)["state"]!="succeeded": raise HTTPException(409,"No verified model")
    out=DATA/rid; dest=out/"release.zip"
    with LOCK:
        if not dest.exists():
            temp=out/"release.tmp"
            with zipfile.ZipFile(temp,"w",zipfile.ZIP_DEFLATED) as z:
                for f in ("config.json","vocab.json","labels.json","metrics.json","manifest.json","model.safetensors"): z.write(out/f,f)
                z.write(ROOT/"modelbuilder"/"engine.py","engine.py")
                z.writestr("README.txt","Install torch and safetensors. Import engine.predict; call predict('.', 'invoice refund'). Synthetic smoke model only.")
            temp.replace(dest)
    return FileResponse(dest,filename="model-"+rid[:8]+".zip")
