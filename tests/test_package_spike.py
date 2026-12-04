import hashlib,io,json,zipfile,ast
from cloud.build_package import build,candidate_template
from cloud.template import template

def test_reproducible_package_and_template_parity(monkeypatch):
    first=build();second=build()
    assert first==second
    assert len(first)<500_000
    with zipfile.ZipFile(io.BytesIO(first)) as z:
        assert z.namelist()==["index.py"] and z.testzip() is None
        code=z.read("index.py")
    # Match Lambda's Python 3.12 language grammar, even on the laptop's 3.14.
    ast.parse(code,feature_version=(3,12))
    ns={};exec(compile(code,"index.py","exec"),ns)
    monkeypatch.setenv("COGNITO_DOMAIN","https://example.auth.us-east-1.amazoncognito.com")
    result=ns["handler"]({"routeKey":"GET /"},None)
    assert result["statusCode"]==200 and "Welcome to Tensoraft" in result["body"]
    assert ns["handler"]({"routeKey":"GET /api/projects"},None)["statusCode"]==401
    t=template()
    old_size=len(json.dumps(t,separators=(",",":")).encode())
    candidate=candidate_template("candidate-private-bucket","builds/"+hashlib.sha256(first).hexdigest()+".zip","example-version")
    new_size=len(json.dumps(candidate,separators=(",",":")).encode())
    assert new_size<old_size and new_size<25000
    for name,r in t["Resources"].items():
        if name!="ApiFunction":assert candidate["Resources"][name]==r
    a=t["Resources"]["ApiFunction"]["Properties"].copy()
    b=candidate["Resources"]["ApiFunction"]["Properties"].copy()
    a.pop("Code");b.pop("Code");assert a==b
    print(f"Package {len(first)} bytes; template {old_size} -> {new_size} bytes; SHA256 {hashlib.sha256(first).hexdigest()}")
