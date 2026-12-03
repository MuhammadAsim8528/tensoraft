"""Explicitly approved, bounded AI advisory calls. Never executes model output."""
import json
import os
import re
import threading
import time
import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal
from .integrations import PROVIDERS, read_secret, require_origin

router = APIRouter(prefix="/api/assistant")
ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "deepseek": "https://api.deepseek.com/chat/completions",
    "moonshot": "https://api.moonshot.ai/v1/chat/completions",
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "xai": "https://api.x.ai/v1/chat/completions",
    "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
}
SYSTEM = ("You are Tensoraft's model-development advisor. Clarify the task, dataset, "
          "privacy, evaluation and compute constraints before recommending a design. "
          "Be explicit about assumptions and unsupported capabilities. Never claim a job "
          "was executed, a model trained or a resource provisioned. Return advice only. "
          "Do not ask for API keys or secrets. The application requires separate human "
          "review and validated configuration before any operation.")
LOCK = threading.Lock()
LAST = 0.0
BUSY = False
MAX_BODY = 2_000_000

class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1,max_length=8000)

class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    model: str = Field(min_length=1,max_length=160,pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/\-]*$")
    messages: list[Message] = Field(min_length=1,max_length=20)
    max_output_tokens: int = Field(default=1024,ge=128,le=2048)
    consent: Literal[True]

@router.get("/providers")
def providers():
    rows = []
    for provider in ENDPOINTS:
        label, env = PROVIDERS[provider]
        try:
            configured = bool(read_secret(provider) or os.getenv(env))
        except Exception:
            configured = bool(os.getenv(env))
        rows.append({"id":provider,"name":label,"configured":configured})
    return rows

@router.post("/ask")
def ask(p: Ask, request: Request):
    global LAST, BUSY
    require_origin(request)
    if p.provider not in ENDPOINTS:
        raise HTTPException(404,"Unsupported inference provider")
    if p.messages[-1].role != "user" or sum(len(m.content) for m in p.messages)>24000:
        raise HTTPException(422,"Conversation exceeds limits or does not end in a user message")
    try:
        key = read_secret(p.provider) or os.getenv(PROVIDERS[p.provider][1])
    except Exception:
        key = os.getenv(PROVIDERS[p.provider][1])
    if not key:
        raise HTTPException(409,"Configure a provider credential in Settings")
    with LOCK:
        now = time.monotonic()
        if BUSY or (LAST and now-LAST<3):
            raise HTTPException(429,"One advisory request at a time; retry shortly")
        LAST, BUSY = now, True
    try:
        messages = [m.model_dump() for m in p.messages]
        headers = {"Authorization":"Bearer "+key}
        if p.provider == "anthropic":
            headers = {"x-api-key":key,"anthropic-version":"2023-06-01"}
            body = {"model":p.model,"system":SYSTEM,"messages":messages,"max_tokens":p.max_output_tokens}
        else:
            cap = "max_completion_tokens" if p.provider=="openai" else "max_tokens"
            body = {"model":p.model,"messages":[{"role":"system","content":SYSTEM}]+messages,cap:p.max_output_tokens,"stream":False}
            if p.provider=="openai":
                body["store"]=False
        with httpx.Client(timeout=httpx.Timeout(60,connect=10),follow_redirects=False,trust_env=False) as http:
            with http.stream("POST",ENDPOINTS[p.provider],headers=headers,json=body) as response:
                code=response.status_code
                if code in (401,403):
                    raise HTTPException(401,"Provider rejected key or model permission")
                if code==429:
                    raise HTTPException(429,"Provider rate limit or quota")
                if not 200<=code<300:
                    raise HTTPException(502,"Provider rejected request; verify model ID and compatibility")
                raw=bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw)>MAX_BODY:
                        raise HTTPException(502,"Provider response too large")
        data=json.loads(raw)
        if p.provider=="anthropic":
            answer="\n".join(x["text"] for x in data["content"] if x.get("type")=="text")
        else:
            answer=data["choices"][0]["message"]["content"]
        if not isinstance(answer,str) or not answer.strip() or len(answer)>64000:
            raise HTTPException(502,"Provider did not return a bounded text answer")
        usage=data.get("usage") or {}
        counts={k:v for k,v in usage.items() if k in ("prompt_tokens","completion_tokens","total_tokens","input_tokens","output_tokens") and type(v) is int and v>=0}
        return {"answer":answer,"provider":p.provider,"model":p.model,"usage":counts,"advisory_only":True}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502,"Provider connection or response failed")
    finally:
        with LOCK:
            BUSY=False
