"""Bounded, real CPU scratch-classification pipeline; synthetic fixture only."""
import hashlib, json, random, re, time
from pathlib import Path
import torch
from torch import nn
from safetensors.torch import save_file, load_file

LABELS = ["billing","shipping","account","technical"]
WORDS = [("invoice","refund","payment","charge"),("delivery","parcel","shipment","tracking"),("password","login","profile","account"),("crash","error","bug","software")]
FILES = ("config.json","vocab.json","labels.json","metrics.json","model.safetensors")
def tokens(s):
    return ["[NUM]" if w.isdigit() else w for w in re.findall(r"[^\W_]+",s.casefold())]
def fixture():
    rng=random.Random(41); result=[]
    templates=[["help with {a} and {b} reference {n}","please check {b} because of {a} issue {n}","{a} and {b} request {n}","question about {b} after {a} case {n}"],["support needed for {a} and {b} case {n}"],["can someone review {b} regarding {a} ticket {n}"]]
    for k,count in enumerate((100,25,25)):
        rows=[]
        for label,words in enumerate(WORDS):
            for i in range(count):
                a,b=rng.sample(words,2); rows.append((rng.choice(templates[k]).format(a=a,b=b,n=k*10000+label*1000+i),label))
        rng.shuffle(rows); result.append(rows)
    return result
def validate(c):
    if type(c["width"]) is not int or type(c["heads"]) is not int or type(c["layers"]) is not int or type(c["epochs"]) is not int:
        raise ValueError("Integer parameters required")
    if c["width"] not in (16,32,64) or c["heads"] not in (2,4,8) or c["width"]%c["heads"] or not 1<=c["layers"]<=2 or not 1<=c["epochs"]<=12:
        raise ValueError("Unsupported architecture or training limits")
    return c
def encode(texts,vocab,length=24):
    rows=[]
    for text in texts:
        ids=[vocab.get(w,1) for w in tokens(text)][:length] or [1]; rows.append(ids+[0]*(length-len(ids)))
    return torch.tensor(rows,dtype=torch.long)
class Encoder(nn.Module):
    def __init__(self,n,c,nlabels=4):
        super().__init__()
        self.embedding=nn.Embedding(n,c["width"],padding_idx=0)
        self.position=nn.Embedding(24,c["width"])
        layer=nn.TransformerEncoderLayer(c["width"],c["heads"],c["width"]*2,dropout=0,batch_first=True)
        self.encoder=nn.TransformerEncoder(layer,c["layers"],enable_nested_tensor=False)
        self.classifier=nn.Linear(c["width"],nlabels)
    def forward(self,x):
        mask=x.eq(0); z=self.embedding(x)+0.05*self.position(torch.arange(x.shape[1],device=x.device))
        z=self.encoder(z,src_key_padding_mask=mask); return self.classifier(z.masked_fill(mask.unsqueeze(-1),0).sum(1)/(~mask).sum(1,keepdim=True).clamp_min(1))
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def weights_hash(m):
    h=hashlib.sha256()
    for name,t in sorted(m.state_dict().items()):
        h.update(name.encode()); h.update(t.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()
def train(out,c,progress=lambda _:None,cancel=lambda:False,dataset=None,device="cpu"):
    validate(c)
    if device not in ("cpu","cuda") or (device=="cuda" and not torch.cuda.is_available()): raise ValueError("Requested device unavailable")
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    torch.set_num_threads(1); torch.manual_seed(42)
    labels=dataset["labels"] if dataset else LABELS
    a,b,d=dataset["splits"] if dataset else fixture(); vocab={"[PAD]":0,"[UNK]":1,**{w:i+2 for i,w in enumerate(sorted({w for t,_ in a for w in tokens(t)}))}}
    model=Encoder(len(vocab),c,len(labels)).to(device); init=weights_hash(model)
    def tensors(rows): return encode([t for t,_ in rows],vocab).to(device),torch.tensor([y for _,y in rows],device=device)
    x,y=tensors(a); vx,vy=tensors(b); tx,ty=tensors(d)
    def score(x,y):
        model.eval()
        with torch.inference_mode(): p=model(x).argmax(1)
        f=[]
        for i in range(len(labels)):
            tp=int(((p==i)&(y==i)).sum()); fp=int(((p==i)&(y!=i)).sum()); fn=int(((p!=i)&(y==i)).sum()); f.append(2*tp/max(1,2*tp+fp+fn))
        return {"accuracy":float((p==y).float().mean()),"macro_f1":sum(f)/len(labels),"count":len(y)}
    baseline=score(tx,ty); best=-1; state=None; hist=[]; start=time.monotonic(); opt=torch.optim.AdamW(model.parameters(),lr=.003)
    for epoch in range(c["epochs"]):
        model.train(); losses=[]
        for idx in torch.randperm(len(y),device=device).split(32):
            if cancel(): raise InterruptedError("Cancelled by user")
            opt.zero_grad(); loss=nn.functional.cross_entropy(model(x[idx]),y[idx])
            if not torch.isfinite(loss): raise RuntimeError("Non-finite loss")
            loss.backward(); opt.step(); losses.append(float(loss.detach()))
        val=score(vx,vy); item={"epoch":epoch+1,"loss":sum(losses)/len(losses),"validation":val}; hist.append(item); progress(item)
        if val["macro_f1"]>best: best=val["macro_f1"]; state={k:v.detach().clone() for k,v in model.state_dict().items()}
    model.load_state_dict(state)
    metrics={"fixture":"User-provided dataset; split score is not proof of real-world quality" if dataset else "Synthetic classification smoke test; not real-world quality","initialization":"random","parameters":sum(p.numel() for p in model.parameters()),"initial_hash":init,"trained_hash":weights_hash(model),"baseline":baseline,"test":score(tx,ty),"history":hist,"seconds":round(time.monotonic()-start,3),"device":device}
    for n,obj in (("config.json",c),("vocab.json",vocab),("labels.json",labels),("metrics.json",metrics)):
        (out/n).write_text(json.dumps(obj,indent=2),encoding="utf-8")
    save_file({k:v.detach().cpu().contiguous() for k,v in model.state_dict().items()},str(out/"model.safetensors"))
    (out/"manifest.json").write_text(json.dumps({"schema_version":1,"sha256":{n:sha(out/n) for n in FILES}},indent=2),encoding="utf-8")
    return metrics
def predict(out,text):
    out=Path(out); m=json.loads((out/"manifest.json").read_text())
    if set(m["sha256"])!=set(FILES) or m["schema_version"]!=1: raise ValueError("Invalid manifest")
    for n,d in m["sha256"].items():
        if sha(out/n)!=d: raise ValueError("Checksum mismatch")
    c=validate(json.loads((out/"config.json").read_text())); v=json.loads((out/"vocab.json").read_text())
    if len(v)>150000 or set(v.values())!=set(range(len(v))) or v.get("[PAD]")!=0 or v.get("[UNK]")!=1: raise ValueError("Invalid vocabulary")
    labels=json.loads((out/"labels.json").read_text(encoding="utf-8"))
    if not isinstance(labels,list) or not 2<=len(labels)<=8 or any(not isinstance(x,str) or not 1<=len(x)<=60 for x in labels) or len(set(labels))!=len(labels): raise ValueError("Invalid labels")
    model=Encoder(len(v),c,len(labels)); model.load_state_dict(load_file(str(out/"model.safetensors")),strict=True); model.eval()
    with torch.inference_mode(): p=model(encode([text],v)).softmax(1)[0]
    return {"label":labels[int(p.argmax())],"scores":{k:float(v) for k,v in zip(labels,p)}}
