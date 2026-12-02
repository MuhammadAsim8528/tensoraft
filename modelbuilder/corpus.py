"""Bounded document-level split for scratch causal language modeling."""
import hashlib,json,random

MAX_CORPUS_BYTES=32768
MAX_DOCUMENT_BYTES=1000
SPECIAL=("[PAD]","[BOS]","[EOS]")

def prepare_corpus(text):
    if len(text.encode("utf-8"))>MAX_CORPUS_BYTES:
        raise ValueError("Corpus exceeds 32 KiB")
    unique={}; duplicates=0
    for line in text.lstrip("\ufeff").splitlines():
        doc=line.strip()
        if not doc: continue
        if len(doc.encode("utf-8"))>MAX_DOCUMENT_BYTES:
            raise ValueError("A document exceeds 1,000 UTF-8 bytes; split it into distinct documents")
        if any(token in doc for token in SPECIAL):
            raise ValueError("Reserved tokenizer marker found in corpus")
        key=" ".join(doc.casefold().split())
        if key in unique: duplicates+=1; continue
        unique[key]=doc
    if not 15<=len(unique)<=256:
        raise ValueError("Need 15–256 distinct nonempty documents, one per line")
    docs=[unique[k] for k in sorted(unique)]
    random.Random(41).shuffle(docs)
    n=max(3,len(docs)//5)
    splits=[docs[:-2*n],docs[-2*n:-n],docs[-n:]]
    payload={"schema_version":1,"format":"corpus","splits":splits,"counts":[len(x) for x in splits],"duplicates_removed":duplicates,"utf8_bytes":sum(len(t.encode("utf-8")) for t in docs)}
    raw=json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode("utf-8")
    return payload,raw,hashlib.sha256(raw).hexdigest()
