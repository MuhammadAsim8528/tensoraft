"""Bounded authenticated cloud workflows. Embedded in the Lambda handler by template.py."""
import base64
import json
import os
import time
import uuid
import boto3
from boto3.dynamodb.conditions import Key
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError
import binascii
import hashlib
import io
import re
import stat
import zipfile
import zlib
from decimal import Decimal

MAX_RESULT = 2_000_000
MAX_EXPANDED = 8_000_000
RESULT_FILES = {"config.json","vocab.json","labels.json","metrics.json","model.safetensors"}
EXTRA_FILES = {"manifest.json","notebook-provenance.json","requirements-ml.txt","README.txt","engine.py","encoder_spec.py","training-source/engine.py","training-source/encoder_spec.py","training-source/datasets.py"}
HEX = re.compile(r"^[0-9a-f]{64}$")

def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def reply(code, body):
    return {"statusCode":code,"headers":{"content-type":"application/json","cache-control":"no-store","x-content-type-options":"nosniff","referrer-policy":"no-referrer"},"body":json.dumps(body,ensure_ascii=False)}

def problem(code, message):
    return reply(code, {"detail":message})

def parse_uuid(value):
    if not isinstance(value,str):raise ValueError("Invalid ID")
    return str(uuid.UUID(value))

def strict_json(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError("Duplicate key")
            out[k]=v
        return out
    def bad(_):raise ValueError("Invalid number")
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=bad)

def json_body(event,keys):
    raw=event.get("body") or ""
    if not isinstance(raw,str) or event.get("isBase64Encoded") or len(raw.encode("utf-8"))>12000:
        raise ValueError("Invalid request body")
    value=strict_json(raw)
    if not isinstance(value,dict) or set(value)-set(keys):
        raise ValueError("Unknown request fields")
    return value

def revision(value):
    if type(value) is not int or not 1<=value<=2147483646:
        raise ValueError("Invalid revision")
    return value

def conditional(exc):
    return exc.response.get("Error",{}).get("Code")=="ConditionalCheckFailedException"

def project_view(row):
    return {**{k:(int(row[k]) if k=="revision" else row[k]) for k in ("id","title","objective","revision","created")},"status":row.get("status","active"),"updated":row.get("updated",row["created"]),"dataset":strict_json(row["dataset_receipt"]) if row.get("dataset_receipt") else None}

def run_view(row):
    d={k:row[k] for k in ("id","project_id","project_revision","state","provider","created","recipe_sha256")}
    d["project_revision"]=int(d["project_revision"])
    d["config"]=strict_json(row["recipe_config"])
    d["dataset_digest"]=row.get("dataset_digest")
    for k in ("worker_epoch","worker_attempt","worker_lease_until","worker_deadline","worker_failure","worker_result_sha256"):
        if k in row:d[k]=int(row[k]) if isinstance(row[k],Decimal) else row[k]
    if row.get("worker_progress"):d["worker_progress"]={k:int(v) for k,v in row["worker_progress"].items()}
    for k in ("artifact_sha256","artifact_size","updated"):
        if k in row:d[k]=int(row[k]) if k=="artifact_size" else row[k]
    return d

MAX_PROJECTS=100
MAX_RUNS=100
def av(values):
    serializer=TypeSerializer()
    return {k:serializer.serialize(v) for k,v in values.items()}
def transaction(items):
    boto3.client("dynamodb").transact_write_items(TransactItems=items)
def tx_conflict(exc):
    return exc.response.get("Error",{}).get("Code")=="TransactionCanceledException"
def create_project_transaction(table_name,row):
    transaction([
        {"Update":{"TableName":table_name,"Key":av({"owner":row["owner"],"id":"~quota"}),"UpdateExpression":"ADD #n :one","ConditionExpression":"attribute_not_exists(#n) OR #n < :max","ExpressionAttributeNames":{"#n":"project_count"},"ExpressionAttributeValues":av({":one":1,":max":MAX_PROJECTS})}},
        {"Put":{"TableName":table_name,"Item":av(row),"ConditionExpression":"attribute_not_exists(#id)","ExpressionAttributeNames":{"#id":"id"}}},
    ])
def create_run_transaction(owner,pid,rev,item):
    transaction([
        {"Update":{"TableName":os.environ["PROJECT_TABLE"],"Key":av({"owner":owner,"id":pid}),"UpdateExpression":"ADD #n :one","ConditionExpression":"revision=:rev AND (attribute_not_exists(#s) OR #s=:active) AND (attribute_not_exists(#n) OR #n < :max)","ExpressionAttributeNames":{"#n":"run_count","#s":"status"},"ExpressionAttributeValues":av({":one":1,":rev":rev,":active":"active",":max":MAX_RUNS})}},
        {"Put":{"TableName":os.environ["RUN_TABLE"],"Item":av(item),"ConditionExpression":"attribute_not_exists(#id)","ExpressionAttributeNames":{"#id":"id"}}},
    ])

def page_key(event,key_fields):
    query=event.get("queryStringParameters") or {}
    if set(query)-{"cursor"}:raise ValueError("Invalid query parameter")
    cursor=query.get("cursor")
    return {"ExclusiveStartKey":{**key_fields,"id":parse_uuid(cursor)}} if cursor else {}

def page_response(result,field,view):
    next_key=result.get("LastEvaluatedKey")
    items=result.get("Items",[])
    return {field:[view(row) for row in items if row.get("id")!="~quota"],"truncated":bool(next_key),"next_cursor":next_key["id"] if next_key and next_key["id"]!="~quota" else None}

def project_row(table,owner,pid):
    return table.get_item(Key={"owner":owner,"id":pid},ConsistentRead=True).get("Item")

def job_key(owner,pid,rid):
    return {"scope":owner+"#"+pid,"id":rid}

def recipe_bytes():
    return zlib.decompress(base64.b64decode(NOTEBOOK_Z))

def bind_recipe(pid,rid,rev,config=None,dataset_digest=None):
    nb=strict_json(recipe_bytes())
    cfg=canonical_encoder(config if config is not None else NOTEBOOK_CONFIG)
    cell=next(c for c in nb["cells"] if c["cell_type"]=="code" and "".join(c["source"]).startswith("CONFIG = "))
    text="".join(cell["source"])
    _,sep,tail=text.partition("\nEXPECTED_DIGEST = ")
    if not sep:raise RuntimeError("Notebook configuration anchor missing")
    _,sep2,rest=tail.partition("\nREVISION = ")
    if not sep2:raise RuntimeError("Notebook dataset anchor missing")
    cell["source"]=("CONFIG = "+repr(cfg)+sep+repr(dataset_digest)+sep2+rest).splitlines(True)
    binding={"cloud_project_id":pid,"cloud_run_id":rid,"cloud_project_revision":rev}
    nb["metadata"]["tensoraft"].update(binding)
    cell=next(c for c in reversed(nb["cells"]) if c["cell_type"]=="code")
    code="".join(cell["source"])
    needle='archive = str(out) + ".zip"'
    if code.count(needle)!=1:raise RuntimeError("Notebook binding anchor missing")
    code=code.replace(needle,"provenance.update("+repr(binding)+")\n"+needle)
    cell["source"]=code.splitlines(True)
    return json.dumps(nb,ensure_ascii=False,separators=(",",":"))

def saved_recipe(run):
    raw=run["recipe"].encode("utf-8")
    if hashlib.sha256(raw).hexdigest()!=run["recipe_sha256"]:raise ValueError("Recipe integrity mismatch")
    return raw

def verify_bundle(blob,run):
    """Checks bounded ZIP contents and pinned recipe, not weights or accuracy."""
    if not 1<=len(blob)<=MAX_RESULT:raise ValueError("Invalid artifact size")
    nb=strict_json(saved_recipe(run))
    expected=nb["metadata"]["tensoraft"]["source_sha256"]
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        infos=z.infolist()
        if not 1<=len(infos)<=16 or sum(x.file_size for x in infos)>MAX_EXPANDED:raise ValueError("Archive limit")
        files={}
        for info in infos:
            name=info.filename
            if name not in RESULT_FILES|EXTRA_FILES or name in files or info.is_dir() or stat.S_ISLNK(info.external_attr>>16) or info.flag_bits&1 or info.compress_type not in (0,8):
                raise ValueError("Invalid archive member")
            limit=MAX_EXPANDED if name=="model.safetensors" else 250_000
            if info.file_size>limit:raise ValueError("Member limit")
            with z.open(info) as f:data=f.read(limit+1)
            if len(data)!=info.file_size:raise ValueError("Member length")
            files[name]=data
    if not RESULT_FILES|{"manifest.json","notebook-provenance.json"}<=files.keys():raise ValueError("Missing artifact member")
    manifest=strict_json(files["manifest.json"])
    if not isinstance(manifest,dict) or manifest.get("schema_version")!=1 or set(manifest.get("sha256",{}))!=RESULT_FILES:raise ValueError("Invalid manifest")
    for name,h in manifest["sha256"].items():
        if not isinstance(h,str) or not HEX.fullmatch(h) or hashlib.sha256(files[name]).hexdigest()!=h:raise ValueError("Checksum mismatch")
    p=strict_json(files["notebook-provenance.json"])
    if not isinstance(p,dict) or p.get("schema_version")!=1 or p.get("trust")!="user_runner_reported" or p.get("dataset_digest")!=run.get("dataset_digest") or p.get("revision")!=1 or p.get("config")!=strict_json(run["recipe_config"]) or p.get("source_sha256")!=expected or p.get("cloud_run_id")!=run["id"] or p.get("cloud_project_id")!=run["project_id"] or p.get("cloud_project_revision")!=int(run["project_revision"]):
        raise ValueError("Result does not match pinned recipe")
    for name,h in expected.items():
        if hashlib.sha256(files["training-source/"+name]).hexdigest()!=h:raise ValueError("Source checksum mismatch")
    if "engine.py" in files and hashlib.sha256(files["engine.py"]).hexdigest()!=expected["engine.py"]:raise ValueError("Engine checksum mismatch")
    if "encoder_spec.py" in files and hashlib.sha256(files["encoder_spec.py"]).hexdigest()!=expected.get("encoder_spec.py"):raise ValueError("Specification checksum mismatch")
    if strict_json(files["config.json"])!=strict_json(run["recipe_config"]):raise ValueError("Configuration mismatch")
    return hashlib.sha256(blob).hexdigest()

def cloud_workflows(event,owner,table,route):
    """Return None for routes owned by the legacy project handler."""
    if route not in WORKFLOW_ROUTES:return None
    try:
        params=event.get("pathParameters") or {}
        pid=parse_uuid(params.get("id"))
        row=project_row(table,owner,pid)
        if not row:return problem(404,"Project not found")
        if route=="POST /api/projects/{id}/dataset":
            raw=event.get("body") or ""
            if not isinstance(raw,str) or event.get("isBase64Encoded") or len(raw.encode("utf-8"))>1_200_000:
                return problem(413,"Dataset request too large")
            data=strict_json(raw)
            if not isinstance(data,dict) or set(data)-{"expected_revision","csv_text","consent"} or data.get("consent") is not True:
                raise ValueError("Explicit validation consent required")
            old=revision(data["expected_revision"])
            if row.get("status","active")!="active":return problem(409,"Restore project before editing its data")
            if int(row["revision"])!=old:return problem(409,"Project changed; reload before editing")
            source=data.get("csv_text")
            if source is None:
                receipt=""
            else:
                if not isinstance(source,str):raise ValueError("CSV text required")
                try:parsed,_,digest=prepare(source)
                except csv.Error as e:raise ValueError("Malformed CSV") from e
                receipt=json.dumps({"digest":digest,"counts":parsed["counts"],"label_count":len(parsed["labels"]),"duplicates_removed":parsed["duplicates_removed"]},separators=(",",":"))
            try:
                result=table.update_item(Key={"owner":owner,"id":pid},
                    ConditionExpression="attribute_exists(#id) AND revision=:old AND (attribute_not_exists(#state) OR #state=:active)",
                    UpdateExpression="SET dataset_receipt=:dataset, revision=:next, updated=:u",
                    ExpressionAttributeNames={"#id":"id","#state":"status"},
                    ExpressionAttributeValues={":old":old,":next":old+1,":dataset":receipt,":active":"active",":u":utc()},ReturnValues="ALL_NEW")
            except ClientError as e:
                if conditional(e):return problem(409,"Project changed; reload before editing")
                raise
            return reply(200,project_view(result["Attributes"]))
        if route=="PATCH /api/projects/{id}":
            data=json_body(event,{"expected_revision","title","objective","status"})
            old=revision(data["expected_revision"])
            title=data.get("title",row["title"])
            objective=data.get("objective",row["objective"])
            state=data.get("status",row.get("status","active"))
            if not isinstance(title,str) or not 1<=len(title.strip())<=100 or not isinstance(objective,str) or len(objective)>2000 or state not in ("active","archived"):
                raise ValueError("Invalid project details")
            try:
                result=table.update_item(Key={"owner":owner,"id":pid},
                    ConditionExpression="attribute_exists(#id) AND revision=:old",
                    UpdateExpression="SET title=:t, objective=:o, #state=:s, revision=:next, updated=:u",
                    ExpressionAttributeNames={"#id":"id","#state":"status"},
                    ExpressionAttributeValues={":old":old,":next":old+1,":t":title.strip(),":o":objective,":s":state,":u":utc()},ReturnValues="ALL_NEW")
            except ClientError as e:
                if conditional(e):return problem(409,"Project changed; reload before editing")
                raise
            return reply(200,project_view(result["Attributes"]))
        jobs=boto3.resource("dynamodb").Table(os.environ["RUN_TABLE"])
        scope=owner+"#"+pid
        if route=="GET /api/projects/{id}/runs":
            result=jobs.query(KeyConditionExpression=Key("scope").eq(scope),Limit=25,ConsistentRead=True,**page_key(event,{"scope":scope}))
            return reply(200,page_response(result,"runs",run_view))
        if route=="POST /api/projects/{id}/runs":
            data=json_body(event,{"id","expected_revision","provider","consent","config","data_source"})
            rid=parse_uuid(data["id"]);rev=revision(data["expected_revision"])
            provider=data.get("provider")
            if provider not in ("colab","kaggle","molab","local") or data.get("consent") is not True:raise ValueError("Explicit approval and supported provider required")
            config=canonical_encoder(data.get("config",NOTEBOOK_CONFIG))
            data_source=data.get("data_source","synthetic")
            if data_source not in ("synthetic","attached"):raise ValueError("Invalid dataset choice")
            previous=jobs.get_item(Key=job_key(owner,pid,rid),ConsistentRead=True).get("Item")
            if previous:
                if int(previous["project_revision"])!=rev or previous["provider"]!=provider or strict_json(previous["recipe_config"])!=config or bool(previous.get("dataset_digest"))!=(data_source=="attached"):return problem(409,"Run ID conflict")
                return reply(201,run_view(previous))
            if row.get("status","active")!="active" or int(row["revision"])!=rev:return problem(409,"Review the active project revision")
            receipt=strict_json(row["dataset_receipt"]) if row.get("dataset_receipt") else None
            if data_source=="attached" and not receipt:return problem(409,"Validate a dataset first")
            dataset_digest=receipt["digest"] if data_source=="attached" else None
            recipe=bind_recipe(pid,rid,rev,config,dataset_digest)
            digest=hashlib.sha256(recipe.encode("utf-8")).hexdigest()
            item={**job_key(owner,pid,rid),"project_id":pid,"project_revision":rev,"provider":provider,"state":"planned","created":utc(),"recipe_sha256":digest,"recipe":recipe,"recipe_config":json.dumps(config,separators=(",",":")),"dataset_digest":dataset_digest}
            try:create_run_transaction(owner,pid,rev,item)
            except ClientError as e:
                if not tx_conflict(e):raise
                previous=jobs.get_item(Key=job_key(owner,pid,rid),ConsistentRead=True).get("Item")
                if not previous:return problem(409,"Project revision changed, run quota reached, or concurrent write; reload")
                if int(previous["project_revision"])!=rev or previous["provider"]!=provider or strict_json(previous["recipe_config"])!=config or bool(previous.get("dataset_digest"))!=(data_source=="attached"):return problem(409,"Run ID conflict")
                item=previous
            return reply(201,run_view(item))
        rid=parse_uuid(params.get("run"));key=job_key(owner,pid,rid)
        run=jobs.get_item(Key=key,ConsistentRead=True).get("Item")
        if not run:return problem(404,"Run not found")
        if route=="POST /api/projects/{id}/runs/{run}/worker":return worker_request(event,row,jobs,key,run)
        if route=="GET /api/projects/{id}/runs/{run}/notebook":
            if run["state"]=="cancelled":return problem(409,"Run cancelled")
            return {"statusCode":200,"headers":{"content-type":"application/x-ipynb+json","content-disposition":"attachment; filename=tensoraft-training.ipynb","cache-control":"no-store","x-content-type-options":"nosniff"},"body":saved_recipe(run).decode("utf-8")}
        if route=="POST /api/projects/{id}/runs/{run}/cancel":
            try:
                result=jobs.update_item(Key=key,ConditionExpression="#s=:planned",UpdateExpression="SET #s=:cancelled, updated=:u",ExpressionAttributeNames={"#s":"state"},ExpressionAttributeValues={":planned":"planned",":cancelled":"cancelled",":u":utc()},ReturnValues="ALL_NEW")
            except ClientError as e:
                if conditional(e):return problem(409,"Only planned runs may be cancelled")
                raise
            return reply(200,run_view(result["Attributes"]))
        s3=boto3.client("s3");bucket=os.environ["ARTIFACT_BUCKET"]
        if route=="PUT /api/projects/{id}/runs/{run}/artifact":
            if row.get("status","active")!="active":return problem(409,"Restore project before importing")
            if run["state"] not in ("planned","worker_result_ready","uploading","artifact_received_unverified"):return problem(409,"Run cannot accept results")
            if (event.get("headers") or {}).get("content-type","").split(";")[0].lower()!="application/zip":return problem(415,"Upload a ZIP result")
            raw=event.get("body") or ""
            if not event.get("isBase64Encoded") or not isinstance(raw,str) or len(raw)>4*((MAX_RESULT+2)//3):return problem(413,"ZIP exceeds 2 MB or is not binary")
            blob=base64.b64decode(raw,validate=True)
            digest=verify_bundle(blob,run)
            if run["state"]=="artifact_received_unverified":
                if run.get("artifact_sha256")!=digest:return problem(409,"A different result already exists")
                return reply(200,run_view(run))
            if run["state"]=="worker_result_ready" and digest!=run.get("worker_result_sha256"):return problem(409,"Artifact differs from worker result")
            if run["state"] in ("planned","worker_result_ready"):
                try:
                    jobs.update_item(Key=key,ConditionExpression="#s=:planned",UpdateExpression="SET #s=:uploading, artifact_sha256=:sha, updated=:u",ExpressionAttributeNames={"#s":"state"},ExpressionAttributeValues={":planned":run["state"],":uploading":"uploading",":sha":digest,":u":utc()})
                except ClientError as e:
                    if not conditional(e):raise
                    previous=jobs.get_item(Key=key,ConsistentRead=True).get("Item")
                    if not previous or previous.get("artifact_sha256")!=digest:return problem(409,"Run changed during upload")
            elif run.get("artifact_sha256")!=digest:return problem(409,"Retry with the same result archive")
            object_key=f"users/{owner}/projects/{pid}/runs/{rid}/{digest}.zip"
            try:s3.put_object(Bucket=bucket,Key=object_key,Body=blob,ContentType="application/zip",ServerSideEncryption="AES256",IfNoneMatch="*",Metadata={"sha256":digest})
            except ClientError as e:
                if e.response.get("Error",{}).get("Code") not in ("PreconditionFailed","412"):raise
                head=s3.head_object(Bucket=bucket,Key=object_key)
                if head.get("Metadata",{}).get("sha256")!=digest or head.get("ContentLength")!=len(blob):return problem(409,"Existing artifact differs")
            try:
                result=jobs.update_item(Key=key,ConditionExpression="#s=:uploading AND artifact_sha256=:sha",UpdateExpression="SET #s=:received, artifact_size=:size, updated=:u",
                    ExpressionAttributeNames={"#s":"state"},ExpressionAttributeValues={":uploading":"uploading",":received":"artifact_received_unverified",":sha":digest,":size":len(blob),":u":utc()},ReturnValues="ALL_NEW")
            except ClientError as e:
                if not conditional(e):raise
                previous=jobs.get_item(Key=key,ConsistentRead=True).get("Item")
                if previous and previous.get("artifact_sha256")==digest and previous.get("state")=="artifact_received_unverified":return reply(200,run_view(previous))
                return problem(409,"Run changed during upload")
            return reply(200,run_view(result["Attributes"]))
        if route=="GET /api/projects/{id}/runs/{run}/artifact":
            digest=run.get("artifact_sha256","")
            if run["state"]!="artifact_received_unverified" or not HEX.fullmatch(digest):return problem(409,"No stored result")
            key=f"users/{owner}/projects/{pid}/runs/{rid}/{digest}.zip"
            url=s3.generate_presigned_url("get_object",Params={"Bucket":bucket,"Key":key,"ResponseContentDisposition":"attachment; filename=tensoraft-result.zip"},ExpiresIn=60)
            return reply(200,{"url":url,"expires_seconds":60,"trust":"user_runner_reported; no independent evaluation"})
    except (ValueError,KeyError,TypeError,AttributeError,binascii.Error,zipfile.BadZipFile,RuntimeError,UnicodeError):
        return problem(422,"Invalid request or incompatible result bundle")
    return problem(404,"Route not found")

WORKFLOW_ROUTES={
    "PATCH /api/projects/{id}","POST /api/projects/{id}/dataset",
    "GET /api/projects/{id}/runs","POST /api/projects/{id}/runs",
    "GET /api/projects/{id}/runs/{run}/notebook","POST /api/projects/{id}/runs/{run}/cancel",
    "POST /api/projects/{id}/runs/{run}/worker",
    "PUT /api/projects/{id}/runs/{run}/artifact","GET /api/projects/{id}/runs/{run}/artifact",
}
