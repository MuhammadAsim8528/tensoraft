"""Build the small AWS staging stack from reviewable source; no GPU or always-on compute."""
from pathlib import Path
import json
import base64,zlib

def ref(name):return {"Ref":name}
def sub(value):return {"Fn::Sub":value}
def attr(name,key):return {"Fn::GetAtt":[name,key]}
def resource(kind,props,**extra):return {"Type":kind,"Properties":props,**extra}
HERE=Path(__file__).resolve().parent
API_URL=sub("https://${HttpApi}.execute-api.${AWS::Region}.${AWS::URLSuffix}")
SIGNUP="""import os
def handler(event,context):
    attrs=event.get("request",{}).get("userAttributes",{})
    if event.get("triggerSource")!="PreSignUp_ExternalProvider" or attrs.get("email","").lower()!=os.environ["ALLOWED_EMAIL"].lower() or str(attrs.get("email_verified","")).lower()!="true":
        raise Exception("Tensoraft staging is restricted to an approved verified Google account.")
    return event
"""
def logs_role(name,extra=None):
    statements=[{"Effect":"Allow","Action":["logs:CreateLogStream","logs:PutLogEvents"],"Resource":sub("arn:${AWS::Partition}:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/${AWS::StackName}-"+name+":*")}]
    if extra:statements.extend(extra)
    return resource("AWS::IAM::Role",{"AssumeRolePolicyDocument":{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]},"Policies":[{"PolicyName":"MinimumRuntime","PolicyDocument":{"Version":"2012-10-17","Statement":statements}}]})
def portal_source():
    html=(HERE/"portal.html").read_text(encoding="utf-8")
    mark=(HERE.parent/"web"/"mark.svg").read_text(encoding="utf-8").replace("#a94426","#89dfa0")
    start=html.index("<svg");end=html.index("</svg>",start)+6
    html=html[:start]+mark+html[end:]
    from modelbuilder.notebooks import build_notebook
    from modelbuilder.families import canonical_config
    cfg=canonical_config({"method":"scratch","width":16,"heads":2,"layers":1,"epochs":1})
    nb=build_notebook(cfg,1,None,HERE.parent/"modelbuilder")
    raw=json.dumps(nb,ensure_ascii=False,separators=(",",":")).encode("utf-8")
    code="\n".join(x for x in (HERE/"handler.py").read_text(encoding="utf-8").splitlines() if "# LOCAL_IMPORT" not in x)
    workflows=(HERE.parent/"modelbuilder"/"encoder_spec.py").read_text(encoding="utf-8")+"\n"+(HERE.parent/"modelbuilder"/"datasets.py").read_text(encoding="utf-8")+"\n"+(HERE/"workflows.py").read_text(encoding="utf-8")+"\n"+(HERE/"worker_contract.py").read_text(encoding="utf-8")+"\n"+(HERE/"worker_api.py").read_text(encoding="utf-8")
    return code+"\n"+workflows+"\nNOTEBOOK_CONFIG="+repr(cfg)+"\nNOTEBOOK_Z="+repr(base64.b64encode(zlib.compress(raw,9)).decode())+"\nPORTAL_HTML="+repr(html)+"\nPORTAL_JS="+repr((HERE/"portal.js").read_text(encoding="utf-8"))

def packed_source():
    # Compress only trusted, repository-owned build input; no user content is executed.
    payload=base64.b64encode(zlib.compress(portal_source().encode("utf-8"),9)).decode()
    return "import base64,zlib\nexec(compile(zlib.decompress(base64.b64decode("+repr(payload)+")), \"tensoraft_cloud.py\", \"exec\"))"

def template():
    r={}
    r["Projects"]=resource("AWS::DynamoDB::Table",{"BillingMode":"PAY_PER_REQUEST","AttributeDefinitions":[{"AttributeName":"owner","AttributeType":"S"},{"AttributeName":"id","AttributeType":"S"}],"KeySchema":[{"AttributeName":"owner","KeyType":"HASH"},{"AttributeName":"id","KeyType":"RANGE"}],"SSESpecification":{"SSEEnabled":True},"PointInTimeRecoverySpecification":{"PointInTimeRecoveryEnabled":True}},DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    r["Runs"]=resource("AWS::DynamoDB::Table",{"BillingMode":"PAY_PER_REQUEST","AttributeDefinitions":[{"AttributeName":"scope","AttributeType":"S"},{"AttributeName":"id","AttributeType":"S"}],"KeySchema":[{"AttributeName":"scope","KeyType":"HASH"},{"AttributeName":"id","KeyType":"RANGE"}],"SSESpecification":{"SSEEnabled":True},"PointInTimeRecoverySpecification":{"PointInTimeRecoveryEnabled":True}},DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    r["Artifacts"]=resource("AWS::S3::Bucket",{"PublicAccessBlockConfiguration":{k:True for k in ("BlockPublicAcls","BlockPublicPolicy","IgnorePublicAcls","RestrictPublicBuckets")},"VersioningConfiguration":{"Status":"Enabled"},"OwnershipControls":{"Rules":[{"ObjectOwnership":"BucketOwnerEnforced"}]},"BucketEncryption":{"ServerSideEncryptionConfiguration":[{"ServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]},"LifecycleConfiguration":{"Rules":[{"Id":"AbortIncompleteUploads","Status":"Enabled","AbortIncompleteMultipartUpload":{"DaysAfterInitiation":1}}]}})
    r["Artifacts"].update(DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    r["ArtifactsPolicy"]=resource("AWS::S3::BucketPolicy",{"Bucket":ref("Artifacts"),"PolicyDocument":{"Version":"2012-10-17","Statement":[{"Sid":"RequireTLS","Effect":"Deny","Principal":"*","Action":"s3:*","Resource":[attr("Artifacts","Arn"),sub("${Artifacts.Arn}/*")],"Condition":{"Bool":{"aws:SecureTransport":"false"}}}]}})
    for name,suffix in (("ApiLogs","api"),("SignupLogs","signup")):
        r[name]=resource("AWS::Logs::LogGroup",{"LogGroupName":sub("/aws/lambda/${AWS::StackName}-"+suffix),"RetentionInDays":7})
    r["ApiRole"]=logs_role("api",[{"Effect":"Allow","Action":["dynamodb:GetItem","dynamodb:PutItem","dynamodb:Query","dynamodb:UpdateItem"],"Resource":[attr("Projects","Arn"),attr("Runs","Arn")]},{"Effect":"Allow","Action":["s3:PutObject","s3:GetObject"],"Resource":sub("${Artifacts.Arn}/users/*")},{"Effect":"Allow","Action":"cognito-idp:DescribeUserPoolClient","Resource":attr("Pool","Arn")}])
    r["SignupRole"]=logs_role("signup")
    r["SignupFunction"]=resource("AWS::Lambda::Function",{"FunctionName":sub("${AWS::StackName}-signup"),"Runtime":"python3.12","Handler":"index.handler","Role":attr("SignupRole","Arn"),"Timeout":5,"MemorySize":128,"Code":{"ZipFile":SIGNUP},"Environment":{"Variables":{"ALLOWED_EMAIL":ref("AllowedEmail")}}},DependsOn="SignupLogs")
    r["Pool"]=resource("AWS::Cognito::UserPool",{"UserPoolName":sub("${AWS::StackName}-users"),"AdminCreateUserConfig":{"AllowAdminCreateUserOnly":True},"LambdaConfig":{"PreSignUp":attr("SignupFunction","Arn")},"UsernameConfiguration":{"CaseSensitive":False},"Schema":[{"Name":"email","AttributeDataType":"String","Required":True,"Mutable":True}],"AutoVerifiedAttributes":["email"],"UserPoolTier":"LITE","Policies":{"PasswordPolicy":{"MinimumLength":12,"RequireUppercase":True,"RequireLowercase":True,"RequireNumbers":True,"RequireSymbols":True}}})
    r["SignupPermission"]=resource("AWS::Lambda::Permission",{"Action":"lambda:InvokeFunction","FunctionName":ref("SignupFunction"),"Principal":"cognito-idp.amazonaws.com","SourceArn":attr("Pool","Arn")})
    r["Domain"]=resource("AWS::Cognito::UserPoolDomain",{"Domain":ref("DomainPrefix"),"UserPoolId":ref("Pool")})
    r["HttpApi"]=resource("AWS::ApiGatewayV2::Api",{"Name":sub("${AWS::StackName}-api"),"ProtocolType":"HTTP"})
    r["Client"]=resource("AWS::Cognito::UserPoolClient",{"UserPoolId":ref("Pool"),"ClientName":"Tensoraft staging","GenerateSecret":False,"PreventUserExistenceErrors":"ENABLED","AllowedOAuthFlowsUserPoolClient":True,"AllowedOAuthFlows":["code"],"AllowedOAuthScopes":["openid","email","profile"],"CallbackURLs":[sub("https://${HttpApi}.execute-api.${AWS::Region}.${AWS::URLSuffix}/"),"http://127.0.0.1:8766/worker/callback"],"LogoutURLs":[sub("https://${HttpApi}.execute-api.${AWS::Region}.${AWS::URLSuffix}/")],"SupportedIdentityProviders":["COGNITO"],"ExplicitAuthFlows":["ALLOW_REFRESH_TOKEN_AUTH"],"AccessTokenValidity":15,"IdTokenValidity":15,"RefreshTokenValidity":1,"TokenValidityUnits":{"AccessToken":"minutes","IdToken":"minutes","RefreshToken":"days"},"EnableTokenRevocation":True})
    r["Authorizer"]=resource("AWS::ApiGatewayV2::Authorizer",{"ApiId":ref("HttpApi"),"Name":"CognitoAccess","AuthorizerType":"JWT","IdentitySource":["$request.header.Authorization"],"JwtConfiguration":{"Audience":[ref("Client")],"Issuer":sub("https://cognito-idp.${AWS::Region}.${AWS::URLSuffix}/${Pool}")}})
    r["ApiFunction"]=resource("AWS::Lambda::Function",{"FunctionName":sub("${AWS::StackName}-api"),"Runtime":"python3.12","Handler":"index.handler","Role":attr("ApiRole","Arn"),"Timeout":20,"MemorySize":256,"Code":{"ZipFile":packed_source()},"Environment":{"Variables":{"PROJECT_TABLE":ref("Projects"),"RUN_TABLE":ref("Runs"),"ARTIFACT_BUCKET":ref("Artifacts"),"CLIENT_ID":ref("Client"),"POOL_ID":ref("Pool"),"COGNITO_DOMAIN":sub("https://${DomainPrefix}.auth.${AWS::Region}.amazoncognito.com")}}},DependsOn="ApiLogs")
    r["Integration"]=resource("AWS::ApiGatewayV2::Integration",{"ApiId":ref("HttpApi"),"IntegrationType":"AWS_PROXY","IntegrationUri":attr("ApiFunction","Arn"),"PayloadFormatVersion":"2.0"})
    for name,path,secured in (("Home","GET /",False),("Script","GET /app.js",False),("Config","GET /config",False),("Health","GET /health",False),("List","GET /api/projects",True),("Create","POST /api/projects",True),("Get","GET /api/projects/{id}",True),("Edit","PATCH /api/projects/{id}",True),("Dataset","POST /api/projects/{id}/dataset",True),("Runs","GET /api/projects/{id}/runs",True),("RunCreate","POST /api/projects/{id}/runs",True),("Notebook","GET /api/projects/{id}/runs/{run}/notebook",True),("RunCancel","POST /api/projects/{id}/runs/{run}/cancel",True),("Worker","POST /api/projects/{id}/runs/{run}/worker",True),("ArtifactPut","PUT /api/projects/{id}/runs/{run}/artifact",True),("ArtifactGet","GET /api/projects/{id}/runs/{run}/artifact",True)):
        props={"ApiId":ref("HttpApi"),"RouteKey":path,"Target":sub("integrations/${Integration}"),"AuthorizationType":"JWT" if secured else "NONE"}
        if secured:props.update(AuthorizerId=ref("Authorizer"),AuthorizationScopes=["openid"])
        r["Route"+name]=resource("AWS::ApiGatewayV2::Route",props)
    r["ApiPermission"]=resource("AWS::Lambda::Permission",{"Action":"lambda:InvokeFunction","FunctionName":ref("ApiFunction"),"Principal":"apigateway.amazonaws.com","SourceArn":sub("arn:${AWS::Partition}:execute-api:${AWS::Region}:${AWS::AccountId}:${HttpApi}/*")})
    r["Stage"]=resource("AWS::ApiGatewayV2::Stage",{"ApiId":ref("HttpApi"),"StageName":"$default","AutoDeploy":True,"DefaultRouteSettings":{"ThrottlingBurstLimit":5,"ThrottlingRateLimit":2}})
    r["AccessLogs"]=resource("AWS::Logs::LogGroup",{"LogGroupName":sub("/aws/apigateway/${AWS::StackName}"),"RetentionInDays":14})
    r["Stage"]["Properties"]["AccessLogSettings"]={"DestinationArn":attr("AccessLogs","Arn"),"Format":json.dumps({"requestId":"$context.requestId","routeKey":"$context.routeKey","status":"$context.status","responseLength":"$context.responseLength","responseLatency":"$context.responseLatency"},separators=(",",":"))}
    r["ApiErrorAlarm"]=resource("AWS::CloudWatch::Alarm",{"AlarmDescription":"API Gateway server errors; review the staging access logs.","Namespace":"AWS/ApiGateway","MetricName":"5xx","Dimensions":[{"Name":"ApiId","Value":ref("HttpApi")}],"Statistic":"Sum","Period":300,"EvaluationPeriods":1,"Threshold":5,"ComparisonOperator":"GreaterThanOrEqualToThreshold","TreatMissingData":"notBreaching"})
    r["ApiPermission"]["Properties"]["SourceAccount"]=ref("AWS::AccountId")
    r["SignupPermission"]["Properties"]["SourceAccount"]=ref("AWS::AccountId")
    context={
        "Projects":("Persistent tenant-scoped project records and atomic quotas.",["Partition by verified subject; never replace or delete the table during update."]),
        "Runs":("Persist immutable notebook recipes and result state.",["Scope by subject and project; conditional transitions and bounded run counts."]),
        "Artifacts":("Private result bundles, versioned for recovery.",["No public access; TLS only; retain data on stack removal."]),
        "ApiRole":("Scoped Lambda data access.",["No broad administrative permissions or provider credentials."]),
        "ApiFunction":("Small authenticated control plane; no untrusted code execution.",["Bounded encoder recipes and explicit user-owned workers; uploaded results are not independently verified."]),
        "Authorizer":("JWT boundary for all project and run endpoints.",["All /api routes must require JWT access tokens."]),
        "Pool":("Restricted test identity pool.",["Do not relax registration restrictions or change identity credentials in this update."])
    }
    for name,(why,must) in context.items():r[name]["Metadata"]={"com.aws.cloudformation.Context":{"why":why,"must":must}}
    outputs={"ApiUrl":API_URL,"PoolId":ref("Pool"),"ClientId":ref("Client"),"ArtifactBucket":ref("Artifacts"),"GoogleRedirect":sub("https://${DomainPrefix}.auth.${AWS::Region}.amazoncognito.com/oauth2/idpresponse")}
    return {"AWSTemplateFormatVersion":"2010-09-09","Description":"Tensoraft private-test serverless model project and notebook control plane; no managed GPU resources.","Metadata":{"AWSToolsMetrics":{"AWSAgentToolkit":"aws-cloudformation@3"},"com.aws.cloudformation.Context":{"ref":[{"at":"cloud/README.md","has":"Architecture and release gates"}],"must":["Preserve existing identities and stateful storage; no credential changes."]}},"Parameters":{"AllowedEmail":{"Type":"String","NoEcho":True,"AllowedPattern":"[^@ ]+@[^@ ]+"},"DomainPrefix":{"Type":"String","AllowedPattern":"[a-z0-9][a-z0-9-]{5,40}"}},"Resources":r,"Outputs":{k:{"Value":v} for k,v in outputs.items()}}

if __name__=="__main__":print(json.dumps(template()))
