"""Opt-in Kaggle submission pilot for the synthetic classifier only."""
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from fastapi import HTTPException
from .integrations import read_secret
from .notebooks import build_notebook

OWNER = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,49}$")
ACCELERATORS = {"cpu", "NvidiaTeslaT4"}
def validate(p, revision, owner, accelerator):
    if p["status"]!="active" or p["rev"]!=revision:
        raise HTTPException(409,"Review the current active revision")
    if p["config"].get("method","scratch")!="scratch" or p["config"].get("dataset_id"):
        raise HTTPException(422,"Kaggle pilot supports only the built-in synthetic classifier; use manual notebook export for private datasets")
    if not OWNER.fullmatch(owner) or accelerator not in ACCELERATORS:
        raise HTTPException(422,"Invalid Kaggle account or accelerator")

def bundle(p, revision, owner, accelerator, root, slug=None):
    validate(p,revision,owner,accelerator)
    slug=slug or "tensoraft-"+uuid.uuid4().hex[:20]
    ref=owner+"/"+slug
    meta={"id":ref,"title":"Tensoraft "+slug,"code_file":"training.ipynb","language":"python","kernel_type":"notebook",
          "is_private":"true","enable_gpu":"true" if accelerator!="cpu" else "false","enable_internet":"false",
          "dataset_sources":[],"competition_sources":[],"kernel_sources":[]}
    nb=build_notebook(p["config"],revision,None,root/"modelbuilder")
    return ref,{"kernel-metadata.json":json.dumps(meta,indent=2),"training.ipynb":json.dumps(nb,ensure_ascii=False)}

def package(p,revision,owner,accelerator,root):
    ref,files=bundle(p,revision,owner,accelerator,root)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
        for name,text in files.items(): z.writestr(name,text)
    return out.getvalue()

def connection():
    try: key=read_secret("kaggle") or os.getenv("KAGGLE_API_TOKEN")
    except Exception: key=os.getenv("KAGGLE_API_TOKEN")
    cli=shutil.which("kaggle")
    if not cli or not key:
        raise HTTPException(409,"Install the official Kaggle CLI and configure a Kaggle API token in Settings")
    # Do not pass other provider credentials to the CLI.
    env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA","HOMEDRIVE","HOMEPATH","HOME","LANG"}}
    env["KAGGLE_API_TOKEN"]=key
    return cli,env

def ledger(data):
    con=sqlite3.connect(data/"kaggle-jobs.db",timeout=5)
    con.row_factory=sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, revision INTEGER NOT NULL, request_key TEXT UNIQUE NOT NULL, ref TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL, accelerator TEXT NOT NULL)")
    return con

def get_job(data,job):
    with ledger(data) as c:
        row=c.execute("SELECT * FROM jobs WHERE id=?",(job,)).fetchone()
    if not row: raise HTTPException(404,"Remote job not found")
    d=dict(row);d.pop("request_key");return d

def set_state(data,job,state):
    with ledger(data) as c:c.execute("UPDATE jobs SET state=? WHERE id=?",(state,job))

def submit(p,revision,owner,accelerator,key,root,data):
    validate(p,revision,owner,accelerator)
    cli,env=connection()
    job=uuid.uuid4().hex
    ref,files=bundle(p,revision,owner,accelerator,root,slug="tensoraft-"+job[:20])
    with ledger(data) as c:
        c.execute("BEGIN IMMEDIATE")
        old=c.execute("SELECT * FROM jobs WHERE request_key=?",(key,)).fetchone()
        if old:
            if old["project_id"]!=p["id"] or old["revision"]!=revision or old["accelerator"]!=accelerator or old["ref"].split("/")[0]!=owner:
                raise HTTPException(409,"Request key conflict")
            return get_job(data,old["id"])
        if c.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('submitting','submitted','running','queued','unknown')").fetchone()[0]>=2:
            raise HTTPException(429,"Resolve existing remote jobs before launching more")
        c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)",(job,p["id"],revision,key,ref,"submitting",time.time(),accelerator))
    try:
        with tempfile.TemporaryDirectory(prefix="tensoraft-kaggle-") as temp:
            for name,text in files.items(): (Path(temp)/name).write_text(text,encoding="utf-8")
            args=[cli,"kernels","push","-p",temp,"-t","3600"]
            if accelerator!="cpu":args.extend(["--accelerator",accelerator])
            r=subprocess.run(args,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=90,check=False,shell=False)
            # A timeout or ambiguous failure must never trigger an automatic retry.
            set_state(data,job,"submitted" if r.returncode==0 else "unknown")
    except Exception:
        set_state(data,job,"unknown")
    return get_job(data,job)

def refresh(data,job):
    item=get_job(data,job)
    cli,env=connection()
    try:
        r=subprocess.run([cli,"kernels","status",item["ref"]],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30,check=False,shell=False)
        text=r.stdout.decode("utf-8","replace")[:8192].lower()
        if r.returncode==0:
            # Match a complete trailing status token, not incidental words in the output.
            m=re.search(r"(?:status[\s.:='\"]+|kernels?\s+)(complete|completed|running|queued|error|failed|cancelled|canceled)\W*$",text)
            if m:
                state={"complete":"completed","error":"failed","canceled":"cancelled"}.get(m[1],m[1])
                set_state(data,job,state)
    except Exception:
        pass
    return get_job(data,job)

def list_jobs(data,pid):
    with ledger(data) as c:
        rows=c.execute("SELECT id,project_id,revision,ref,state,created,accelerator FROM jobs WHERE project_id=? ORDER BY created DESC LIMIT 30",(pid,)).fetchall()
    return [dict(r) for r in rows]
