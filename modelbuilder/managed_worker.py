"""Explicit, user-owned CPU worker for a single authenticated Tensoraft cloud run."""
import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
CLOUD="https://fw6165yie9.execute-api.us-east-1.amazonaws.com"
SOURCES=("engine.py","encoder_spec.py","datasets.py")
MAX_ARCHIVE=2_000_000

def digest(raw):return hashlib.sha256(raw).hexdigest()

def build_result(plan,dataset_path,output):
    """Run trusted local CPU training, never eval cloud-provided source."""
    from .encoder_spec import canonical_encoder
    from .datasets import prepare
    from . import engine
    import torch
    import importlib.metadata as md
    sources={n:(ROOT/n).read_bytes().replace(b"\r\n",b"\n") for n in SOURCES}
    hashes={n:digest(v) for n,v in sources.items()}
    if hashes!=plan["source_sha256"]:raise ValueError("source_mismatch")
    cfg=canonical_encoder(plan["config"])
    dataset=None
    expected=plan.get("dataset_digest")
    if expected:
        if dataset_path is None or dataset_path.stat().st_size>1_000_000:raise ValueError("dataset_mismatch")
        dataset,_,actual=prepare(dataset_path.read_text(encoding="utf-8-sig"))
        if actual!=expected:raise ValueError("dataset_mismatch")
    out=output/"model"
    def progress(item):
        report={"epoch":int(item["epoch"]),"loss_milli":round(item["loss"]*1000),"accuracy_bps":round(item["validation"]["accuracy"]*10000)}
        temp=output/"progress.tmp"
        temp.write_text(json.dumps(report),encoding="utf-8");temp.replace(output/"progress.json")
        print(json.dumps(item),flush=True)
    metrics=engine.train(out,cfg,dataset=dataset,device="cpu",progress=progress)
    if metrics["initial_hash"]==metrics["trained_hash"]:raise ValueError("training_failed")
    engine.predict(out,"test input")
    manifest=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
    provenance={"schema_version":1,"trust":"user_runner_reported","revision":1,"config":cfg,
        "dataset_digest":expected,"source_sha256":hashes,"device":"cpu","python":sys.version.split()[0],
        "torch":torch.__version__,"dependencies":{"safetensors":md.version("safetensors")},
        "cloud_project_id":str(uuid.UUID(plan["project_id"])),"cloud_run_id":str(uuid.UUID(plan["id"])),
        "cloud_project_revision":int(plan["project_revision"])}
    path=output/"result.zip"
    with zipfile.ZipFile(path,"x",zipfile.ZIP_DEFLATED) as z:
        for name,sha in manifest["sha256"].items():
            if Path(name).name!=name or digest((out/name).read_bytes())!=sha:raise ValueError("training_failed")
            z.write(out/name,name)
        z.write(out/"manifest.json","manifest.json")
        z.writestr("notebook-provenance.json",json.dumps(provenance))
        for name,raw in sources.items():z.writestr("training-source/"+name,raw)
        for name in ("engine.py","encoder_spec.py"):z.writestr(name,sources[name])
        z.writestr("requirements-ml.txt","safetensors\n")
    if path.stat().st_size>MAX_ARCHIVE:raise ValueError("training_failed")
    return path

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class API:
    def __init__(self,access_token,project,run):
        self.access=access_token
        self.path=f"/api/projects/{uuid.UUID(project)}/runs/{uuid.UUID(run)}"
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def request(self,path,body,kind="application/json",method="POST"):
        raw=json.dumps(body,separators=(",",":")).encode() if kind=="application/json" else body
        request=urllib.request.Request(CLOUD+self.path+path,data=raw,method=method,headers={"Authorization":"Bearer "+self.access,"Content-Type":kind})
        try:
            with self.opener.open(request,timeout=12) as response:
                result=response.read(100001)
                if len(result)>100000:raise RuntimeError("Response exceeds limit")
                return json.loads(result)
        except urllib.error.HTTPError as e:raise RuntimeError("Cloud request rejected: HTTP "+str(e.code)) from None
    def action(self,action,**kwargs):return self.request("/worker",{"action":action,**kwargs})
    def upload(self,path):return self.request("/artifact",path.read_bytes(),"application/zip","PUT")

def stop(process):
    if process.poll() is None:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=10)

def run_worker(api,output,dataset=None):
    # A new output directory prevents accidental overwrite of previous evidence.
    output.mkdir(parents=True,exist_ok=False)
    token=secrets.token_hex(32)
    try:plan=api.action("claim",token=token)
    except (OSError,TimeoutError):
        plan=api.action("claim",token=token)
    lease={"token":token,"epoch":plan["worker_epoch"]}
    (output/"plan.json").write_text(json.dumps(plan),encoding="utf-8")
    # Only nonsecret config and source hashes enter the child.
    env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA","HOME","LANG","HOMEDRIVE","HOMEPATH","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS"}}
    cmd=[sys.executable,"-E","-s","-m","modelbuilder.managed_worker","--child",str(output)]
    if dataset:cmd+=["--dataset",str(dataset.resolve())]
    process=None
    def heartbeat():
        extra={}
        try:
            path=output/"progress.json"
            if path.stat().st_size<=512:extra["progress"]=json.loads(path.read_text(encoding="utf-8"))
        except (OSError,ValueError):pass
        return api.action("heartbeat",**lease,**extra)["state"]
    try:
        with (output/"training.log").open("wb") as log:
            process=subprocess.Popen(cmd,cwd=ROOT.parent,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
            started=time.monotonic();next_heartbeat=started
            while process.poll() is None:
                now=time.monotonic()
                if now-started>=840:
                    stop(process);api.action("fail",**lease,reason="deadline");return "deadline"
                if now>=next_heartbeat:
                    state=heartbeat()
                    if state=="worker_cancel_requested":
                        stop(process);api.action("ack_cancel",**lease);return "cancelled"
                    next_heartbeat=now+15
                time.sleep(.5)
        # Observe cancellation once more after the child exits, before publication.
        state=heartbeat()
        if state=="worker_cancel_requested":
            api.action("ack_cancel",**lease);return "cancelled"
        if process.returncode!=0:
            api.action("fail",**lease,reason="training_failed");return "failed"
        path=output/"result.zip";sha=digest(path.read_bytes())
        try:api.action("finish",**lease,artifact_sha256=sha)
        except (RuntimeError,OSError):
            status=api.action("status")
            if status["state"]!="worker_result_ready" or status.get("worker_result_sha256")!=sha:raise
        return api.upload(path)["state"]
    finally:
        if process is not None:stop(process)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project");p.add_argument("--run");p.add_argument("--output",type=Path)
    p.add_argument("--dataset",type=Path);p.add_argument("--child",type=Path,help=argparse.SUPPRESS)
    args=p.parse_args()
    if args.child:
        try:build_result(json.loads((args.child/"plan.json").read_text(encoding="utf-8")),args.dataset,args.child)
        except Exception:
            print("Training failed; inspect configuration and dependencies.",file=sys.stderr);return 1
        return 0
    if not (args.project and args.run and args.output):p.error("--project, --run and --output are required")
    if args.dataset and not args.dataset.is_file():p.error("Dataset file not found")
    try:
        from .worker_auth import sign_in
        access=sign_in()
        result=run_worker(API(access,args.project,args.run),args.output.resolve(),args.dataset)
        print("Worker state:",result)
        return 0 if result in ("artifact_received_unverified","cancelled") else 1
    except Exception:
        print("Worker stopped; local evidence retained. Check cloud status before retrying.",file=sys.stderr);return 1

if __name__=="__main__":raise SystemExit(main())
