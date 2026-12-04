"""Canonical local model families and design limits."""
from typing import Literal,get_args
from pydantic import BaseModel,Field,ConfigDict
from importlib.util import find_spec
from .encoder_spec import canonical_encoder,validate,encoder_settings,bert_settings,MAX_VOCAB,TOP_CHOICES,ENCODER_CHOICES,BLOCK_CHOICES,BLOCK_DEFAULT,BERT_CHOICES

Method=Literal["scratch","pretrained_bert","scratch_lm"]
OPTION_KEYS={"scratch":"encoder","pretrained_bert":"bert","scratch_lm":"decoder"}
class DecoderOptions(BaseModel):
    model_config=ConfigDict(extra="forbid")
    context_length:Literal[64,128]=64
    ffn_multiplier:Literal[2,4]=4
    activation:Literal["gelu_new","relu","silu"]="gelu_new"
    batch_size:Literal[4,8]=8
    learning_rate:Literal[0.001,0.003]=0.003
    seed:int=Field(default=42,ge=0,le=2147483647)

def decoder_settings(config):
    return DecoderOptions.model_validate(config.get("decoder") or {}).model_dump()
FAMILIES={
 "scratch":{"name":"Custom encoder","task":"Text classification","initialization":"Random weights","dataset_format":"classification","requires_dataset":False,"notebook":True,"dependencies":[],"description":"Train a compact transformer encoder and a classification head using labeled text."},
 "pretrained_bert":{"name":"BERT-Tiny","task":"Text classification","initialization":"Pretrained weights","dataset_format":"classification","requires_dataset":True,"notebook":True,"dependencies":["transformers","huggingface_hub"],"description":"Adapt selected embeddings, encoder blocks and pooler of a pinned English checkpoint; train the classification head."},
 "scratch_lm":{"name":"Custom causal decoder","task":"Text generation","initialization":"Random weights","dataset_format":"corpus","requires_dataset":True,"notebook":True,"dependencies":["transformers","tokenizers"],"description":"Train a byte-level BPE tokenizer and a small GPT-style causal decoder from random weights."}
}

def family(config):
    return FAMILIES[config.get("method","scratch")]

def catalog():
    rows=[]
    for key,value in FAMILIES.items():
        defaults=canonical_config({"method":key,"width":32,"heads":4,"layers":1,"epochs":4 if key=="pretrained_bert" else 8})
        top=TOP_CHOICES if key!="pretrained_bert" else {"epochs":tuple(range(1,5))}
        if key=="scratch": design={"option_key":"encoder","choices":ENCODER_CHOICES,"block_choices":BLOCK_CHOICES,"block_default":BLOCK_DEFAULT,"vocab_cap":MAX_VOCAB}
        elif key=="pretrained_bert": design={"option_key":"bert","choices":BERT_CHOICES,"fixed":{"width":128,"heads":2,"layers":2,"ffn_width":512,"vocab_size":30522}}
        else: design={"option_key":"decoder","choices":{k:get_args(v.annotation) for k,v in DecoderOptions.model_fields.items() if k!="seed"}}
        rows.append({"id":key,**value,"defaults":defaults,"design":{"top_choices":top,**design},"dependencies_present":all(find_spec(n) is not None for n in value["dependencies"])})
    return rows

def validate_spec(config):
    validate(config)
    spec=family(config)
    if config.get("method")=="pretrained_bert" and config["epochs"]>4:
        raise ValueError("Pretrained CPU route supports at most four epochs")
    method=config.get("method","scratch")
    for option,owner,validator in (("decoder","scratch_lm",decoder_settings),("encoder","scratch",encoder_settings),("bert","pretrained_bert",bert_settings)):
        if method==owner: validator(config)
        elif config.get(option) is not None: raise ValueError(option+" settings do not belong to this model family")
    return spec

def canonical_config(config):
    validate_spec(config)
    result=dict(config)
    method=result.get("method","scratch")
    if method=="scratch_lm": result["decoder"]=decoder_settings(result)
    elif method=="scratch":
        clean=canonical_encoder({k:v for k,v in result.items() if k!="dataset_id"})
        result["encoder"]=clean["encoder"]
    else: result["bert"]=bert_settings(result)
    return result

def preserve_options(new,previous):
    """Legacy full-spec clients without new nested settings must not reset them."""
    validate_spec(new)
    result=dict(new); method=result.get("method","scratch")
    if method==previous.get("method","scratch"):
        key=OPTION_KEYS[method]
        if key not in result and previous.get(key) is not None:
            result[key]=dict(previous[key])
            if method=="scratch":
                blocks=encoder_settings(previous)["blocks"]
                result[key]["blocks"]=[blocks[i] if i<len(blocks) else dict(BLOCK_DEFAULT) for i in range(result["layers"])]
    return canonical_config(result)

def preview(config):
    config=canonical_config(config)
    spec=family(config)
    w=config["width"]; l=config["layers"]
    params=None; trainable=None
    if config.get("method","scratch")=="scratch":
        e=config["encoder"]
        params=(MAX_VOCAB+e["sequence_length"])*w+sum((4+2*b["ffn_multiplier"])*w*w+(9+b["ffn_multiplier"])*w for b in e["blocks"])+8*(w+1)
        trainable=params
    elif config.get("method")=="pretrained_bert":
        # 30,522 WordPiece tokens, 512 learned positions, 2 token types, 2 layers, FFN 512, pooler.
        e=config["bert"]; w=128; embedding=(30522+512+2)*w+2*w
        block=(4+2*4)*w*w+(9+4)*w; pool=w*w+w; head=8*(w+1)
        params=embedding+2*block+pool+head
        trainable=embedding*e["train_embeddings"]+block*(e["train_block_0"]+e["train_block_1"])+pool*e["train_pooler"]+head
    if config.get("method")=="scratch_lm":
        # GPT2: token + position embeddings, two LN per block, final LN, tied head.
        d=config["decoder"]; ratio=d["ffn_multiplier"]
        params=(512+d["context_length"])*w+l*((4+2*ratio)*w*w+(9+ratio)*w)+2*w
        trainable=params
    return {"config":config,"family":spec,"estimated_max_parameters":params,"estimated_max_trainable_parameters":trainable,
            "steps":["Validate data and hold out documents before training","Initialize model from selected family","Train with a bounded local job","Select checkpoint using validation data","Evaluate held-out test data and reload exported weights"],
            "limitations":["CPU-only local runner","No automatic AI research or prompt interpretation","Quality depends on dataset and compute; no general-purpose intelligence guarantee"]}
