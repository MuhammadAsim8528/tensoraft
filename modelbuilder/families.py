"""Canonical local model families and design limits."""
from typing import Literal
from pydantic import BaseModel,Field,ConfigDict
from importlib.util import find_spec
from .engine import validate

Method=Literal["scratch","pretrained_bert","scratch_lm"]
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
 "pretrained_bert":{"name":"BERT-Tiny","task":"Text classification","initialization":"Pretrained weights","dataset_format":"classification","requires_dataset":True,"notebook":False,"dependencies":["transformers","huggingface_hub"],"description":"Adapt the final encoder block, pooler and classification head of a pinned English checkpoint."},
 "scratch_lm":{"name":"Custom causal decoder","task":"Text generation","initialization":"Random weights","dataset_format":"corpus","requires_dataset":True,"notebook":False,"dependencies":["transformers","tokenizers"],"description":"Train a byte-level BPE tokenizer and a small GPT-style causal decoder from random weights."}
}

def family(config):
    return FAMILIES[config.get("method","scratch")]

def catalog():
    return [{"id":key,**value,"dependencies_present":all(find_spec(n) is not None for n in value["dependencies"])} for key,value in FAMILIES.items()]

def validate_spec(config):
    validate(config)
    spec=family(config)
    if config.get("method")=="pretrained_bert" and config["epochs"]>4:
        raise ValueError("Pretrained CPU route supports at most four epochs")
    if config.get("method")=="scratch_lm": decoder_settings(config)
    elif config.get("decoder") is not None: raise ValueError("Decoder settings only apply to the causal model")
    return spec

def canonical_config(config):
    validate_spec(config)
    result=dict(config)
    if result.get("method")=="scratch_lm": result["decoder"]=decoder_settings(result)
    return result

def preview(config):
    config=canonical_config(config)
    spec=family(config)
    w=config["width"]; l=config["layers"]
    params=None
    if config.get("method")=="scratch_lm":
        # GPT2: token + position embeddings, two LN per block, final LN, tied head.
        d=config["decoder"]; ratio=d["ffn_multiplier"]
        params=(512+d["context_length"])*w+l*((4+2*ratio)*w*w+(9+ratio)*w)+2*w
    return {"config":config,"family":spec,"estimated_max_parameters":params,
            "steps":["Validate data and hold out documents before training","Initialize model from selected family","Train with a bounded local job","Select checkpoint using validation data","Evaluate held-out test data and reload exported weights"],
            "limitations":["CPU-only local runner","No automatic AI research or prompt interpretation","Quality depends on dataset and compute; no general-purpose intelligence guarantee"]}
