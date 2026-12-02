"""Tensoraft: bounded pretrained BERT-Tiny adapter, separate from scratch engine."""
import hashlib,json,time,shutil
from pathlib import Path
import torch
from huggingface_hub import snapshot_download
from transformers import AutoTokenizer,AutoModelForSequenceClassification
from .engine import weights_hash,bert_settings,classification_metrics,validate_device

MODEL_ID="google/bert_uncased_L-2_H-128_A-2"
REVISION="12e6feda7b005864b03bd5f7f5b6a7d00f24c82e"
WEIGHT_SHA="7fb69ad9f6866d8983183c930e33828f326470bf6ad8bbb2ad4ed957a92e9414"
def sha(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()
def base(cache):
    args=dict(repo_id=MODEL_ID,revision=REVISION,cache_dir=str(cache),allow_patterns=["config.json","vocab.txt","tokenizer.json","tokenizer_config.json","special_tokens_map.json","model.safetensors"],max_workers=2,token=False)
    try: p=Path(snapshot_download(**args,local_files_only=True))
    except Exception: p=Path(snapshot_download(**args))
    if not all((p/n).is_file() for n in ("config.json","vocab.txt","model.safetensors")): p=Path(snapshot_download(**args))
    if sha(p/"model.safetensors")!=WEIGHT_SHA: raise ValueError("Base checkpoint checksum mismatch")
    return p
def set_trainable(model,opts):
    groups={"bert.embeddings.":opts["train_embeddings"],"bert.encoder.layer.0.":opts["train_block_0"],"bert.encoder.layer.1.":opts["train_block_1"],"bert.pooler.":opts["train_pooler"],"classifier.":True}
    counts={prefix.rstrip("."):{"parameters":0,"trainable":flag} for prefix,flag in groups.items()}
    for name,p in model.named_parameters():
        prefix=next((x for x in groups if name.startswith(x)),None)
        if prefix is None: raise ValueError("Unexpected parameter group: "+name)
        p.requires_grad_(groups[prefix]);counts[prefix.rstrip(".")]["parameters"]+=p.numel()
    if any(v["parameters"]==0 for v in counts.values()): raise ValueError("Missing expected parameter group")
    return counts

def train_pretrained(out,c,dataset,cache,progress=lambda _:None,cancel=lambda:False,device="cpu"):
    validate_device(device)
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    if not dataset: raise ValueError("Upload a dataset before pretrained adaptation")
    labels=dataset["labels"]; splits=dataset["splits"]
    if not 2<=len(labels)<=8 or sum(map(len,splits))>2000: raise ValueError("Dataset limit")
    opts=bert_settings(c)
    if type(c["epochs"]) is not int or not 1<=c["epochs"]<=4: raise ValueError("Pretrained epoch limit")
    torch.set_num_threads(1); torch.manual_seed(opts["seed"])
    path=base(cache)
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True,trust_remote_code=False)
    model,info=AutoModelForSequenceClassification.from_pretrained(path,num_labels=len(labels),classifier_dropout=opts["classifier_dropout"],id2label=dict(enumerate(labels)),label2id={v:i for i,v in enumerate(labels)},local_files_only=True,trust_remote_code=False,use_safetensors=True,output_loading_info=True)
    if model.config.model_type!="bert" or model.config.hidden_size!=128 or model.config.num_hidden_layers!=2 or model.config.num_attention_heads!=2 or model.config.intermediate_size!=512: raise ValueError("Unexpected base architecture")
    if set(info.get("missing_keys",[]))!={"classifier.weight","classifier.bias"} or info.get("mismatched_keys") or any(not k.startswith("cls.") for k in info.get("unexpected_keys",[])): raise ValueError("Pretrained backbone did not load as expected")
    model.to(device)
    groups=set_trainable(model,opts)
    initial=weights_hash(model); frozen={n:hashlib.sha256(p.detach().cpu().contiguous().numpy().tobytes()).hexdigest() for n,p in model.named_parameters() if not p.requires_grad}
    def batch(rows):
        x=tokenizer([r[0] for r in rows],padding=True,truncation=True,max_length=opts["sequence_length"],return_tensors="pt")
        return x.to(device),torch.tensor([r[1] for r in rows],dtype=torch.long,device=device)
    def evaluate(rows):
        model.eval(); pred=[]; truth=[]
        with torch.inference_mode():
            for i in range(0,len(rows),opts["batch_size"]):
                if cancel(): raise InterruptedError("Cancelled")
                x,y=batch(rows[i:i+opts["batch_size"]]); pred.extend(model(**x).logits.argmax(1).tolist()); truth.extend(y.tolist())
        return classification_metrics(torch.tensor(pred),torch.tensor(truth),len(labels))
    a,b,d=splits; baseline=evaluate(b); best=-1; selected=None; hist=[]; start=time.monotonic()
    opt=torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],lr=opts["learning_rate"],weight_decay=opts["weight_decay"])
    for epoch in range(c["epochs"]):
        model.train(); losses=[]
        for idx in torch.randperm(len(a)).split(opts["batch_size"]):
            if cancel(): raise InterruptedError("Cancelled")
            x,y=batch([a[i] for i in idx.tolist()]); opt.zero_grad(); loss=model(**x,labels=y).loss
            if not torch.isfinite(loss): raise RuntimeError("Non-finite loss")
            loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),1.0); opt.step(); losses.append(float(loss.detach()))
        val=evaluate(b); item={"epoch":epoch+1,"loss":sum(losses)/len(losses),"validation":val}; hist.append(item); progress(item)
        if val["macro_f1"]>best:
            best=val["macro_f1"]; selected={k:v.detach().clone() for k,v in model.state_dict().items()}
    model.load_state_dict(selected)
    for n,p in model.named_parameters():
        if n in frozen and hashlib.sha256(p.detach().cpu().contiguous().numpy().tobytes()).hexdigest()!=frozen[n]: raise RuntimeError("Frozen weight changed")
    trained=weights_hash(model)
    if trained==initial: raise RuntimeError("Training did not change weights")
    metrics={"task":"classification","labels":labels,"bert":opts,"sequence_length":opts["sequence_length"],"parameter_groups":groups,"frozen_parameters_verified":True,"initialization":"pretrained","base_model":MODEL_ID,"base_revision":REVISION,"base_weight_sha256":WEIGHT_SHA,"license":"Apache-2.0","method":"selective_fine_tune","parameters":sum(p.numel() for p in model.parameters()),"trainable_parameters":sum(p.numel() for p in model.parameters() if p.requires_grad),"initial_hash":initial,"trained_hash":trained,"baseline_validation":baseline,"test":evaluate(d),"history":hist,"seconds":round(time.monotonic()-start,3),"device":device,"fixture":"User dataset; held-out score does not prove real-world quality"}
    model.to("cpu"); model.save_pretrained(out,safe_serialization=True); tokenizer.save_pretrained(out)
    (out/"metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")
    (out/"labels.json").write_text(json.dumps(labels,ensure_ascii=False),encoding="utf-8")
    (out/"provenance.json").write_text(json.dumps({"source":MODEL_ID,"revision":REVISION,"license":"Apache-2.0","source_url":"https://huggingface.co/"+MODEL_ID+"/tree/"+REVISION,"modifications":"New classification head; selected trainable groups updated","trainable_groups":[k for k,v in groups.items() if v["trainable"]],"training_options":opts},indent=2),encoding="utf-8")
    shutil.copyfile(Path(__file__).parent/"resources"/"apache-2.0.txt",out/"LICENSE.txt")
    files={p.name:sha(p) for p in out.iterdir() if p.is_file()}
    if any(not n.endswith((".json",".txt",".safetensors")) for n in files) or "model.safetensors" not in files: raise ValueError("Unexpected export format")
    (out/"manifest.json").write_text(json.dumps({"schema_version":1,"engine":"hf_bert","sha256":files},indent=2),encoding="utf-8")
    return metrics
def predict_pretrained(out,text):
    out=Path(out); manifest=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
    if manifest.get("engine")!="hf_bert" or manifest.get("schema_version")!=1: raise ValueError("Wrong engine")
    entries=manifest["sha256"]
    allowed={"config.json","model.safetensors","tokenizer.json","tokenizer_config.json","special_tokens_map.json","vocab.txt","labels.json","metrics.json","provenance.json","added_tokens.json","LICENSE.txt"}
    if not {"config.json","model.safetensors","labels.json","metrics.json","provenance.json"}<=entries.keys() or not entries.keys()<=allowed: raise ValueError("Unexpected manifest")
    for n,d in entries.items():
        if sha(out/n)!=d: raise ValueError("Checksum mismatch")
    tokenizer=AutoTokenizer.from_pretrained(out,local_files_only=True,trust_remote_code=False)
    model,info=AutoModelForSequenceClassification.from_pretrained(out,local_files_only=True,trust_remote_code=False,use_safetensors=True,output_loading_info=True); model.eval()
    if info.get("missing_keys") or info.get("unexpected_keys") or info.get("mismatched_keys"): raise ValueError("Checkpoint reload mismatch")
    metrics=json.loads((out/"metrics.json").read_text(encoding="utf-8"))
    if weights_hash(model)!=metrics["trained_hash"]: raise ValueError("Reloaded weights differ from trained checkpoint")
    labels=json.loads((out/"labels.json").read_text(encoding="utf-8"))
    opts=bert_settings({"bert":metrics.get("bert")})
    with torch.inference_mode(): p=model(**tokenizer(text,truncation=True,max_length=opts["sequence_length"],return_tensors="pt")).logits.softmax(1)[0]
    return {"label":labels[int(p.argmax())],"scores":dict(zip(labels,p.tolist()))}
