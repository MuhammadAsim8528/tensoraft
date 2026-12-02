"""Read-only live UI smoke check using isolated Chrome profile and CDP."""
import json, os, pathlib, subprocess, tempfile, time, urllib.request
import websocket

chrome = pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
if not chrome.exists():
    chrome = pathlib.Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
assert chrome.exists(), "No supported browser found"
with tempfile.TemporaryDirectory(prefix="tensoraft-browser-") as temp:
    process = subprocess.Popen([str(chrome), "--headless=new", "--remote-debugging-port=0", "--remote-allow-origins=*", "--no-first-run", "--disable-extensions", "--disable-background-networking", f"--user-data-dir={temp}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ws = None
    try:
        port_file = pathlib.Path(temp) / "DevToolsActivePort"
        deadline = time.monotonic()+15
        while not port_file.exists() and time.monotonic()<deadline: time.sleep(.15)
        port=port_file.read_text().splitlines()[0]
        tabs=json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5))
        ws=websocket.create_connection(next(t["webSocketDebuggerUrl"] for t in tabs if t["type"]=="page"), timeout=8)
        seq=0
        errors=[]
        def call(method,params=None):
            global seq
            seq+=1; i=seq
            ws.send(json.dumps({"id":i,"method":method,"params":params or {}}))
            while True:
                event=json.loads(ws.recv())
                if event.get("method")=="Runtime.exceptionThrown":
                    errors.append(event["params"]["exceptionDetails"].get("text","exception"))
                if event.get("id")==i:
                    if "error" in event: raise RuntimeError(event["error"])
                    return event.get("result",{})
        def eval_js(expr):
            r=call("Runtime.evaluate",{"expression":expr,"returnByValue":True})
            if "exceptionDetails" in r: raise RuntimeError(r["exceptionDetails"])
            return r["result"].get("value")
        def wait(expr,seconds=8):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                if eval_js(expr): return
                time.sleep(.15)
            raise AssertionError("Timed out: "+expr)
        def click(text):
            ok=eval_js("(function(){const x=[...document.querySelectorAll('button,a')].find(e=>e.textContent.trim()==="+json.dumps(text)+");if(!x)return false;x.click();return true;})()")
            assert ok,"Missing button: "+text
        call("Runtime.enable")
        call("Page.enable")
        call("Emulation.setDeviceMetricsOverride",{"width":1440,"height":900,"deviceScaleFactor":1,"mobile":False})
        call("Page.navigate",{"url":"http://127.0.0.1:8765/"})
        wait("document.title.includes('Tensoraft') && document.body.innerText.includes('Manage active, archived and trashed projects')")
        wait("Array.from(document.querySelectorAll('button')).some(e=>e.textContent.trim()==='Open')")
        # Desktop panes have independent visibility and persisted preferences.
        assert eval_js("!document.querySelector('#rail').hidden && !document.querySelector('#inspector-panel').hidden")
        eval_js("document.querySelector('#toggle-rail').click()")
        wait("document.querySelector('#rail').hidden && document.querySelector('#toggle-rail').getAttribute('aria-expanded')==='false'")
        eval_js("document.querySelector('#toggle-inspector').click()")
        wait("document.querySelector('#inspector-panel').hidden")
        call("Page.reload")
        wait("document.body.innerText.includes('Manage active, archived and trashed projects') && document.querySelector('#rail').hidden && document.querySelector('#inspector-panel').hidden")
        eval_js("document.querySelector('#toggle-rail').click();document.querySelector('#toggle-inspector').click()")
        wait("!document.querySelector('#rail').hidden && !document.querySelector('#inspector-panel').hidden")
        eval_js("(function(){let x=document.querySelector('#project-filter');x.value='no-match-6ab8e410';x.dispatchEvent(new Event('input'));return true})()")
        wait("document.querySelector('#projects').innerText.includes('No matching projects')")
        eval_js("(function(){let x=document.querySelector('#project-filter');x.value='';x.dispatchEvent(new Event('input'));return true})()")
        wait("document.querySelector('#projects button')!==null")
        # On compact displays the drawers are mutually exclusive and keyboard dismissible.
        call("Emulation.setDeviceMetricsOverride",{"width":390,"height":844,"deviceScaleFactor":1,"mobile":True})
        wait("document.querySelector('.shell').classList.contains('narrow') && document.querySelector('#rail').hidden && document.querySelector('#inspector-panel').hidden")
        eval_js("document.querySelector('#toggle-rail').click()")
        wait("!document.querySelector('#rail').hidden && document.querySelector('#rail').getAttribute('aria-modal')==='true' && document.querySelector('.workspace').inert")
        assert eval_js("document.activeElement.getAttribute('aria-label')==='Close navigation'")
        call("Input.dispatchKeyEvent",{"type":"keyDown","key":"Escape","code":"Escape","windowsVirtualKeyCode":27})
        call("Input.dispatchKeyEvent",{"type":"keyUp","key":"Escape","code":"Escape","windowsVirtualKeyCode":27})
        wait("document.querySelector('#rail').hidden && !document.querySelector('.workspace').inert && document.activeElement.id==='toggle-rail'")
        eval_js("document.querySelector('#toggle-inspector').click()")
        wait("!document.querySelector('#inspector-panel').hidden && document.querySelector('#rail').hidden")
        eval_js("document.querySelector('#panel-scrim').click()")
        wait("document.querySelector('#inspector-panel').hidden && document.querySelector('#panel-scrim').hidden")
        assert eval_js("document.documentElement.scrollWidth<=window.innerWidth")
        call("Emulation.setDeviceMetricsOverride",{"width":1440,"height":900,"deviceScaleFactor":1,"mobile":False})
        wait("!document.querySelector('.shell').classList.contains('narrow') && !document.querySelector('#rail').hidden && !document.querySelector('#inspector-panel').hidden")
        click("Open")
        wait("document.body.innerText.includes('Project settings')")
        click("Project settings")
        wait("document.body.innerText.includes('Move to Trash') && document.body.innerText.includes('Save changes')")
        click("Move to Trash")
        wait("document.querySelector('dialog[open]') !== null")
        click("Cancel")
        wait("document.querySelector('dialog[open]') === null")
        click("04  Experiments")
        wait("document.body.innerText.includes('One local CPU worker') && document.body.innerText.includes('Train on CPU')")
        click("07  Compute")
        wait("document.body.innerText.includes('External compute') && document.body.innerText.includes('Google Colab') && document.body.innerText.includes('All three supported model families')")
        click("Settings")
        wait("document.body.innerText.includes('Privacy and data') && document.body.innerText.includes('Appearance')")
        click("+ New model")
        wait("document.body.innerText.includes('Design a model')")
        eval_js("(function(){let x=[...document.querySelectorAll('label')].find(e=>e.firstElementChild?.textContent==='Name').querySelector('input');x.value='Browser preview only';x.dispatchEvent(new Event('input',{bubbles:true}));let s=[...document.querySelectorAll('select')].find(x=>[...x.options].some(o=>o.value==='scratch_lm'));s.value='scratch_lm';s.dispatchEvent(new Event('change',{bubbles:true}));return true})()")
        wait("document.body.innerText.includes('Decoder and training settings')")
        click("Review build plan")
        wait("document.body.innerText.includes('Design review') && document.body.innerText.includes('Create reviewed model')")
        assert eval_js("document.body.innerText.includes('Maximum parameters')")
        def family(value):
            assert eval_js("(function(){let s=[...document.querySelectorAll('select')].find(x=>[...x.options].some(o=>o.value==='scratch_lm'));s.value="+json.dumps(value)+";s.dispatchEvent(new Event('change',{bubbles:true}));return true})()")
        family("scratch")
        wait("document.body.innerText.includes('Encoder and training settings')")
        eval_js("(function(){let s=[...document.querySelectorAll('label')].find(e=>e.firstElementChild?.textContent==='Blocks').querySelector('select');s.value='2';s.dispatchEvent(new Event('change',{bubbles:true}));return true})()")
        wait("document.body.innerText.includes('Encoder block 02')")
        click("Review build plan")
        wait("document.body.innerText.includes('Design review') && document.body.innerText.includes('Block 2')")
        family("pretrained_bert")
        wait("document.body.innerText.includes('Fine-tuning and training settings')")
        click("Review build plan")
        wait("document.body.innerText.includes('Maximum trainable parameters') && document.body.innerText.includes('Create reviewed model')")
        assert not errors, errors
        print("PASS: live browser project library, project settings, trash confirmation cancel, experiment queue controls, compute page, workspace settings, three model-family design reviews, independent encoder block controls, persistent collapsible sidebars, project filter and mobile drawer keyboard behavior; no captured uncaught JS errors.")
    finally:
        if ws: ws.close()
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
