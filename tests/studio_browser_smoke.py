"""Isolated browser smoke test: no existing server, dataset or credentials modified."""
import json, os, pathlib, socket, subprocess, sys, tempfile, time, urllib.request
import websocket
ROOT=pathlib.Path(__file__).resolve().parent.parent
chrome=pathlib.Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Google/Chrome/Application/chrome.exe"
if not chrome.exists():chrome=pathlib.Path(os.environ.get("ProgramFiles(x86)",r"C:\Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe"
assert chrome.exists()
with socket.socket() as s:
    s.bind(("127.0.0.1",0));port=s.getsockname()[1]
base=f"http://127.0.0.1:{port}"
with tempfile.TemporaryDirectory(prefix="tf-browser-test-") as tmp:
    store=pathlib.Path(tmp)/"data";store.mkdir()
    env={**os.environ,"TENSORAFT_LOCAL_PORT":str(port),"TF_SMOKE_DATA":str(store)}
    code="import os, pathlib, uvicorn; from modelbuilder import api; api.DATA=pathlib.Path(os.environ['TF_SMOKE_DATA']); api.DB=api.DATA/'state.db'; uvicorn.run(api.app,host='127.0.0.1',port=int(os.environ['TENSORAFT_LOCAL_PORT']),access_log=False)"
    server=subprocess.Popen([sys.executable,"-c",code],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    browser=None;ws=None
    try:
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            try:
                with urllib.request.urlopen(base+"/api/health",timeout=1) as r:
                    if r.status==200:break
            except Exception:time.sleep(.2)
        else:raise AssertionError("Isolated service unavailable")
        profile=pathlib.Path(tmp)/"profile"
        browser=subprocess.Popen([str(chrome),"--headless=new","--remote-debugging-port=0","--remote-allow-origins=*","--no-first-run","--disable-extensions",f"--user-data-dir={profile}","about:blank"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        info=profile/"DevToolsActivePort";deadline=time.monotonic()+15
        while not info.exists() and time.monotonic()<deadline:time.sleep(.1)
        debug=info.read_text().splitlines()[0]
        tabs=json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug}/json/list",timeout=5))
        ws=websocket.create_connection(next(x["webSocketDebuggerUrl"] for x in tabs if x["type"]=="page"),timeout=8)
        seq=0;errors=[]
        def call(method,params=None):
            global seq
            seq+=1;ident=seq;ws.send(json.dumps({"id":ident,"method":method,"params":params or {}}))
            while True:
                e=json.loads(ws.recv())
                if e.get("method")=="Runtime.exceptionThrown":errors.append(e["params"]["exceptionDetails"].get("text","exception"))
                if e.get("id")==ident:
                    if "error" in e:raise RuntimeError(e["error"])
                    return e.get("result",{})
        def evaluate(expr):
            r=call("Runtime.evaluate",{"expression":expr,"returnByValue":True})
            if "exceptionDetails" in r:raise RuntimeError(r["exceptionDetails"])
            return r["result"].get("value")
        def wait(expr,seconds=12):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                if evaluate(expr):return
                time.sleep(.15)
            raise AssertionError("Missing condition: "+expr)
        def click(text):
            assert evaluate("(()=>{let e=[...document.querySelectorAll('button')].find(x=>x.textContent.trim()==="+json.dumps(text)+");if(!e)return false;e.click();return true})()")
        call("Runtime.enable");call("Page.enable")
        call("Emulation.setDeviceMetricsOverride",{"width":1440,"height":900,"deviceScaleFactor":1,"mobile":False})
        call("Page.navigate",{"url":base+"/"})
        wait("document.body.innerText.includes('Choose your experience') && document.body.innerText.includes('What would you like to build?')")
        evaluate("document.querySelectorAll('.mode-choice')[2].click()");click("Continue")
        wait("document.documentElement.dataset.experience==='power'")
        assert evaluate("document.documentElement.dataset.theme==='signature'")
        click("Settings");wait("document.body.innerText.includes('Accounts and API providers') && document.body.innerText.includes('Google Colab connection')")
        evaluate("(()=>{const s=[...document.querySelectorAll('select')].find(s=>[...s.options].some(o=>o.value==='signature'));s.value='light';s.dispatchEvent(new Event('change'));return true})()")
        wait("document.documentElement.dataset.theme==='light'")
        click("Studio");wait("document.body.innerText.includes('Build, fine-tune and deploy AI models')")
        click("Build a model");wait("document.body.innerText.includes('Review build plan')")
        assert not errors,errors
        print("Browser smoke passed: Studio, onboarding, mode, theme, settings, model creation navigation; zero JS exceptions.")
    finally:
        if ws:ws.close()
        if browser:browser.terminate();browser.wait(timeout=10)
        server.terminate();server.wait(timeout=10)
