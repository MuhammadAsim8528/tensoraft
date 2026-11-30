from pathlib import Path
import csv,io,json,tempfile
from modelbuilder.datasets import prepare
from modelbuilder.pretrained import train_pretrained,predict_pretrained
root=Path(__file__).resolve().parent.parent
data=io.StringIO(); w=csv.writer(data); w.writerow(["text","label"])
for label,phrases in [("billing",["refund request","invoice payment","billing charge","payment problem","refund invoice","credit card charge","wrong invoice","payment declined","invoice total","billing error","refund status","charge dispute"]),("shipping",["package tracking","delivery status","shipment delay","parcel location","tracking number","delivery address","shipment arrived","missing parcel","delivery date","package lost","parcel arrived","shipping delay"])]:
    for p in phrases: w.writerow([p,label])
dataset,_,_=prepare(data.getvalue())
with tempfile.TemporaryDirectory(prefix="tensoraft-pretrained-") as tmp:
    out=Path(tmp)/"result"
    m=train_pretrained(out,{"epochs":4},dataset,root/"local-data"/"hf-cache",lambda x:print(json.dumps(x),flush=True))
    p=predict_pretrained(out,"refund invoice")
    assert m["initial_hash"]!=m["trained_hash"] and set(p["scores"])=={"billing","shipping"}
    print(json.dumps({"metrics":m,"prediction":p},indent=2),flush=True)
    (root/"docs"/"pretrained-smoke-metrics.json").write_text(json.dumps({"metrics":m,"prediction":p},indent=2),encoding="utf-8")
