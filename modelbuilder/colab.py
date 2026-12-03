"""Read-only Colab API integration. No runtime credentials leave the server."""
import json
import time
import httpx
from fastapi import APIRouter, HTTPException, Request
from . import integrations as i

router=APIRouter(prefix="/api/integrations/colab")
SCOPE="https://www.googleapis.com/auth/colaboratory.readonly"
BASE="https://colaboratory.googleapis.com/v1beta/"
def get_grant(request):
    with i.LOCK:
        i.purge()
        session=i.SESSIONS.get(request.cookies.get(i.SESSION_COOKIE,""))
        if not session:return None
        grant=session.get("colab")
        if not grant or grant["expires"]<=time.monotonic():return None
        return grant["token"]
def runtime_spec(raw):
    if not isinstance(raw,dict):return {}
    return {k:v for k,v in raw.items() if k in ("variant","accelerator","shape") and isinstance(v,str) and len(v)<=100}
def fetch(token,endpoint):
    try:
        with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as http:
            with http.stream("GET",BASE+endpoint,headers={"Authorization":"Bearer "+token}) as r:
                if r.status_code in (401,403):raise HTTPException(403,"Colab authorization or API access required")
                if r.status_code==429:raise HTTPException(429,"Colab API quota reached")
                if r.status_code!=200:raise HTTPException(502,"Colab request failed")
                raw=bytearray()
                for chunk in r.iter_bytes():
                    raw.extend(chunk)
                    if len(raw)>1_000_000:raise HTTPException(502,"Colab response exceeds limit")
        return json.loads(raw)
    except HTTPException:raise
    except Exception:raise HTTPException(502,"Colab connection failed")
@router.get("")
def status(request:Request):
    return {"authorized":bool(get_grant(request)),"scope":"read_only","execution":"not_connected"}
@router.get("/resources")
def resources(request:Request):
    token=get_grant(request)
    if not token:raise HTTPException(409,"Authorize read-only Colab access first")
    specs=fetch(token,"runtimespecs")
    runtimes=fetch(token,"runtimes")
    return {"specs":[{"key":runtime_spec(s.get("key")),"eligible":s.get("eligible") is True} for s in specs.get("runtimeSpecs",[])[:100] if isinstance(s,dict)],
        "runtimes":[{"name":r.get("name",""),"runtimeSpec":runtime_spec(r.get("runtimeSpec")),"version":r.get("version","")} for r in runtimes.get("runtimes",[])[:100] if isinstance(r,dict)],
        "execution":"not_connected"}
@router.post("/disconnect")
def disconnect(request:Request):
    i.require_origin(request)
    with i.LOCK:
        session=i.SESSIONS.get(request.cookies.get(i.SESSION_COOKIE,""))
        if session:session.pop("colab",None)
    return {"authorized":False}
