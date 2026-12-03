"""Offline checks for the staging API and its infrastructure policy."""
import json
import uuid
from decimal import Decimal
import pytest
from cloud.template import template
from cloud import handler as h

USER_A=str(uuid.uuid4())
USER_B=str(uuid.uuid4())
PID=str(uuid.uuid4())

class Table:
    def __init__(self):self.rows={}
    def put_item(self,Item,**kwargs):
        self.rows[(Item["owner"],Item["id"])]=dict(Item)
    def get_item(self,Key,**kwargs):
        row=self.rows.get((Key["owner"],Key["id"]))
        return {"Item":row} if row else {}
    def query(self,KeyConditionExpression,**kwargs):
        owner=KeyConditionExpression.get_expression()["values"][1]
        return {"Items":[row for (subject,_),row in self.rows.items() if subject==owner]}

def event(route,user=None,body=None,pid=None):
    e={"routeKey":route,"requestContext":{}}
    if user:e["requestContext"]["authorizer"]={"jwt":{"claims":{"sub":user,"token_use":"access"}}}
    if body is not None:e["body"]=json.dumps(body)
    if pid:e["pathParameters"]={"id":pid}
    return e

def test_project_isolation(monkeypatch):
    table=Table()
    class Resource:
        def Table(self,name):return table
    monkeypatch.setattr(h.boto3,"resource",lambda *a,**kw:Resource())
    monkeypatch.setenv("PROJECT_TABLE","fake")
    assert h.handler(event("GET /api/projects"),None)["statusCode"]==401
    assert h.handler(event("POST /api/projects",USER_A,{"id":PID,"title":"Project","objective":"test"}),None)["statusCode"]==201
    assert h.handler(event("GET /api/projects/{id}",USER_A,pid=PID),None)["statusCode"]==200
    assert h.handler(event("GET /api/projects/{id}",USER_B,pid=PID),None)["statusCode"]==404
    assert json.loads(h.handler(event("GET /api/projects",USER_B),None)["body"])["projects"]==[]
    assert json.loads(h.handler(event("GET /api/projects",USER_A),None)["body"])["projects"][0]["id"]==PID

def test_token_and_decimal():
    e=event("GET /api/projects",USER_A)
    e["requestContext"]["authorizer"]["jwt"]["claims"]["token_use"]="id"
    assert h.handler(e,None)["statusCode"]==401
    assert h.public_project({"id":"x","title":"T","objective":"","created":"now","revision":Decimal(1)})["revision"]==1

def test_cloud_routes_and_private_bucket():
    r=template()["Resources"]
    assert r["Pool"]["Properties"]["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"] is True
    for x in r.values():
        if x["Type"]=="AWS::ApiGatewayV2::Route" and "/api/" in x["Properties"]["RouteKey"]:
            assert x["Properties"]["AuthorizationType"]=="JWT"
            assert x["Properties"]["AuthorizationScopes"]==["openid"]
    assert all(r["Artifacts"]["Properties"]["PublicAccessBlockConfiguration"].values())
    assert not any(x["Type"] in ("AWS::EC2::Instance","AWS::SageMaker::Endpoint") for x in r.values())
    compile(r["ApiFunction"]["Properties"]["Code"]["ZipFile"],"index.py","exec")
