"""Staging desktop sign-in: browser authorization code + PKCE, loopback only."""
import base64
import hashlib
import json
import secrets
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import HTTPServer,BaseHTTPRequestHandler

CLOUD="https://fw6165yie9.execute-api.us-east-1.amazonaws.com"
DOMAIN="https://tensoraft-stage-f471c2a8a013.auth.us-east-1.amazoncognito.com"
CLIENT="5q9d51k2475ckkss4vvl1i5c95"
CALLBACK="http://127.0.0.1:8766/worker/callback"
HOST="127.0.0.1:8766"
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def b64(raw):return base64.urlsafe_b64encode(raw).decode().rstrip("=")
def pkce():
    verifier=b64(secrets.token_bytes(48))
    state=b64(secrets.token_bytes(32))
    return state,verifier,b64(hashlib.sha256(verifier.encode()).digest())
def callback_code(path,host,state):
    if host!=HOST:return None
    u=urllib.parse.urlsplit(path)
    if u.path!="/worker/callback" or u.scheme or u.netloc:return None
    q=urllib.parse.parse_qs(u.query,strict_parsing=True,max_num_fields=10)
    if q.get("state")!=[state] or "error" in q or len(q.get("code",[]))!=1:return None
    code=q["code"][0]
    return code if 1<=len(code)<=2048 else None

def sign_in():
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(CLOUD+"/config",timeout=10) as response:
        cfg=json.loads(response.read(10000))
    if cfg.get("google_ready") is not True or cfg.get("domain")!=DOMAIN or cfg.get("client_id")!=CLIENT:
        raise RuntimeError("Google sign-in is not configured or cloud identity has changed")
    state,verifier,challenge=pkce();received=[]
    class Callback(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            try:code=callback_code(self.path,self.headers.get("Host"),state)
            except (ValueError,UnicodeError):code=None
            if code:received.append(code)
            self.send_response(200 if code else 400)
            self.send_header("Content-Type","text/plain; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'none'")
            self.end_headers()
            self.wfile.write(b"Tensoraft sign-in received. You can close this tab." if code else b"Invalid callback. Return to the worker.")
    with HTTPServer(("127.0.0.1",8766),Callback) as server:
        server.timeout=1
        # Bound the read duration so an unrelated local connection cannot hang the callback.
        original=server.get_request
        def accept():
            conn,addr=original();conn.settimeout(2);return conn,addr
        server.get_request=accept
        query=urllib.parse.urlencode({"client_id":CLIENT,"response_type":"code","scope":"openid email profile","redirect_uri":CALLBACK,"state":state,"code_challenge":challenge,"code_challenge_method":"S256","identity_provider":"Google"})
        if not webbrowser.open(DOMAIN+"/oauth2/authorize?"+query):raise RuntimeError("Could not open browser")
        until=time.monotonic()+180
        while not received and time.monotonic()<until:server.handle_request()
        if not received:raise RuntimeError("Sign-in expired")
    req=urllib.request.Request(DOMAIN+"/oauth2/token",data=urllib.parse.urlencode({"grant_type":"authorization_code","client_id":CLIENT,"code":received[0],"redirect_uri":CALLBACK,"code_verifier":verifier}).encode(),headers={"Content-Type":"application/x-www-form-urlencoded"},method="POST")
    with opener.open(req,timeout=12) as response:
        tokens=json.loads(response.read(64000))
    access=tokens.get("access_token")
    if not isinstance(access,str) or not 1<=len(access)<=16000:raise RuntimeError("No access token")
    return access
