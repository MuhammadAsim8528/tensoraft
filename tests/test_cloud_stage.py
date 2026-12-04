"""Cloud release gates: embedded Lambda, isolated fake AWS services, real notebook round trip."""
import base64,copy,hashlib,io,json,uuid,zipfile
from decimal import Decimal
from pathlib import Path
import pytest
from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError
from cloud.template import template

USER_A="ae"+str(uuid.uuid4())[2:]
USER_B=str(uuid.uuid4())
PID="ff"+str(uuid.uuid4())[2:]
RID=str(uuid.uuid4())

def error(code):return ClientError({"Error":{"Code":code,"Message":"test"}}, "Test")
def decode(values):return {k:TypeDeserializer().deserialize(v) for k,v in values.items()}
class Table:
    def __init__(self,keys):self.keys=keys;self.rows={}
    def key(self,item):return tuple(item[k] for k in self.keys)
    def put(self,item):self.rows[self.key(item)]=copy.deepcopy(item)
    def get_item(self,Key,**kwargs):
        item=self.rows.get(self.key(Key))
        return {"Item":copy.deepcopy(item)} if item else {}
    def query(self,KeyConditionExpression,**kwargs):
        expr=KeyConditionExpression.get_expression()["values"]
        owner=expr[0].get_expression()["values"][1] if len(expr) and hasattr(expr[0],"get_expression") else expr[1]
        if hasattr(owner,"get_expression"):owner=owner.get_expression()["values"][1]
        # In simple equality, the first value is the boto3 Key attribute.
        if not isinstance(owner,str):owner=expr[0].get_expression()["values"][1]
        rows=[copy.deepcopy(row) for key,row in sorted(self.rows.items()) if key[0]==owner and key[1]!="~quota"]
        cursor=kwargs.get("ExclusiveStartKey")
        if cursor:rows=[r for r in rows if r["id"]>cursor["id"]]
        limit=kwargs.get("Limit",25)
        return {"Items":rows[:limit],**({"LastEvaluatedKey":{k:rows[limit-1][k] for k in self.keys}} if len(rows)>limit else {})}
    def update_item(self,Key,ConditionExpression,UpdateExpression,ExpressionAttributeNames,ExpressionAttributeValues,**kwargs):
        row=self.rows.get(self.key(Key));v=ExpressionAttributeValues
        if not row:raise error("ConditionalCheckFailedException")
        if ":prior_state" in v:
            if row["state"]!=v[":prior_state"] or (row.get("worker_version")!=v[":prior_version"] if ":prior_version" in v else "worker_version" in row):raise error("ConditionalCheckFailedException")
            for n in ExpressionAttributeNames:
                if n.startswith("#p"):row[ExpressionAttributeNames[n]]=v[":"+n[1:]]
        elif ":dataset" in v:
            if row["revision"]!=v[":old"] or row.get("status","active")!="active":raise error("ConditionalCheckFailedException")
            row.update(dataset_receipt=v[":dataset"],revision=v[":next"],updated=v[":u"])
        elif ":old" in v:
            if row["revision"]!=v[":old"]:raise error("ConditionalCheckFailedException")
            row.update(title=v[":t"],objective=v[":o"],status=v[":s"],revision=v[":next"],updated=v[":u"])
        elif ":cancelled" in v:
            if row["state"]!="planned":raise error("ConditionalCheckFailedException")
            row.update(state="cancelled",updated=v[":u"])
        elif ":received" in v:
            if row["state"]!="uploading" or row["artifact_sha256"]!=v[":sha"]:raise error("ConditionalCheckFailedException")
            row.update(state=v[":received"],artifact_size=v[":size"],updated=v[":u"])
        elif ":uploading" in v:
            if row["state"]!=v[":planned"]:raise error("ConditionalCheckFailedException")
            row.update(state="uploading",artifact_sha256=v[":sha"],updated=v[":u"])
        else:raise AssertionError(UpdateExpression)
        return {"Attributes":copy.deepcopy(row)}
class FakeAWS:
    def __init__(self):
        self.tables={"projects":Table(("owner","id")),"runs":Table(("scope","id"))}
        self.objects={}
    def resource(self,*a,**k):return self
    def Table(self,name):return self.tables[name]
    def client(self,name,*a,**k):
        assert name in ("dynamodb","s3")
        return self
    def transact_write_items(self,TransactItems):
        update=TransactItems[0]["Update"];put=TransactItems[1]["Put"]
        t=self.tables[update["TableName"]];target=self.tables[put["TableName"]]
        key=decode(update["Key"]);row=t.rows.get(t.key(key),dict(key));v=decode(update["ExpressionAttributeValues"]);item=decode(put["Item"]);count=update["ExpressionAttributeNames"]["#n"]
        if target.key(item) in target.rows or row.get(count,0)>=v[":max"]:raise error("TransactionCanceledException")
        if ":rev" in v and (row.get("revision")!=v[":rev"] or row.get("status","active")!="active"):raise error("TransactionCanceledException")
        row[count]=row.get(count,0)+1;t.put(row);target.put(item)
    def put_object(self,Bucket,Key,Body,ContentType,ServerSideEncryption,IfNoneMatch,Metadata):
        assert IfNoneMatch=="*" and ServerSideEncryption=="AES256"
        if Key in self.objects:raise error("PreconditionFailed")
        self.objects[Key]=(Body,Metadata)
    def head_object(self,Bucket,Key):
        body,meta=self.objects[Key];return {"ContentLength":len(body),"Metadata":meta}
    def generate_presigned_url(self,method,Params,ExpiresIn):
        assert method=="get_object" and ExpiresIn==60 and Params["Key"] in self.objects
        return "https://test.s3.amazonaws.com/"+Params["Key"]

@pytest.fixture(scope="module")
def embedded():
    ns={}
    exec(template()["Resources"]["ApiFunction"]["Properties"]["Code"]["ZipFile"],ns)
    return ns

@pytest.fixture
def env(monkeypatch,embedded):
    aws=FakeAWS()
    monkeypatch.setitem(embedded,"boto3",aws)
    monkeypatch.setenv("PROJECT_TABLE","projects");monkeypatch.setenv("RUN_TABLE","runs");monkeypatch.setenv("ARTIFACT_BUCKET","private")
    monkeypatch.setenv("COGNITO_DOMAIN","https://example.auth.us-east-1.amazoncognito.com");monkeypatch.setenv("CLIENT_ID","test-client")
    return embedded,aws

def event(route,user=None,body=None,pid=None,rid=None):
    e={"routeKey":route,"requestContext":{}}
    if user:e["requestContext"]["authorizer"]={"jwt":{"claims":{"sub":user,"token_use":"access"}}}
    if body is not None:e["body"]=json.dumps(body)
    if pid:e["pathParameters"]={"id":pid}
    if rid:e["pathParameters"]["run"]=rid
    return e
def call(ns,route,user=USER_A,body=None,pid=None,rid=None):
    return ns["handler"](event(route,user,body,pid,rid),None)
def payload(r):return json.loads(r["body"])
def create(ns,user=USER_A,pid=PID):
    return call(ns,"POST /api/projects",user,{"id":pid,"title":"Project","objective":"test"})
def create_run(ns,user=USER_A,rid=RID,rev=1,provider="colab"):
    return call(ns,"POST /api/projects/{id}/runs",user,{"id":rid,"expected_revision":rev,"provider":provider,"consent":True},PID)

def test_project_isolation_and_limits(env):
    ns,aws=env
    assert call(ns,"GET /api/projects",None)["statusCode"]==401
    assert create(ns)["statusCode"]==201
    assert create(ns)["statusCode"]==201
    assert aws.tables["projects"].rows[(USER_A,"~quota")]["project_count"]==1
    assert call(ns,"GET /api/projects/{id}",USER_B,pid=PID)["statusCode"]==404
    assert payload(call(ns,"GET /api/projects",USER_B))["projects"]==[]
    assert payload(call(ns,"GET /api/projects"))["projects"][0]["id"]==PID
    assert call(ns,"PATCH /api/projects/{id}",USER_B,{"expected_revision":1,"title":"Other"},PID)["statusCode"]==404
    assert payload(call(ns,"PATCH /api/projects/{id}",body={"expected_revision":1,"title":"New"},pid=PID))["revision"]==2
    assert call(ns,"PATCH /api/projects/{id}",body={"expected_revision":1,"title":"Stale"},pid=PID)["statusCode"]==409
    aws.tables["projects"].rows[(USER_A,"~quota")]["project_count"]=100
    assert create(ns,pid=str(uuid.uuid4()))["statusCode"]==409

def test_run_binding_cancel_and_quota(env):
    ns,aws=env;create(ns)
    assert create_run(ns)["statusCode"]==201
    assert create_run(ns)["statusCode"]==201
    assert aws.tables["projects"].rows[(USER_A,PID)]["run_count"]==1
    assert create_run(ns,provider="kaggle")["statusCode"]==409
    assert call(ns,"GET /api/projects/{id}/runs",USER_B,pid=PID)["statusCode"]==404
    r=call(ns,"GET /api/projects/{id}/runs/{run}/notebook",pid=PID,rid=RID)
    assert r["statusCode"]==200
    assert json.loads(r["body"])["metadata"]["tensoraft"]["cloud_run_id"]==RID
    assert "recipe" not in payload(call(ns,"GET /api/projects/{id}/runs",pid=PID))["runs"][0]
    assert call(ns,"POST /api/projects/{id}/runs/{run}/cancel",pid=PID,rid=RID)["statusCode"]==200
    assert call(ns,"GET /api/projects/{id}/runs/{run}/notebook",pid=PID,rid=RID)["statusCode"]==409
    aws.tables["projects"].rows[(USER_A,PID)]["run_count"]=100
    assert create_run(ns,rid=str(uuid.uuid4()))["statusCode"]==409

def test_real_notebook_artifact_roundtrip(env,tmp_path,monkeypatch):
    ns,aws=env;create(ns);create_run(ns)
    nb=json.loads(call(ns,"GET /api/projects/{id}/runs/{run}/notebook",pid=PID,rid=RID)["body"])
    monkeypatch.chdir(tmp_path);context={}
    for cell in nb["cells"]:
        if cell["cell_type"]=="code":exec(compile("".join(cell["source"]),"cloud-notebook","exec"),context)
    blob=Path(context["archive"]).read_bytes()
    route="PUT /api/projects/{id}/runs/{run}/artifact"
    e=event(route,USER_A,pid=PID,rid=RID)
    e.update(headers={"content-type":"application/zip"},isBase64Encoded=True,body=base64.b64encode(blob).decode())
    r=ns["handler"](e,None)
    assert r["statusCode"]==200,r
    assert payload(r)["state"]=="artifact_received_unverified"
    assert payload(r)["artifact_sha256"]==hashlib.sha256(blob).hexdigest()
    assert ns["handler"](e,None)["statusCode"]==200 and len(aws.objects)==1
    assert call(ns,"GET /api/projects/{id}/runs/{run}/artifact",USER_B,pid=PID,rid=RID)["statusCode"]==404
    assert payload(call(ns,"GET /api/projects/{id}/runs/{run}/artifact",pid=PID,rid=RID))["expires_seconds"]==60
    other=str(uuid.uuid4());create_run(ns,rid=other);e["pathParameters"]["run"]=other
    assert ns["handler"](e,None)["statusCode"]==422
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as z:z.writestr("../escape","bad")
    e["body"]=base64.b64encode(out.getvalue()).decode()
    assert ns["handler"](e,None)["statusCode"]==422

def test_token_and_routes(env):
    ns,_=env
    e=event("GET /api/projects",USER_A);e["requestContext"]["authorizer"]["jwt"]["claims"]["token_use"]="id"
    assert ns["handler"](e,None)["statusCode"]==401
    assert call(ns,"GET /",None)["statusCode"]==200
    r=template()["Resources"]
    for x in r.values():
        if x["Type"]=="AWS::ApiGatewayV2::Route" and "/api/" in x["Properties"]["RouteKey"]:
            assert x["Properties"]["AuthorizationType"]=="JWT"
            assert x["Properties"]["AuthorizationScopes"]==["openid"]
    assert all(r["Artifacts"]["Properties"]["PublicAccessBlockConfiguration"].values())
    assert r["Projects"]["Properties"]["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"]
    assert r["Runs"]["Properties"]["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"]
    assert r["Artifacts"]["Properties"]["VersioningConfiguration"]["Status"]=="Enabled"
    assert not any(x["Type"] in ("AWS::EC2::Instance","AWS::SageMaker::Endpoint") for x in r.values())


def test_google_readiness_no_secret_disclosure(monkeypatch,embedded):
    class FakeIdentity:
        providers=["COGNITO"]
        def client(self,name):
            assert name=="cognito-idp"
            return self
        def describe_user_pool_client(self,**kwargs):
            return {"UserPoolClient":{"SupportedIdentityProviders":self.providers,"ClientSecret":"never-return-this"}}
    fake=FakeIdentity()
    monkeypatch.setitem(embedded,"boto3",fake)
    monkeypatch.setitem(embedded,"_auth_cache",(0,None))
    monkeypatch.setenv("POOL_ID","pool")
    monkeypatch.setenv("CLIENT_ID","client")
    monkeypatch.setenv("COGNITO_DOMAIN","https://example.auth.us-east-1.amazoncognito.com")
    r=embedded["handler"]({"routeKey":"GET /config"},None)
    assert payload(r)["google_ready"] is False
    assert "never-return-this" not in r["body"]
    fake.providers=["Google"]
    monkeypatch.setitem(embedded,"_auth_cache",(0,None))
    assert payload(embedded["handler"]({"routeKey":"GET /config"},None))["google_ready"] is True
    class Unavailable:
        def client(self,name):raise RuntimeError("offline")
    monkeypatch.setitem(embedded,"boto3",Unavailable())
    monkeypatch.setitem(embedded,"_auth_cache",(0,None))
    assert payload(embedded["handler"]({"routeKey":"GET /config"},None))["google_ready"] is None
