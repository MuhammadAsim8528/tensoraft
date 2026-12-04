import base64,hashlib
from urllib.parse import urlencode
from modelbuilder.worker_auth import pkce,callback_code,HOST

def test_pkce_and_callback_state():
    state,verifier,challenge=pkce()
    assert 43<=len(verifier)<=128
    assert challenge==base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert pkce()[0]!=state
    path="/worker/callback?"+urlencode({"code":"test-code","state":state})
    assert callback_code(path,HOST,state)=="test-code"
    assert callback_code(path,"localhost:8766",state) is None
    assert callback_code(path,HOST,"wrong") is None
    assert callback_code(path+"&code=other",HOST,state) is None
    assert callback_code(path+"&error=denied",HOST,state) is None
    assert callback_code("/elsewhere?"+urlencode({"code":"test","state":state}),HOST,state) is None
    assert callback_code("http://evil.test"+path,HOST,state) is None
