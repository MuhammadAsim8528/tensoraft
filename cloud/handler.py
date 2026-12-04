"""Authenticated staging project API; no training or arbitrary code execution."""
import json
import os
import time
import uuid
import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from .workflows import cloud_workflows, project_view, strict_json, utc, page_key, page_response, create_project_transaction, tx_conflict # LOCAL_IMPORT

def reply(code, body):
    return {"statusCode":code,"headers":{"content-type":"application/json","cache-control":"no-store","x-content-type-options":"nosniff","referrer-policy":"no-referrer"},"body":json.dumps(body,ensure_ascii=False)}

def public_project(row):
    return {k:(int(row[k]) if k=="revision" else row[k]) for k in ("id","title","objective","revision","created")}

def handler(event, context):
    route=event.get("routeKey")
    if route=="GET /health":
        return reply(200,{"service":"Tensoraft staging control plane","status":"available","training":"portable notebook workflow; no managed GPU execution"})
    claims=event.get("requestContext",{}).get("authorizer",{}).get("jwt",{}).get("claims",{})
    try:
        owner=str(uuid.UUID(claims["sub"]))
        if claims.get("token_use")!="access":raise ValueError()
    except (KeyError,ValueError,TypeError):
        return reply(401,{"detail":"Access token required"})
    table=boto3.resource("dynamodb").Table(os.environ["PROJECT_TABLE"])
    workflow=cloud_workflows(event,owner,table,route)
    if workflow is not None:return workflow
    if route=="GET /api/projects":
        try:
            kwargs=page_key(event,{"owner":owner})
        except ValueError:return reply(422,{"detail":"Invalid cursor"})
        result=table.query(KeyConditionExpression=Key("owner").eq(owner) & Key("id").lt("~quota"),Limit=25,ConsistentRead=True,**kwargs)
        return reply(200,page_response(result,"projects",project_view))
    if route=="POST /api/projects":
        raw=event.get("body") or ""
        if not isinstance(raw,str) or event.get("isBase64Encoded") or len(raw.encode("utf-8"))>12000:return reply(413,{"detail":"Invalid body size"})
        try:
            data=strict_json(raw)
            if not isinstance(data,dict) or set(data)-{"id","title","objective"}:raise ValueError()
            pid=str(uuid.UUID(data["id"]))
            title=data["title"].strip()
            objective=data.get("objective","")
            if not 1<=len(title)<=100 or not isinstance(objective,str) or len(objective)>2000:raise ValueError()
        except (ValueError,KeyError,TypeError,AttributeError):
            return reply(422,{"detail":"Provide a UUID, title and optional objective"})
        row={"owner":owner,"id":pid,"title":title,"objective":objective,"revision":1,"status":"active","created":utc(),"updated":utc()}
        prior=table.get_item(Key={"owner":owner,"id":pid},ConsistentRead=True).get("Item")
        if prior:
            if prior["title"]!=title or prior["objective"]!=objective:return reply(409,{"detail":"Project ID already exists"})
            return reply(201,project_view(prior))
        try:create_project_transaction(os.environ["PROJECT_TABLE"],row)
        except ClientError as exc:
            if not tx_conflict(exc):raise
            prior=table.get_item(Key={"owner":owner,"id":pid},ConsistentRead=True).get("Item")
            if not prior:return reply(409,{"detail":"Project quota reached or concurrent write; reload"})
            if prior["title"]!=title or prior["objective"]!=objective:return reply(409,{"detail":"Project ID already exists"})
            row=prior
        return reply(201,project_view(row))
    if route=="GET /api/projects/{id}":
        try:pid=str(uuid.UUID(event["pathParameters"]["id"]))
        except (ValueError,TypeError,KeyError):return reply(404,{"detail":"Project not found"})
        row=table.get_item(Key={"owner":owner,"id":pid},ConsistentRead=True).get("Item")
        return reply(200,project_view(row)) if row else reply(404,{"detail":"Project not found"})
    return reply(404,{"detail":"Route not found"})

# Cache only a public boolean, never provider credentials or client details.
_auth_cache=(0,None)
def google_ready():
    global _auth_cache
    now=time.monotonic()
    if now<_auth_cache[0]:return _auth_cache[1]
    try:
        data=boto3.client("cognito-idp").describe_user_pool_client(UserPoolId=os.environ["POOL_ID"],ClientId=os.environ["CLIENT_ID"])
        ready="Google" in data["UserPoolClient"].get("SupportedIdentityProviders",[])
    except Exception:
        ready=None
    _auth_cache=(now+15,ready)
    return ready

# The deployment generator embeds static source and public OAuth configuration.
_api_handler = handler
def handler(event, context):
    route=event.get("routeKey")
    if route=="GET /config":
        return reply(200,{"domain":os.environ["COGNITO_DOMAIN"],"client_id":os.environ["CLIENT_ID"],"google_ready":google_ready()})
    if route in ("GET /","GET /app.js"):
        domain=os.environ["COGNITO_DOMAIN"]
        content=PORTAL_HTML if route=="GET /" else PORTAL_JS
        kind="text/html; charset=utf-8" if route=="GET /" else "application/javascript; charset=utf-8"
        return {"statusCode":200,"headers":{"content-type":kind,"cache-control":"no-store","x-content-type-options":"nosniff","referrer-policy":"no-referrer","x-frame-options":"DENY","content-security-policy":"default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src 'self'; connect-src 'self' "+domain+"; base-uri 'none'; frame-ancestors 'none'; form-action 'self'","strict-transport-security":"max-age=31536000"},"body":content}
    try:return _api_handler(event, context)
    except Exception as exc:
        # Never log event bodies, authorization headers, account claims or provider secrets.
        print(json.dumps({"event":"request_failed","exception":type(exc).__name__}))
        return reply(500,{"detail":"Service operation failed; retry or contact support"})
