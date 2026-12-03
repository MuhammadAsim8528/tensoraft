"""Authenticated staging project API; no training or arbitrary code execution."""
import json
import os
import time
import uuid
import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

def reply(code, body):
    return {"statusCode":code,"headers":{"content-type":"application/json","cache-control":"no-store","x-content-type-options":"nosniff","referrer-policy":"no-referrer"},"body":json.dumps(body,ensure_ascii=False)}

def public_project(row):
    return {k:(int(row[k]) if k=="revision" else row[k]) for k in ("id","title","objective","revision","created")}

def handler(event, context):
    route=event.get("routeKey")
    if route=="GET /health":
        return reply(200,{"service":"Tensoraft staging control plane","status":"available","training":"not deployed"})
    claims=event.get("requestContext",{}).get("authorizer",{}).get("jwt",{}).get("claims",{})
    try:
        owner=str(uuid.UUID(claims["sub"]))
        if claims.get("token_use")!="access":raise ValueError()
    except (KeyError,ValueError,TypeError):
        return reply(401,{"detail":"Access token required"})
    table=boto3.resource("dynamodb").Table(os.environ["PROJECT_TABLE"])
    if route=="GET /api/projects":
        result=table.query(KeyConditionExpression=Key("owner").eq(owner),Limit=100,ConsistentRead=True)
        return reply(200,{"projects":[public_project(row) for row in result.get("Items",[])],"truncated":bool(result.get("LastEvaluatedKey"))})
    if route=="POST /api/projects":
        raw=event.get("body") or ""
        if event.get("isBase64Encoded") or len(raw)>12000:return reply(413,{"detail":"Invalid body size"})
        try:
            data=json.loads(raw)
            if not isinstance(data,dict) or set(data)-{"id","title","objective"}:raise ValueError()
            pid=str(uuid.UUID(data["id"]))
            title=data["title"].strip()
            objective=data.get("objective","")
            if not 1<=len(title)<=100 or not isinstance(objective,str) or len(objective)>2000:raise ValueError()
        except (ValueError,KeyError,TypeError,AttributeError):
            return reply(422,{"detail":"Provide a UUID, title and optional objective"})
        row={"owner":owner,"id":pid,"title":title,"objective":objective,"revision":1,"created":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())}
        try:
            table.put_item(Item=row,ConditionExpression="attribute_not_exists(#id)",ExpressionAttributeNames={"#id":"id"})
        except ClientError as exc:
            if exc.response["Error"]["Code"]!="ConditionalCheckFailedException":raise
            prior=table.get_item(Key={"owner":owner,"id":pid},ConsistentRead=True).get("Item")
            if not prior or prior["title"]!=title or prior["objective"]!=objective:return reply(409,{"detail":"Project ID already exists"})
            row=prior
        return reply(201,public_project(row))
    if route=="GET /api/projects/{id}":
        try:pid=str(uuid.UUID(event["pathParameters"]["id"]))
        except (ValueError,TypeError,KeyError):return reply(404,{"detail":"Project not found"})
        row=table.get_item(Key={"owner":owner,"id":pid},ConsistentRead=True).get("Item")
        return reply(200,public_project(row)) if row else reply(404,{"detail":"Project not found"})
    return reply(404,{"detail":"Route not found"})

# The deployment generator embeds static source and public OAuth configuration.
_api_handler = handler
def handler(event, context):
    route=event.get("routeKey")
    if route=="GET /config":
        return reply(200,{"domain":os.environ["COGNITO_DOMAIN"],"client_id":os.environ["CLIENT_ID"]})
    if route in ("GET /","GET /app.js"):
        domain=os.environ["COGNITO_DOMAIN"]
        content=PORTAL_HTML if route=="GET /" else PORTAL_JS
        kind="text/html; charset=utf-8" if route=="GET /" else "application/javascript; charset=utf-8"
        return {"statusCode":200,"headers":{"content-type":kind,"cache-control":"no-store","x-content-type-options":"nosniff","referrer-policy":"no-referrer","x-frame-options":"DENY","content-security-policy":"default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src 'self'; connect-src 'self' "+domain+"; base-uri 'none'; frame-ancestors 'none'; form-action 'self'","strict-transport-security":"max-age=31536000"},"body":content}
    return _api_handler(event, context)
