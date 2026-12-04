"""Loopback-only alpha. SQLite is a local development adapter, not production multi-tenancy."""
import json, sqlite3, threading, uuid, zipfile, time, tempfile, shutil, re
from starlette.concurrency import run_in_threadpool
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from .project_lifecycle import migrate,require_active,router as project_router
from .notebooks import build_notebook
from .compute import capabilities
from .integrations import router as integrations_router
from .assistant import router as assistant_router
from .colab import router as colab_router
from .local_config import LOCAL_HOSTS, LOCAL_ORIGINS
from .local_queue import LocalQueue,OwnerLock,QUEUE_LIMIT,PENDING,PENDING_MARKS
from pydantic import BaseModel, Field
from typing import Literal
from .engine import train, predict
from .families import Method,DecoderOptions,family,catalog,canonical_config,preserve_options,preview
from .corpus import prepare_corpus
from .datasets import prepare
from .result_import import MAX_ARCHIVE,reevaluate
import csv, hashlib
ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/"local-data"; DATA.mkdir(exist_ok=True)
DB=DATA/"state.db"
LOCK=threading.Lock(); IMPORT_LOCK=threading.Lock(); STARTED=time.monotonic()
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
app.include_router(integrations_router)
app.include_router(assistant_router)
app.include_router(colab_router)
@app.middleware("http")
async def local_only(request:Request,call_next):
    host=request.headers.get("host","")
    origin=request.headers.get("origin")
    if host not in LOCAL_HOSTS or (origin and origin not in LOCAL_ORIGINS):
        return JSONResponse({"detail":"Local origin only"},status_code=403)
    try:
        limit=MAX_ARCHIVE if request.method=="POST" and re.fullmatch(r"/api/projects/[^/]+/results/import",request.url.path) else 2_200_000
        length=int(request.headers.get("content-length","0"))
        if length<0:return JSONResponse({"detail":"Invalid content length"},status_code=400)
        if length>limit:return JSONResponse({"detail":"Request too large"},status_code=413)
    except ValueError: return JSONResponse({"detail":"Invalid content length"},status_code=400)
    return await call_next(request)
class Config(BaseModel):
    width:int=32; heads:int=4; layers:int=1; epochs:int=8
    method:Method="scratch"
    decoder:DecoderOptions|None=None
    encoder:dict|None=None
    bert:dict|None=None
class Create(BaseModel):
    title:str=Field(min_length=1,max_length=100)
    objective:str=Field(default="",max_length=2000)
    config:Config=Field(default_factory=Config)
class Patch(Config):
    expected_revision:int=Field(ge=1)
    detach_dataset:bool=False
class Launch(BaseModel):
    expected_revision:int=Field(ge=1)
    request_key:str=Field(min_length=8,max_length=100)
class Input(BaseModel):
    text:str=Field(min_length=1,max_length=2000)
    max_new_tokens:int=Field(default=16,ge=1,le=32)
    temperature:float=Field(default=0.,ge=0,le=2)
    seed:int=Field(default=42,ge=0,le=2147483647)
def audit(c,kind,entity,detail):
    c.execute("INSERT INTO audit(kind,entity,detail) VALUES(?,?,?)",(kind,entity,json.dumps(detail)))
class DatasetUpload(BaseModel):
    expected_revision:int=Field(ge=1)
    csv_text:str|None=Field(default=None,min_length=1,max_length=1_000_000)
    text_corpus:str|None=Field(default=None,min_length=1,max_length=32768)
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
    types={"mark.svg":"image/svg+xml","workbench.css":"text/css","workbench.js":"application/javascript","ui.js":"application/javascript","settings.js":"application/javascript","integration_settings.js":"application/javascript","studio.js":"application/javascript","preferences.js":"application/javascript","kaggle.js":"application/javascript","colab.js":"application/javascript","model_views.js":"application/javascript","layout.js":"application/javascript"}
    if name not in types: raise HTTPException(404,"Asset not found")
    return FileResponse(ROOT/"web"/name,media_type=types[name],headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
@app.get("/api/projects")
def list_projects(status:Literal["active","archived","trashed"]="active"):
    with db() as c: ids=[r[0] for r in c.execute("SELECT id FROM projects WHERE status=? ORDER BY rowid DESC LIMIT 100",(status,))]
    return [project(i) for i in ids]
@app.get("/api/model-families")
def model_families():
    return catalog()
@app.post("/api/design/preview")
def design_preview(p:Config):
    try: return preview(p.model_dump(exclude_none=True))
    except ValueError as e: raise HTTPException(422,str(e))
@app.post("/api/projects",status_code=201)
def create(p:Create):
    try: spec=canonical_config(p.config.model_dump(exclude_none=True))
    except ValueError as e: raise HTTPException(422,str(e))
    pid=str(uuid.uuid4()); cfg=json.dumps(spec)
    with db() as c:
        if not p.title.strip(): raise HTTPException(422,"Project name is required")
        c.execute("INSERT INTO projects(id,title,objective,rev,config) VALUES(?,?,?,?,?)",(pid,p.title.strip(),p.objective,1,cfg))
        c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,1,cfg))
        audit(c,"project.created",pid,{"revision":1})
    return project(pid)
@app.put("/api/projects/{pid}/spec")
def patch(pid:str,p:Patch):
    raw=p.model_dump(exclude={"expected_revision","detach_dataset"},exclude_none=True)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        require_active(c,pid)
        row=c.execute("SELECT config FROM projects WHERE id=? AND rev=?",(pid,p.expected_revision)).fetchone()
        if not row: raise HTTPException(409,"Revision conflict; reload")
        prev=json.loads(row[0])
        try: cfg=preserve_options(raw,prev)
        except ValueError as e: raise HTTPException(422,str(e))
        if "dataset_id" in prev and not p.detach_dataset:
            if family(prev)["dataset_format"]!=family(cfg)["dataset_format"]:
                raise HTTPException(409,"Switching task requires detaching the incompatible dataset; its historical version is preserved")
            cfg["dataset_id"]=prev["dataset_id"]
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
    return {"id":did,"digest":row["digest"],"format":"classification",**json.loads(row["metadata"])}
@app.get("/api/projects/{pid}/dataset")
def dataset_info(pid:str):
    p=project(pid); did=p["config"].get("dataset_id")
    if did: return get_dataset(pid,did)
    spec=family(p["config"])
    if spec["requires_dataset"]: return {"mode":"missing","format":spec["dataset_format"],"counts":[0,0,0]}
    return {"mode":"synthetic","format":"classification","labels":["billing","shipping","account","technical"],"counts":[400,100,100]}
@app.post("/api/projects/{pid}/dataset",status_code=201)
def upload_dataset(pid:str,p:DatasetUpload):
    if (p.csv_text is None)==(p.text_corpus is None): raise HTTPException(422,"Supply exactly one dataset format")
    fmt="corpus" if p.text_corpus is not None else "classification"
    try: data,raw,digest=prepare_corpus(p.text_corpus) if fmt=="corpus" else prepare(p.csv_text)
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
            cfg=json.loads(row[0])
            if family(cfg)["dataset_format"]!=fmt: raise HTTPException(422,"Dataset format does not match this model task")
            target.write_bytes(raw)
            meta={"mode":"uploaded","format":fmt,"counts":data["counts"],"duplicates_removed":data["duplicates_removed"]}
            if fmt=="classification": meta["labels"]=data["labels"]
            else: meta["utf8_bytes"]=data["utf8_bytes"]
            c.execute("INSERT INTO datasets VALUES(?,?,?,?)",(did,pid,digest,json.dumps(meta)))
            cfg["dataset_id"]=did
            c.execute("UPDATE projects SET config=?,rev=rev+1 WHERE id=? AND rev=?",(json.dumps(cfg),pid,p.expected_revision))
            c.execute("INSERT INTO revisions VALUES(?,?,?)",(pid,p.expected_revision+1,json.dumps(cfg)))
            audit(c,"dataset.imported",did,{"revision":p.expected_revision+1,"digest":digest})
    except Exception:
        target.unlink(missing_ok=True); raise
    return {"project":project(pid),"dataset":get_dataset(pid,did)}
def import_result(pid,revision,blob,queue):
    key="import:"+hashlib.sha256((pid+":"+str(revision)+":").encode()+blob).hexdigest()
    with LOCK:
        with db() as c:
            require_active(c,pid)
            p=c.execute("SELECT rev,config FROM projects WHERE id=?",(pid,)).fetchone()
            if p["rev"]!=revision:raise HTTPException(409,"Review the current active project revision")
            prior=c.execute("SELECT id FROM runs WHERE request_key=?",(key,)).fetchone()
            if prior:return run(prior["id"])
            if queue.active or c.execute("SELECT 1 FROM runs WHERE state IN ('queued','running','cancel_requested') LIMIT 1").fetchone():raise HTTPException(409,"Wait for local training to finish before validating a result")
            if queue.closed:raise HTTPException(503,"Local queue unavailable; restart")
            if c.execute("SELECT COUNT(*) FROM runs").fetchone()[0]>=100:raise HTTPException(429,"Local alpha run cap reached")
        if shutil.disk_usage(DATA).free<128_000_000:raise HTTPException(507,"Insufficient free disk for result verification")
        cfg=json.loads(p["config"]);digest=None;dataset=None
        if cfg.get("dataset_id"):
            info=get_dataset(pid,cfg["dataset_id"]);digest=info["digest"]
            raw=(DATA/"datasets"/(info["id"]+".json")).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=digest:raise HTTPException(409,"Local dataset integrity mismatch")
            dataset=json.loads(raw)
        elif family(cfg)["requires_dataset"]:raise HTTPException(422,"Import a compatible dataset first")
        rid=str(uuid.uuid4());dest=DATA/rid;moved=False
        with tempfile.TemporaryDirectory(prefix="result-import-",dir=DATA) as tmp:
            stage=Path(tmp)/"model"
            try:metrics=reevaluate(blob,stage,cfg,revision,digest,dataset,DATA/"hf-cache")
            except Exception as exc:
                # No untrusted archive content or filesystem paths returned to the browser.
                if type(exc) is ValueError and str(exc) in ("Notebook does not match the selected revision and dataset","Artifact checksum mismatch","Tokenizer differs from local training split or library version","Pinned BERT checkpoint must already be cached locally","Vocabulary differs from local training split","Encoder config or labels mismatch","BERT vocabulary mismatch"):
                    raise HTTPException(422,str(exc)) from None
                raise HTTPException(422,"Result archive rejected: invalid bundle, weights, source checksum, or incompatible model") from None
            try:
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    require_active(c,pid)
                    current=c.execute("SELECT rev FROM projects WHERE id=?",(pid,)).fetchone()
                    if current["rev"]!=revision:raise HTTPException(409,"Project changed during verification; review again")
                    stage.rename(dest);moved=True
                    c.execute("INSERT INTO runs(id,project_id,rev,state,config,metrics,request_key) VALUES(?,?,?,?,?,?,?)",(rid,pid,revision,"succeeded",json.dumps(cfg),json.dumps(metrics,allow_nan=False),key))
                    audit(c,"run.imported",rid,{"revision":revision,"trust":"user_runner_reported","evaluation":"local_recomputed"})
            except Exception:
                if moved:shutil.rmtree(dest)
                raise
        return run(rid)

@app.post("/api/projects/{pid}/results/import",status_code=201)
async def receive_result(pid:str,revision:int,request:Request):
    if request.headers.get("content-type","").split(";")[0].strip().lower()!="application/zip":raise HTTPException(415,"Upload a Tensoraft notebook ZIP")
    if revision<1:raise HTTPException(422,"Invalid revision")
    if not IMPORT_LOCK.acquire(blocking=False):raise HTTPException(409,"Another result import is in progress")
    try:
        body=bytearray()
        async for chunk in request.stream():
            if len(body)+len(chunk)>MAX_ARCHIVE:raise HTTPException(413,"Result ZIP exceeds 24 MB")
            body.extend(chunk)
        return await run_in_threadpool(import_result,pid,revision,bytes(body),request.app.state.queue)
    finally:IMPORT_LOCK.release()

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
    if cfg.get("method")=="scratch_lm":
        from .language_model import train_lm,generate_lm
        m=train_lm(DATA/rid,cfg,dataset,progress,cancel)
        if cancel(): raise InterruptedError("Cancellation requested")
        generate_lm(DATA/rid,"test input",max_new_tokens=2)
    elif cfg.get("method")=="pretrained_bert":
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
                spec=family(cfg)
                if spec["requires_dataset"] and not cfg.get("dataset_id"): raise HTTPException(422,"Upload a compatible dataset before training")
                if not next(x for x in catalog() if x["id"]==cfg.get("method","scratch"))["dependencies_present"]: raise HTTPException(503,"Required optional ML dependencies are missing")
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
    r=run(rid)
    if r["state"]!="succeeded": raise HTTPException(409,"No verified model")
    if r["config"].get("method")=="scratch_lm":
        from .language_model import generate_lm
        try: return generate_lm(DATA/rid,p.text,p.max_new_tokens,p.temperature,p.seed)
        except ValueError as e: raise HTTPException(422,str(e))
    if r["config"].get("method")=="pretrained_bert":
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
                method=run(rid)["config"].get("method")
                if method=="scratch_lm":
                    from .language_model import verified_model
                    _,_,entries=verified_model(out)
                    for f in (*entries,"manifest.json"): z.write(out/f,f)
                    z.write(ROOT/"requirements-pretrained.txt","requirements-ml.txt")
                    z.writestr("README.txt","Tensoraft scratch causal decoder. Install torch and requirements-ml.txt. Load GPT2LMHeadModel.from_pretrained('.', local_files_only=True, use_safetensors=True) and tokenizers.Tokenizer.from_file('tokenizer.json'). Special tokens: PAD=0, BOS=1, EOS=2. Context length and activation are defined in config.json. Encode with add_special_tokens=False. See recipe.json and metrics.json. This is a small text completion model, not an instruction-tuned assistant. No raw training corpus included.")
                elif method=="pretrained_bert":
                    from .pretrained import predict_pretrained
                    predict_pretrained(out,"test input")
                    manifest=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
                    for f in (*manifest["sha256"],"manifest.json"): z.write(out/f,f)
                    z.writestr("README.txt","Tensoraft BERT-Tiny selective fine-tune. See LICENSE.txt and provenance.json. Install torch and transformers. Load this directory using AutoModelForSequenceClassification and AutoTokenizer with local_files_only=True, trust_remote_code=False, use_safetensors=True for the model. Match the tokenizer maximum length to metrics.json bert.sequence_length (64 for legacy exports). Labels in labels.json. No training dataset included.")
                else:
                    for f in ("config.json","vocab.json","labels.json","metrics.json","manifest.json","model.safetensors"): z.write(out/f,f)
                    z.write(ROOT/"modelbuilder"/"engine.py","engine.py")
                    z.write(ROOT/"modelbuilder"/"encoder_spec.py","encoder_spec.py")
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

# The private Kaggle research pilot never uploads private project datasets.
from . import kaggle_runner
from .integrations import require_origin

class KaggleSubmit(BaseModel):
    revision:int=Field(ge=1)
    owner:str=Field(min_length=1,max_length=50)
    accelerator:Literal["cpu","NvidiaTeslaT4"]="cpu"
    request_key:str=Field(min_length=8,max_length=100)
    consent:Literal[True]

@app.get("/api/projects/{pid}/kaggle/bundle")
def kaggle_bundle(pid:str,revision:int,owner:str,accelerator:Literal["cpu","NvidiaTeslaT4"]="cpu"):
    content=kaggle_runner.package(project(pid),revision,owner,accelerator,ROOT)
    return Response(content,media_type="application/zip",headers={"Content-Disposition":"attachment; filename=tensoraft-kaggle.zip","Cache-Control":"no-store"})

@app.get("/api/projects/{pid}/kaggle/jobs")
def kaggle_jobs(pid:str):
    project(pid)
    return kaggle_runner.list_jobs(DATA,pid)

@app.post("/api/projects/{pid}/kaggle/jobs",status_code=202)
def kaggle_submit(pid:str,p:KaggleSubmit,request:Request):
    require_origin(request)
    return kaggle_runner.submit(project(pid),p.revision,p.owner,p.accelerator,p.request_key,ROOT,DATA)

@app.post("/api/projects/{pid}/kaggle/jobs/{job}/refresh")
def kaggle_refresh(pid:str,job:str,request:Request):
    require_origin(request)
    project(pid)
    if kaggle_runner.get_job(DATA,job)["project_id"]!=pid:
        raise HTTPException(404,"Remote job not found")
    return kaggle_runner.refresh(DATA,job)
