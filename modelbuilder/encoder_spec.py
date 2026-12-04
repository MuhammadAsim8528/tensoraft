"""Pure architecture validation shared by local and cloud runtimes."""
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


def canonical_encoder(config):
    if not isinstance(config,dict) or set(config)-{"method","width","heads","layers","epochs","encoder"}:
        raise ValueError("Unknown encoder configuration")
    if config.get("method","scratch")!="scratch":raise ValueError("Unsupported model family")
    if not {"width","heads","layers","epochs"}<=config.keys():raise ValueError("Incomplete encoder configuration")
    validate(config)
    return {**config,"method":"scratch","encoder":encoder_settings(config)}
