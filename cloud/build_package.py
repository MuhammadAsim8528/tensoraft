"""Build an isolated, deterministic candidate Lambda package. No AWS calls."""
import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path
from .template import portal_source,template

def build():
    # Current handler uses the Lambda runtime's SDK, plus standard library only.
    source=portal_source().encode("utf-8")
    compile(source,"index.py","exec")
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        info=zipfile.ZipInfo("index.py",date_time=(1980,1,1,0,0,0))
        info.compress_type=zipfile.ZIP_DEFLATED
        info.external_attr=0o644<<16
        z.writestr(info,source)
    return out.getvalue()

def candidate_template(bucket,key,version):
    if not all(isinstance(v,str) and v for v in (bucket,key,version)):
        raise ValueError("Versioned deployment object required")
    t=template()
    t["Resources"]["ApiFunction"]["Properties"]["Code"]={"S3Bucket":bucket,"S3Key":key,"S3ObjectVersion":version}
    return t

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("output",type=Path);args=p.parse_args()
    blob=build();args.output.write_bytes(blob)
    print(json.dumps({"bytes":len(blob),"sha256":hashlib.sha256(blob).hexdigest(),"deployment":"not performed"}))

if __name__=="__main__":main()
