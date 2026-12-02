"""Real, bounded GPT-style causal LM; no pretrained weights or network calls."""
import hashlib,json,math,time
from pathlib import Path
import torch
from tokenizers import Tokenizer,models,pre_tokenizers,decoders,trainers
from transformers import GPT2Config,GPT2LMHeadModel
from .engine import weights_hash,validate,validate_device
from .corpus import SPECIAL
from .families import decoder_settings

VOCAB_CAP=512
PAD,BOS,EOS=0,1,2
REQUIRED={"config.json","model.safetensors","tokenizer.json","metrics.json","recipe.json"}
ALLOWED=REQUIRED|{"generation_config.json"}

def digest(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def tokenizer_from_train(documents):
    tok=Tokenizer(models.BPE())
    tok.pre_tokenizer=pre_tokenizers.ByteLevel(add_prefix_space=False)
    tok.decoder=decoders.ByteLevel()
    tok.train_from_iterator(documents,trainer=trainers.BpeTrainer(vocab_size=VOCAB_CAP,min_frequency=2,special_tokens=list(SPECIAL),initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),show_progress=False))
    if tuple(tok.token_to_id(x) for x in SPECIAL)!=(PAD,BOS,EOS):
        raise ValueError("Invalid special token mapping")
    return tok

def batches_for(documents,tok,context):
    rows=[]
    for doc in documents:
        ids=[BOS]+tok.encode(doc,add_special_tokens=False).ids+[EOS]
        # One-token overlap keeps boundary targets without mixing documents.
        for start in range(0,len(ids)-1,context-1):
            part=ids[start:start+context]; rows.append(part+[PAD]*(context-len(part)))
    if not rows: raise ValueError("Empty token split")
    return torch.tensor(rows,dtype=torch.long)

def batch_args(x):
    mask=x.ne(PAD)
    return {"input_ids":x,"attention_mask":mask.long(),"labels":x.masked_fill(~mask,-100),"use_cache":False}

def train_lm(out,c,dataset,progress=lambda _:None,cancel=lambda:False,device="cpu"):
    validate(c); validate_device(device)
    if not dataset or dataset.get("format")!="corpus": raise ValueError("Import a text corpus")
    if c.get("method")!="scratch_lm": raise ValueError("Wrong model family")
    if cancel(): raise InterruptedError("Cancelled")
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    d=decoder_settings(c); context=d["context_length"]; batch=d["batch_size"]
    torch.set_num_threads(1); torch.manual_seed(d["seed"])
    train_docs,val_docs,test_docs=dataset["splits"]
    tok=tokenizer_from_train(train_docs)
    n=tok.get_vocab_size()
    train,val,test=[batches_for(docs,tok,context).to(device) for docs in (train_docs,val_docs,test_docs)]
    config=GPT2Config(vocab_size=n,n_positions=context,n_embd=c["width"],n_layer=c["layers"],n_head=c["heads"],n_inner=c["width"]*d["ffn_multiplier"],activation_function=d["activation"],pad_token_id=PAD,bos_token_id=BOS,eos_token_id=EOS,resid_pdrop=0.,embd_pdrop=0.,attn_pdrop=0.,use_cache=False)
    model=GPT2LMHeadModel(config).to(device)
    initial=weights_hash(model)
    opt=torch.optim.AdamW(model.parameters(),lr=d["learning_rate"])
    def evaluate(rows):
        model.eval(); loss=0.; targets=0
        with torch.inference_mode():
            for x in rows.split(batch):
                if cancel(): raise InterruptedError("Cancelled")
                count=int(x[:,1:].ne(PAD).sum())
                item=model(**batch_args(x)).loss
                if not torch.isfinite(item): raise RuntimeError("Non-finite evaluation loss")
                targets+=count; loss+=float(item)*count
        avg=loss/targets
        return {"loss":avg,"perplexity":math.exp(min(avg,80)),"count":targets}
    baseline=evaluate(val); history=[]; best=float("inf"); checkpoint=None; start=time.monotonic()
    for epoch in range(c["epochs"]):
        model.train(); losses=[]
        for idx in torch.randperm(len(train),device=device).split(batch):
            if cancel(): raise InterruptedError("Cancelled")
            opt.zero_grad()
            loss=model(**batch_args(train[idx])).loss
            if not torch.isfinite(loss): raise RuntimeError("Non-finite training loss")
            loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),1.0); opt.step()
            losses.append(float(loss.detach()))
        v=evaluate(val); item={"epoch":epoch+1,"loss":sum(losses)/len(losses),"validation":v}; history.append(item); progress(item)
        if v["loss"]<best:
            best=v["loss"]; checkpoint={k:t.detach().clone() for k,t in model.state_dict().items()}
    model.load_state_dict(checkpoint)
    final=weights_hash(model)
    if final==initial: raise RuntimeError("Weights did not change")
    metrics={"task":"causal_lm","initialization":"random","parameters":sum(p.numel() for p in model.parameters()),"vocab_size":n,"context_length":context,"decoder":d,"dataset_digest":hashlib.sha256(json.dumps(dataset,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest(),"initial_hash":initial,"trained_hash":final,"baseline_validation":baseline,"test":evaluate(test),"history":history,"seconds":round(time.monotonic()-start,3),"device":device,"fixture":"Held-out document token metrics; tiny model, not a general-purpose assistant."}
    model.to("cpu"); model.save_pretrained(out,safe_serialization=True)
    tok.save(str(out/"tokenizer.json"))
    for name,obj in (("metrics.json",metrics),("recipe.json",c)):
        (out/name).write_text(json.dumps(obj,indent=2),encoding="utf-8")
    names={p.name for p in out.iterdir() if p.is_file()}
    if not REQUIRED<=names<=ALLOWED: raise ValueError("Unexpected model export files")
    (out/"manifest.json").write_text(json.dumps({"schema_version":1,"engine":"scratch_lm","sha256":{n:digest(out/n) for n in sorted(names)}},indent=2),encoding="utf-8")
    return metrics

def verified_model(out):
    out=Path(out); manifest=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
    entries=manifest["sha256"]
    if manifest.get("engine")!="scratch_lm" or manifest.get("schema_version")!=1 or not REQUIRED<=set(entries)<=ALLOWED:
        raise ValueError("Unexpected model manifest")
    for n,sha in entries.items():
        p=out/n
        if p.stat().st_size>8_000_000 or digest(p)!=sha: raise ValueError("Artifact checksum or size mismatch")
    recipe=validate(json.loads((out/"recipe.json").read_text(encoding="utf-8")))
    config=json.loads((out/"config.json").read_text(encoding="utf-8"))
    d=decoder_settings(recipe)
    if config.get("model_type")!="gpt2" or any(config.get(k)!=v for k,v in {"n_embd":recipe["width"],"n_layer":recipe["layers"],"n_head":recipe["heads"],"n_positions":d["context_length"],"n_inner":recipe["width"]*d["ffn_multiplier"],"activation_function":d["activation"]}.items()) or not 259<=config.get("vocab_size",0)<=VOCAB_CAP:
        raise ValueError("Unexpected model architecture")
    tok=Tokenizer.from_file(str(out/"tokenizer.json"))
    if tok.get_vocab_size()!=config["vocab_size"] or tuple(tok.token_to_id(x) for x in SPECIAL)!=(PAD,BOS,EOS): raise ValueError("Tokenizer mismatch")
    model,info=GPT2LMHeadModel.from_pretrained(out,local_files_only=True,use_safetensors=True,output_loading_info=True)
    if info.get("missing_keys") or info.get("mismatched_keys") or info.get("unexpected_keys"): raise ValueError("Checkpoint reload mismatch")
    metrics=json.loads((out/"metrics.json").read_text(encoding="utf-8"))
    if weights_hash(model)!=metrics["trained_hash"]: raise ValueError("Reloaded weights differ from trained checkpoint")
    model.eval()
    return model,tok,entries

def generate_lm(out,text,max_new_tokens=16,temperature=0.,seed=42):
    if not 1<=max_new_tokens<=32 or not (temperature==0 or .05<=temperature<=2) or not 0<=seed<=2**31-1: raise ValueError("Invalid generation limits")
    model,tok,_=verified_model(out)
    encoded=tok.encode(text,add_special_tokens=False).ids
    room=model.config.n_positions-max_new_tokens
    prefix=([BOS]+encoded)[-room:]; truncated=len(encoded)+1>room
    ids=torch.tensor([prefix],dtype=torch.long)
    emitted=[]; generator=torch.Generator().manual_seed(seed)
    with torch.inference_mode():
        for _ in range(max_new_tokens):
            logits=model(input_ids=ids,use_cache=False).logits[0,-1].float()
            logits[PAD]=logits[BOS]=-float("inf")
            nxt=int(torch.argmax(logits)) if temperature==0 else int(torch.multinomial((logits/temperature).softmax(-1),1,generator=generator))
            if nxt==EOS: break
            emitted.append(nxt); ids=torch.cat([ids,torch.tensor([[nxt]])],dim=1)
    return {"kind":"generation","continuation":tok.decode(emitted,skip_special_tokens=True),"generated_tokens":len(emitted),"prompt_truncated":truncated,"stop_reason":"eos" if len(emitted)<max_new_tokens else "length"}
