"""Bounded scratch text classification with portable, versioned encoder settings."""
import hashlib, json, random, re, time
from collections import Counter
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
TOP_CHOICES={"width":(16,32,64),"heads":(2,4,8),"layers":(1,2),"epochs":tuple(range(1,13))}
def validate(c):
    if type(c["width"]) is not int or type(c["heads"]) is not int or type(c["layers"]) is not int or type(c["epochs"]) is not int:
        raise ValueError("Integer parameters required")
    if any(c[k] not in allowed for k,allowed in TOP_CHOICES.items()) or c["width"]%c["heads"]:
        raise ValueError("Unsupported architecture or training limits")
    return c
MAX_VOCAB=16384
BLOCK_DEFAULT={"ffn_multiplier":2,"activation":"relu","dropout":0.0,"norm_first":False}
ENCODER_DEFAULT={"sequence_length":24,"pooling":"mean","batch_size":32,"learning_rate":0.003,"weight_decay":0.01,"seed":42}
BERT_DEFAULT={"sequence_length":64,"batch_size":8,"learning_rate":0.0003,"weight_decay":0.01,"seed":42,"classifier_dropout":0.1,"train_embeddings":False,"train_block_0":False,"train_block_1":True,"train_pooler":True}

def bounded_options(raw,defaults,choices,context):
    if raw is None: raw={}
    if not isinstance(raw,dict) or set(raw)-set(defaults): raise ValueError("Unknown "+context+" setting")
    d={**defaults,**raw}
    for key,allowed in choices.items():
        value=d[key]; default=defaults[key]
        if isinstance(default,bool): valid=type(value) is bool
        elif isinstance(default,int): valid=type(value) is int
        elif isinstance(default,float): valid=type(value) in (float,int)
        else: valid=type(value) is str
        if not valid or value not in allowed: raise ValueError("Unsupported "+context+" "+key)
    if "seed" in d and (type(d["seed"]) is not int or not 0<=d["seed"]<=2147483647): raise ValueError("Invalid training seed")
    return d

BLOCK_CHOICES={"ffn_multiplier":(2,4),"activation":("relu","gelu"),"dropout":(0.,0.1,0.2),"norm_first":(True,False)}
ENCODER_CHOICES={"sequence_length":(24,48,64),"pooling":("mean","max","first"),"batch_size":(8,16,32),"learning_rate":(.001,.003),"weight_decay":(0.,.01)}
BERT_CHOICES={"sequence_length":(32,64,128),"batch_size":(4,8,16),"learning_rate":(.0001,.0003,.0005),"weight_decay":(0.,.01),"classifier_dropout":(0.,.1,.2),"train_embeddings":(True,False),"train_block_0":(True,False),"train_block_1":(True,False),"train_pooler":(True,False)}

def block_settings(raw):
    return bounded_options(raw,BLOCK_DEFAULT,BLOCK_CHOICES,"encoder block")

def encoder_settings(c):
    raw=c.get("encoder")
    if raw is None: raw={}
    d=bounded_options(raw,{**ENCODER_DEFAULT,"blocks":None},ENCODER_CHOICES,"encoder")
    blocks=d["blocks"]
    if blocks is None: blocks=[{} for _ in range(c["layers"])]
    if not isinstance(blocks,list) or len(blocks)!=c["layers"]: raise ValueError("Encoder block count must match layer count")
    d["blocks"]=[block_settings(x) for x in blocks]
    return d

def bert_settings(c):
    return bounded_options(c.get("bert"),BERT_DEFAULT,BERT_CHOICES,"BERT")

def classification_metrics(pred,truth,nlabels):
    # Rows are true classes; columns are predicted classes.
    matrix=torch.bincount(truth*nlabels+pred,minlength=nlabels*nlabels).reshape(nlabels,nlabels).cpu().tolist()
    per_class=[]
    for i,row in enumerate(matrix):
        tp=row[i]; support=sum(row); predicted=sum(r[i] for r in matrix)
        per_class.append({"precision":tp/max(1,predicted),"recall":tp/max(1,support),"f1":2*tp/max(1,support+predicted),"support":support})
    return {"accuracy":sum(matrix[i][i] for i in range(nlabels))/len(truth),"macro_f1":sum(x["f1"] for x in per_class)/nlabels,"count":len(truth),"confusion_matrix":matrix,"per_class":per_class}

def encode(texts,vocab,length=24):
    rows=[]
    for text in texts:
        ids=[vocab.get(w,1) for w in tokens(text)][:length] or [1]; rows.append(ids+[0]*(length-len(ids)))
    return torch.tensor(rows,dtype=torch.long)
class Encoder(nn.Module):
    def __init__(self,n,c,nlabels=4):
        super().__init__()
        options=encoder_settings(c); self.pooling=options["pooling"]
        self.embedding=nn.Embedding(n,c["width"],padding_idx=0)
        self.position=nn.Embedding(options["sequence_length"],c["width"])
        def layer(b):
            return nn.TransformerEncoderLayer(c["width"],c["heads"],c["width"]*b["ffn_multiplier"],dropout=b["dropout"],activation=b["activation"],norm_first=b["norm_first"],batch_first=True)
        # Keep legacy checkpoint key names; independently construct each later block.
        first=layer(options["blocks"][0])
        self.encoder=nn.TransformerEncoder(first,c["layers"],enable_nested_tensor=False)
        for i,b in enumerate(options["blocks"][1:],1): self.encoder.layers[i]=layer(b)
        self.classifier=nn.Linear(c["width"],nlabels)
    def forward(self,x):
        mask=x.eq(0); z=self.embedding(x)+0.05*self.position(torch.arange(x.shape[1],device=x.device))
        z=self.encoder(z,src_key_padding_mask=mask)
        if self.pooling=="first": pooled=z[:,0]
        elif self.pooling=="max": pooled=z.masked_fill(mask.unsqueeze(-1),torch.finfo(z.dtype).min).amax(1)
        else: pooled=z.masked_fill(mask.unsqueeze(-1),0).sum(1)/(~mask).sum(1,keepdim=True).clamp_min(1)
        return self.classifier(pooled)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def weights_hash(m):
    h=hashlib.sha256()
    for name,t in sorted(m.state_dict().items()):
        h.update(name.encode()); h.update(t.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()
def validate_device(device):
    if device not in ("cpu","cuda") or (device=="cuda" and not torch.cuda.is_available()): raise ValueError("Requested device unavailable")
    return device

def train(out,c,progress=lambda _:None,cancel=lambda:False,dataset=None,device="cpu"):
    validate(c); opts=encoder_settings(c); validate_device(device)
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    torch.set_num_threads(1); torch.manual_seed(opts["seed"])
    labels=dataset["labels"] if dataset else LABELS
    a,b,d=dataset["splits"] if dataset else fixture()
    counts=Counter(w for t,_ in a for w in tokens(t))
    keep=sorted(counts,key=lambda w:(-counts[w],w))[:MAX_VOCAB-2]
    vocab={"[PAD]":0,"[UNK]":1,**{w:i+2 for i,w in enumerate(sorted(keep))}}
    model=Encoder(len(vocab),c,len(labels)).to(device); init=weights_hash(model)
    def tensors(rows): return encode([t for t,_ in rows],vocab,opts["sequence_length"]).to(device),torch.tensor([y for _,y in rows],device=device)
    x,y=tensors(a); vx,vy=tensors(b); tx,ty=tensors(d)
    def score(x,y):
        model.eval()
        parts=[]
        with torch.inference_mode():
            for bx in x.split(opts["batch_size"]):
                if cancel(): raise InterruptedError("Cancelled")
                parts.append(model(bx).argmax(1))
        return classification_metrics(torch.cat(parts),y,len(labels))
    baseline=score(vx,vy); best=-1; state=None; hist=[]; start=time.monotonic(); opt=torch.optim.AdamW(model.parameters(),lr=opts["learning_rate"],weight_decay=opts["weight_decay"])
    for epoch in range(c["epochs"]):
        model.train(); losses=[]
        for idx in torch.randperm(len(y),device=device).split(opts["batch_size"]):
            if cancel(): raise InterruptedError("Cancelled by user")
            opt.zero_grad(); loss=nn.functional.cross_entropy(model(x[idx]),y[idx])
            if not torch.isfinite(loss): raise RuntimeError("Non-finite loss")
            loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),1.0); opt.step(); losses.append(float(loss.detach()))
        val=score(vx,vy); item={"epoch":epoch+1,"loss":sum(losses)/len(losses),"validation":val}; hist.append(item); progress(item)
        if val["macro_f1"]>best: best=val["macro_f1"]; state={k:v.detach().clone() for k,v in model.state_dict().items()}
    model.load_state_dict(state)
    trained=weights_hash(model)
    if trained==init: raise RuntimeError("Training did not change weights")
    metrics={"task":"classification","labels":labels,"encoder":opts,"vocab_size":len(vocab),"sequence_length":opts["sequence_length"],"trainable_parameters":sum(p.numel() for p in model.parameters() if p.requires_grad),"fixture":"User-provided dataset; split score is not proof of real-world quality" if dataset else "Synthetic classification smoke test; not real-world quality","initialization":"random","parameters":sum(p.numel() for p in model.parameters()),"initial_hash":init,"trained_hash":trained,"baseline_validation":baseline,"test":score(tx,ty),"history":hist,"seconds":round(time.monotonic()-start,3),"device":device}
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
    metrics=json.loads((out/"metrics.json").read_text(encoding="utf-8"))
    if weights_hash(model)!=metrics["trained_hash"]: raise ValueError("Reloaded weights differ from trained checkpoint")
    with torch.inference_mode(): p=model(encode([text],v,encoder_settings(c)["sequence_length"])).softmax(1)[0]
    return {"label":labels[int(p.argmax())],"scores":{k:float(v) for k,v in zip(labels,p)}}
