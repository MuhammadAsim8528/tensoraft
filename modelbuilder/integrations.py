"""Local-only credential settings and Google identity pilot. Never expose publicly."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode
import httpx
import keyring
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, SecretStr
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token

router = APIRouter(prefix="/api/integrations")
SERVICE = "Tensoraft.local.integrations"
PROVIDERS = {
    "openai": ("OpenAI", "OPENAI_API_KEY"),
    "anthropic": ("Anthropic", "ANTHROPIC_API_KEY"),
    "gemini": ("Google Gemini", "GEMINI_API_KEY"),
    "openrouter": ("OpenRouter", "OPENROUTER_API_KEY"),
    "groq": ("Groq", "GROQ_API_KEY"),
    "huggingface": ("Hugging Face", "HF_TOKEN"),
    "kaggle": ("Kaggle", "KAGGLE_API_TOKEN"),
    "nvidia": ("NVIDIA NIM", "NVIDIA_API_KEY"),
    "deepseek": ("DeepSeek", "DEEPSEEK_API_KEY"),
    "moonshot": ("Moonshot / Kimi", "MOONSHOT_API_KEY"),
    "mistral": ("Mistral", "MISTRAL_API_KEY"),
    "xai": ("xAI", "XAI_API_KEY"),
}
from .local_config import LOCAL_ORIGINS, HOST, BASE_URL
REDIRECT = BASE_URL + "/api/integrations/google/callback"
LOCK = threading.Lock()
PENDING = {}
SESSIONS = {}
STATE_COOKIE = "tf_google_state"
SESSION_COOKIE = "tf_google_session"

def vault():
    store = keyring.get_keyring()
    if store.__class__.__module__ != "keyring.backends.Windows":
        raise RuntimeError("Windows Credential Manager required for this local build")
    return store

def read_secret(name):
    return vault().get_password(SERVICE, name)

def write_secret(name, value):
    vault().set_password(SERVICE, name, value)

def config_file():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Tensoraft" / "google-client.json"

def google_config():
    p = config_file()
    if not p.is_file():
        return None
    cfg = json.loads(p.read_text(encoding="utf-8"))
    client_id = cfg["client_id"]
    if not isinstance(client_id, str) or not client_id.endswith(".apps.googleusercontent.com"):
        raise ValueError("Invalid Google client configuration")
    secret = read_secret("google-client-secret")
    if not secret:
        return None
    return client_id, secret

def require_origin(request):
    if request.headers.get("origin") not in LOCAL_ORIGINS:
        raise HTTPException(403, "Local same-origin request required")

def require_provider(provider):
    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown provider")

def purge():
    now = time.monotonic()
    for bucket in (PENDING, SESSIONS):
        for key in list(bucket):
            if bucket[key]["expires"] <= now:
                bucket.pop(key, None)

def identity(request):
    with LOCK:
        purge()
        row = SESSIONS.get(request.cookies.get(SESSION_COOKIE, ""))
        return row["identity"].copy() if row else None

class Credential(BaseModel):
    value: SecretStr

@router.get("")
def status(request: Request):
    result = []
    for provider, (label, env) in PROVIDERS.items():
        try:
            state = "stored_unverified" if read_secret(provider) else "environment_unverified" if os.getenv(env) else "not_configured"
        except Exception:
            state = "vault_unavailable"
        result.append({"id": provider, "name": label, "state": state})
    try:
        configured = bool(google_config())
    except Exception:
        configured = False
    return {"providers": result, "google": {"configured": configured, "identity": identity(request), "redirect_uri": REDIRECT},
            "scope": "local credential storage and identity only; not cloud authentication or inference"}

@router.post("/keys/{provider}")
def set_key(provider: str, payload: Credential, request: Request):
    require_origin(request)
    require_provider(provider)
    value = payload.value.get_secret_value()
    if not 8 <= len(value) <= 8192 or any(c.isspace() for c in value):
        raise HTTPException(422, "Invalid credential format")
    try:
        write_secret(provider, value)
    except Exception:
        raise HTTPException(503, "Credential vault unavailable")
    return {"state": "stored_unverified"}

@router.delete("/keys/{provider}")
def remove_key(provider: str, request: Request):
    require_origin(request)
    require_provider(provider)
    try:
        if read_secret(provider):
            vault().delete_password(SERVICE, provider)
    except Exception:
        raise HTTPException(503, "Credential vault unavailable")
    return {"state": "environment_unverified" if os.getenv(PROVIDERS[provider][1]) else "not_configured"}

@router.get("/google/start")
def google_start(request: Request, mode: Literal["identity","colab"]="identity"):
    try:
        cfg = google_config()
    except Exception:
        cfg = None
    if not cfg:
        raise HTTPException(503, "Google OAuth client not configured")
    # Use a single loopback hostname so the state cookie reaches the callback.
    if request.headers.get("host") != HOST:
        return RedirectResponse(BASE_URL + "/api/integrations/google/start?mode=" + mode, status_code=303)
    state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with LOCK:
        purge()
        if len(PENDING) >= 64:
            raise HTTPException(429, "Too many pending sign-ins")
        PENDING[state] = {"nonce": nonce, "verifier": verifier, "mode": mode, "expires": time.monotonic() + 600}
    query = urlencode({"client_id": cfg[0], "redirect_uri": REDIRECT, "response_type": "code",
                       "scope": "openid email profile" + (" https://www.googleapis.com/auth/colaboratory.readonly" if mode=="colab" else ""), "state": state, "nonce": nonce,
                       "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})
    response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + query, status_code=303)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax", path="/api/integrations/google")
    return response

@router.get("/google/callback")
def google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    cookie = request.cookies.get(STATE_COOKIE, "")
    if not state or not cookie or not secrets.compare_digest(state, cookie):
        raise HTTPException(400, "OAuth state mismatch")
    with LOCK:
        purge()
        attempt = PENDING.pop(state, None)
    if not attempt or error or not code:
        raise HTTPException(400, "Sign-in declined or expired; restart sign-in")
    try:
        client, secret = google_config()
        with httpx.Client(timeout=15, follow_redirects=False) as http:
            token = http.post("https://oauth2.googleapis.com/token", data={
                "client_id": client, "client_secret": secret, "code": code,
                "code_verifier": attempt["verifier"], "grant_type": "authorization_code", "redirect_uri": REDIRECT})
            token.raise_for_status()
        token_data = token.json()
        claims = id_token.verify_oauth2_token(token_data["id_token"], GoogleRequest(), client)
        if not secrets.compare_digest(str(claims.get("nonce", "")), attempt["nonce"]) or claims.get("email_verified") is not True:
            raise ValueError("Invalid identity")
        person = {"sub": claims["sub"], "email": claims["email"], "name": claims.get("name", "")}
    except Exception:
        raise HTTPException(401, "Google identity verification failed; restart sign-in")
    sid = secrets.token_urlsafe(48)
    with LOCK:
        purge()
        if len(SESSIONS) >= 64:
            raise HTTPException(429, "Too many local sessions")
        SESSIONS.pop(request.cookies.get(SESSION_COOKIE, ""), None)
        SESSIONS[sid] = {"identity": person, "expires": time.monotonic() + 28800}
        if attempt.get("mode")=="colab" and "https://www.googleapis.com/auth/colaboratory.readonly" in str(token_data.get("scope","")).split() and isinstance(token_data.get("access_token"),str):
            try:
                expires=min(3600,max(0,int(token_data.get("expires_in",0))))
            except (ValueError,TypeError):
                expires=0
            if expires:SESSIONS[sid]["colab"]={"token":token_data["access_token"],"expires":time.monotonic()+expires}
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/integrations/google")
    response.set_cookie(SESSION_COOKIE, sid, max_age=28800, httponly=True, samesite="lax", path="/")
    return response

@router.post("/google/logout")
def google_logout(request: Request):
    require_origin(request)
    from fastapi.responses import JSONResponse
    with LOCK:
        SESSIONS.pop(request.cookies.get(SESSION_COOKIE, ""), None)
    response = JSONResponse({"signed_out": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response

# Fixed destinations: never send credentials to a user-provided URL.
CHECKS = {
    "openai": ("https://api.openai.com/v1/models", "bearer"),
    "anthropic": ("https://api.anthropic.com/v1/models", "anthropic"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models", "google"),
    "openrouter": ("https://openrouter.ai/api/v1/key", "bearer"),
    "groq": ("https://api.groq.com/openai/v1/models", "bearer"),
    "huggingface": ("https://huggingface.co/api/whoami-v2", "bearer"),
}
CHECK_LOCK = threading.Lock()
LAST_CHECK = {}

@router.post("/keys/{provider}/check")
def check_key(provider: str, request: Request):
    require_origin(request)
    require_provider(provider)
    if provider not in CHECKS:
        raise HTTPException(501, "Connection check not implemented for this provider")
    try:
        value = read_secret(provider) or os.getenv(PROVIDERS[provider][1])
    except Exception:
        raise HTTPException(503, "Credential vault unavailable")
    if not value:
        raise HTTPException(409, "No credential configured")
    with CHECK_LOCK:
        now = time.monotonic()
        if provider in LAST_CHECK and now - LAST_CHECK[provider] < 3:
            raise HTTPException(429, "Wait before retrying")
        LAST_CHECK[provider] = now
    url, style = CHECKS[provider]
    headers = {"Authorization": "Bearer " + value} if style == "bearer" else (
        {"x-api-key": value, "anthropic-version": "2023-06-01"} if style == "anthropic" else {"x-goog-api-key": value})
    try:
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as http:
            with http.stream("GET", url, headers=headers) as reply:
                status_code = reply.status_code
    except Exception:
        raise HTTPException(502, "Provider connection failed")
    if status_code in (401, 403):
        raise HTTPException(401, "Provider rejected credential or permission")
    if status_code == 429:
        raise HTTPException(429, "Provider rate limit")
    if not 200 <= status_code < 300:
        raise HTTPException(502, "Provider check unsuccessful")
    return {"state": "endpoint_accepted", "detail": "Provider endpoint accepted the request; inference, model access and quota are not verified."}
