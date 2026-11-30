"""Small, deterministic dataset ingestion for local text classification."""
import csv, io, random, re, json, hashlib
from collections import defaultdict
MAX_CSV_BYTES=1_000_000
def normalize(text):
    return " ".join("[NUM]" if w.isdigit() else w for w in re.findall(r"[^\W_]+",text.casefold()))
def prepare(csv_text):
    if len(csv_text.encode("utf-8"))>MAX_CSV_BYTES: raise ValueError("CSV exceeds 1 MB")
    reader=csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")),strict=True)
    if reader.fieldnames!=["text","label"]: raise ValueError("CSV header must be exactly text,label")
    groups={}; duplicates=0
    for i,row in enumerate(reader):
        if i>=2000: raise ValueError("Maximum 2,000 input rows")
        if None in row or row["text"] is None or row["label"] is None: raise ValueError("Malformed CSV row")
        text=row["text"].strip(); label=row["label"].strip()
        if not 1<=len(text)<=2000 or not 1<=len(label)<=60: raise ValueError("Invalid text or label length")
        key=normalize(text)
        if not key: raise ValueError("Text contains no supported tokens")
        if key in groups:
            if groups[key][1]!=label: raise ValueError("Conflicting labels for equivalent text")
            duplicates+=1; continue
        groups[key]=(text,label)
    by=defaultdict(list)
    for key,value in sorted(groups.items()): by[value[1]].append(value[0])
    labels=sorted(by)
    if not 2<=len(labels)<=8 or min(map(len,by.values()))<10: raise ValueError("Need 2–8 labels and 10 distinct examples per label")
    splits=[[],[],[]]; rng=random.Random(41)
    for i,label in enumerate(labels):
        texts=by[label]; rng.shuffle(texts)
        n=max(2,len(texts)//5); cut=len(texts)-2*n
        for split,part in zip(splits,(texts[:cut],texts[cut:cut+n],texts[cut+n:])):
            split.extend((t,i) for t in part)
    for split in splits: rng.shuffle(split)
    payload={"schema_version":1,"labels":labels,"splits":splits,"duplicates_removed":duplicates,"counts":[len(x) for x in splits]}
    raw=json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode("utf-8")
    return payload,raw,hashlib.sha256(raw).hexdigest()
