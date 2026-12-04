"""Import only bounded Tensoraft notebook result bundles, never execute uploaded code."""
import hashlib,io,json,math,re,stat,time,zipfile
from pathlib import Path
import torch
from safetensors.torch import load as load_tensors,save_file
from . import engine
from .families import canonical_config,decoder_settings,OPTION_KEYS

MAX_ARCHIVE=24_000_000
MAX_EXPANDED=32_000_000
MAX_METADATA=2_000_000
MAX_WEIGHTS=20_000_000
COMMON={"manifest.json","metrics.json","config.json","model.safetensors"}
BERT_FILES={"tokenizer.json","tokenizer_config.json","special_tokens_map.json","vocab.txt","labels.json","provenance.json","added_tokens.json","LICENSE.txt"}
EXTRA={"notebook-provenance.json","README.txt","requirements-ml.txt","engine.py","encoder_spec.py",
       *("training-source/"+n for n in ("engine.py","encoder_spec.py","datasets.py","corpus.py","families.py","language_model.py","pretrained.py","resources/apache-2.0.txt"))}
ALLOWED=COMMON|BERT_FILES|{"vocab.json","recipe.json","generation_config.json"}|EXTRA
HEX=re.compile(r"^[a-f0-9]{64}$")

def decode(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out: raise ValueError("Duplicate JSON key")
            out[k]=v
        return out
    def invalid(_): raise ValueError("Non-finite JSON value")
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=invalid)

def sha(raw):return hashlib.sha256(raw).hexdigest()
def archive_files(blob):
    if not 1<=len(blob)<=MAX_ARCHIVE: raise ValueError("Archive size limit")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        entries=z.infolist()
        if not 1<=len(entries)<=32 or sum(x.file_size for x in entries)>MAX_EXPANDED:raise ValueError("Expanded archive limit")
        files={}
        for x in entries:
            name=x.filename
            if x.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) or name not in ALLOWED or name in files or x.is_dir() or stat.S_ISLNK(x.external_attr>>16) or x.flag_bits&1:raise ValueError("Unexpected or duplicate archive member")
            limit=MAX_WEIGHTS if name=="model.safetensors" else MAX_METADATA
            if x.file_size>limit:raise ValueError("Archive member size limit")
            with z.open(x) as f:raw=f.read(limit+1)
            if len(raw)!=x.file_size or len(raw)>limit:raise ValueError("Archive member size mismatch")
            files[name]=raw
    return files

def clean_config(c):
    if not isinstance(c,dict):raise ValueError("Invalid configuration")
    c=dict(c);c.pop("dataset_id",None);c.setdefault("method","scratch")
    if c["method"] not in OPTION_KEYS or not set(c)<={"method","width","heads","layers","epochs",OPTION_KEYS[c["method"]]}:raise ValueError("Unknown model configuration")
    return canonical_config(c)

def inspect_bundle(blob,cfg,revision,dataset_digest):
    files=archive_files(blob)
    if not COMMON|{"notebook-provenance.json"}<=files.keys():raise ValueError("Notebook provenance or model files missing")
    method=cfg.get("method","scratch");manifest=decode(files["manifest.json"]); entries=manifest["sha256"]
    expected_engine={"scratch":None,"scratch_lm":"scratch_lm","pretrained_bert":"hf_bert"}[method]
    required={"scratch":COMMON-{"manifest.json"}|{"vocab.json","labels.json"},"scratch_lm":COMMON-{"manifest.json"}|{"recipe.json","tokenizer.json"},"pretrained_bert":COMMON-{"manifest.json"}|{"labels.json","provenance.json","LICENSE.txt"}}[method]
    allowed=required|({"generation_config.json"} if method=="scratch_lm" else BERT_FILES if method=="pretrained_bert" else set())
    if manifest.get("schema_version")!=1 or manifest.get("engine")!=expected_engine or not isinstance(entries,dict) or not required<=entries.keys()<=allowed or set(files)-set(entries)-EXTRA-{"manifest.json"}:raise ValueError("Unexpected model manifest")
    for name,digest in entries.items():
        if not isinstance(digest,str) or not HEX.fullmatch(digest) or name not in files or sha(files[name])!=digest:raise ValueError("Artifact checksum mismatch")
    provenance=decode(files["notebook-provenance.json"])
    if provenance.get("schema_version")!=1 or provenance.get("trust")!="user_runner_reported" or type(provenance.get("revision")) is not int or provenance["revision"]!=revision or provenance.get("dataset_digest")!=dataset_digest or clean_config(provenance["config"])!=clean_config(cfg):raise ValueError("Notebook does not match the selected revision and dataset")
    sources=provenance.get("source_sha256")
    if not isinstance(sources,dict) or not sources or len(sources)>8 or "engine.py" not in sources:raise ValueError("Missing source provenance")
    for name,digest in sources.items():
        key="training-source/"+name
        if key not in EXTRA or key not in files or sha(files[key])!=digest:raise ValueError("Training source checksum mismatch")
    if {n for n in files if n.startswith("training-source/")}!={"training-source/"+n for n in sources}:raise ValueError("Unexpected training source")
    reported=decode(files["metrics.json"])
    if not isinstance(reported,dict) or not isinstance(reported.get("trained_hash"),str) or not HEX.fullmatch(reported["trained_hash"]):raise ValueError("Missing weight hash")
    return files,reported,provenance

def strict_weights(model,raw,tied=False):
    # SafeTensors bytes only, exact keys and dimensions against trusted architecture.
    state=load_tensors(raw);expected=model.state_dict()
    if tied and "lm_head.weight" not in state and "transformer.wte.weight" in state:state["lm_head.weight"]=state["transformer.wte.weight"]
    if set(state)!=set(expected):raise ValueError("Model tensor keys do not match")
    if tied and not torch.equal(state["lm_head.weight"],state["transformer.wte.weight"]):raise ValueError("Tied embeddings differ")
    for name,t in state.items():
        if t.shape!=expected[name].shape or t.dtype!=expected[name].dtype or not torch.isfinite(t).all():raise ValueError("Invalid tensor shape, dtype or values")
    model.load_state_dict(state,strict=True);model.eval()

def dump(path,name,value):
    (path/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")

def reevaluate(blob,out,cfg,revision,digest,dataset,cache):
    files,reported,provenance=inspect_bundle(blob,cfg,revision,digest)
    cfg=clean_config(cfg); method=cfg["method"];start=time.monotonic()
    labels=dataset["labels"] if dataset and method!="scratch_lm" else engine.LABELS
    splits=dataset["splits"] if dataset else engine.fixture()
    metrics={"initialization":"Reported pretrained" if method=="pretrained_bert" else "Reported scratch","history":[],"device":"cpu","provenance_trust":"user_runner_reported","evaluation_origin":"local_recomputed","archive_sha256":sha(blob),"reported_source_sha256":provenance["source_sha256"],"reported_device":provenance.get("device") if provenance.get("device") in ("cpu","cuda") else "unknown","fixture":"Imported model; training history and independence of the held-out data cannot be verified. Metrics recomputed locally."}
    if method=="scratch":
        if clean_config(decode(files["config.json"]))!=cfg or decode(files["labels.json"])!=labels:raise ValueError("Encoder config or labels mismatch")
        counts=engine.Counter(w for t,_ in splits[0] for w in engine.tokens(t))
        keep=sorted(counts,key=lambda w:(-counts[w],w))[:engine.MAX_VOCAB-2]
        vocab={"[PAD]":0,"[UNK]":1,**{w:i+2 for i,w in enumerate(sorted(keep))}}
        if decode(files["vocab.json"])!=vocab:raise ValueError("Vocabulary differs from local training split")
        opts=engine.encoder_settings(cfg); model=engine.Encoder(len(vocab),cfg,len(labels));strict_weights(model,files["model.safetensors"])
        def score(rows):
            pred=[];truth=[]
            for i in range(0,len(rows),opts["batch_size"]):
                batch=rows[i:i+opts["batch_size"]]
                logits=model(engine.encode([t for t,_ in batch],vocab,opts["sequence_length"]))
                if not torch.isfinite(logits).all():raise ValueError("Non-finite inference")
                pred.extend(logits.argmax(1).tolist());truth.extend(y for _,y in batch)
            return engine.classification_metrics(torch.tensor(pred),torch.tensor(truth),len(labels))
        metrics.update(task="classification",labels=labels,encoder=opts,sequence_length=opts["sequence_length"],vocab_size=len(vocab))
    elif method=="scratch_lm":
        from . import language_model as lm
        if not dataset or clean_config(decode(files["recipe.json"]))!=cfg:raise ValueError("Decoder recipe mismatch")
        d=decoder_settings(cfg); tok=lm.tokenizer_from_train(splits[0])
        # Rebuild the tokenizer from trusted local data, not an uploaded tokenizer parser.
        if decode(files["tokenizer.json"])!=json.loads(tok.to_str()):raise ValueError("Tokenizer differs from local training split or library version")
        n=tok.get_vocab_size();context=d["context_length"]
        model=lm.GPT2LMHeadModel(lm.GPT2Config(vocab_size=n,n_positions=context,n_embd=cfg["width"],n_layer=cfg["layers"],n_head=cfg["heads"],n_inner=cfg["width"]*d["ffn_multiplier"],activation_function=d["activation"],pad_token_id=lm.PAD,bos_token_id=lm.BOS,eos_token_id=lm.EOS,resid_pdrop=0.,embd_pdrop=0.,attn_pdrop=0.,use_cache=False))
        strict_weights(model,files["model.safetensors"],tied=True)
        def score(rows):
            loss=0.;targets=0
            for x in lm.batches_for(rows,tok,context).split(d["batch_size"]):
                count=int(x[:,1:].ne(lm.PAD).sum());item=model(**lm.batch_args(x)).loss
                if not torch.isfinite(item):raise ValueError("Non-finite evaluation loss")
                targets+=count;loss+=float(item)*count
            avg=loss/targets;return {"loss":avg,"perplexity":math.exp(min(avg,80)),"count":targets}
        metrics.update(task="causal_lm",decoder=d,context_length=context,vocab_size=n)
    else:
        from . import pretrained as bert
        from transformers import BertConfig,BertForSequenceClassification,AutoTokenizer
        if not dataset or decode(files["labels.json"])!=labels:raise ValueError("BERT labels mismatch")
        opts=engine.bert_settings(cfg)
        path=Path(cache)/("models--"+bert.MODEL_ID.replace("/","--"))/"snapshots"/bert.REVISION
        if not (path/"model.safetensors").is_file() or bert.sha(path/"model.safetensors")!=bert.WEIGHT_SHA:raise ValueError("Pinned BERT checkpoint must already be cached locally")
        tok=AutoTokenizer.from_pretrained(path,local_files_only=True,trust_remote_code=False)
        # Transformers versions may save tokenizer.json instead of vocab.txt.
        # Compare vocabulary against the trusted cached tokenizer; never load the uploaded one.
        if "tokenizer.json" in files:
            remote=decode(files["tokenizer.json"])
            if remote["model"]["type"]!="WordPiece" or remote["model"]["vocab"]!=tok.get_vocab():raise ValueError("BERT vocabulary mismatch")
            local=json.loads(tok.backend_tokenizer.to_str())
            for part in ("normalizer","pre_tokenizer","post_processor","decoder","added_tokens"):
                if remote.get(part)!=local.get(part):raise ValueError("BERT tokenizer settings mismatch")
        elif "vocab.txt" not in files or files["vocab.txt"].decode("utf-8").splitlines()!=(path/"vocab.txt").read_text(encoding="utf-8").splitlines():raise ValueError("BERT vocabulary mismatch")
        model=BertForSequenceClassification(BertConfig(vocab_size=30522,hidden_size=128,num_hidden_layers=2,num_attention_heads=2,intermediate_size=512,max_position_embeddings=512,type_vocab_size=2,num_labels=len(labels),classifier_dropout=opts["classifier_dropout"],id2label=dict(enumerate(labels)),label2id={v:i for i,v in enumerate(labels)}))
        strict_weights(model,files["model.safetensors"]);groups=bert.set_trainable(model,opts)
        def score(rows):
            pred=[];truth=[]
            for i in range(0,len(rows),opts["batch_size"]):
                batch=rows[i:i+opts["batch_size"]]
                x=tok([t for t,_ in batch],padding=True,truncation=True,max_length=opts["sequence_length"],return_tensors="pt")
                logits=model(**x).logits
                if not torch.isfinite(logits).all():raise ValueError("Non-finite inference")
                pred.extend(logits.argmax(1).tolist());truth.extend(y for _,y in batch)
            return engine.classification_metrics(torch.tensor(pred),torch.tensor(truth),len(labels))
        metrics.update(task="classification",labels=labels,bert=opts,sequence_length=opts["sequence_length"],parameter_groups=groups,base_model=bert.MODEL_ID,base_revision=bert.REVISION,license="Apache-2.0")
    trained=engine.weights_hash(model)
    if trained!=reported["trained_hash"]:raise ValueError("Reloaded weight hash differs from notebook")
    with torch.inference_mode():metrics.update(test=score(splits[2]),validation=score(splits[1]))
    metrics.update(parameters=sum(p.numel() for p in model.parameters()),trainable_parameters=sum(p.numel() for p in model.parameters() if p.requires_grad),trained_hash=trained,seconds=round(time.monotonic()-start,3))
    out.mkdir(parents=True,exist_ok=False)
    if method=="scratch":
        dump(out,"config.json",cfg);dump(out,"vocab.json",vocab);dump(out,"labels.json",labels)
        save_file({k:v.detach().contiguous() for k,v in model.state_dict().items()},str(out/"model.safetensors"))
    elif method=="scratch_lm":
        model.save_pretrained(out,safe_serialization=True);tok.save(str(out/"tokenizer.json"));dump(out,"recipe.json",cfg)
    else:
        model.save_pretrained(out,safe_serialization=True);tok.save_pretrained(out);dump(out,"labels.json",labels)
        dump(out,"provenance.json",{"source":bert.MODEL_ID,"revision":bert.REVISION,"license":"Apache-2.0","trust":"user_runner_reported","note":"Claimed base; training process not attested."})
        (out/"LICENSE.txt").write_bytes((Path(bert.__file__).parent/"resources"/"apache-2.0.txt").read_bytes())
    dump(out,"metrics.json",metrics)
    entries={p.name:engine.sha(p) for p in out.iterdir() if p.is_file()}
    manifest={"schema_version":1,"sha256":entries}
    if method!="scratch":manifest["engine"]="scratch_lm" if method=="scratch_lm" else "hf_bert"
    dump(out,"manifest.json",manifest)
    # Use the ordinary trusted reload path before making the run available.
    if method=="scratch":engine.predict(out,"test input")
    elif method=="scratch_lm":lm.generate_lm(out,"test input",max_new_tokens=2)
    else:bert.predict_pretrained(out,"test input")
    return metrics
