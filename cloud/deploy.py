"""Deploy only the bounded AWS staging control plane, using local AWS credentials.

Run from the repository root: python -m cloud.deploy --email <approved Google account>
No billable GPU or always-on worker is created. AWS usage charges can apply.
"""
import argparse
import json
import uuid
import boto3
from botocore.exceptions import ClientError
from .template import template

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--email",required=True)
    p.add_argument("--region",default="us-east-1",choices=["us-east-1"])
    p.add_argument("--stack",default="tensoraft-staging")
    args=p.parse_args()
    session=boto3.Session(region_name=args.region)
    cf=session.client("cloudformation")
    body=json.dumps(template())
    cf.validate_template(TemplateBody=body)
    print("AWS CloudFormation template validated",flush=True)
    try:
        current=cf.describe_stacks(StackName=args.stack)["Stacks"][0]
    except ClientError as e:
        if e.response["Error"]["Code"]!="ValidationError" or "does not exist" not in e.response["Error"]["Message"]:
            raise
        current=None
    if current:
        raise SystemExit("Stack already exists; review its status before any update.")
    domain="tensoraft-stage-"+uuid.uuid4().hex[:12]
    cf.create_stack(StackName=args.stack,TemplateBody=body,
        Parameters=[{"ParameterKey":"AllowedEmail","ParameterValue":args.email},{"ParameterKey":"DomainPrefix","ParameterValue":domain}],
        Capabilities=["CAPABILITY_IAM"],OnFailure="ROLLBACK",TimeoutInMinutes=15,
        Tags=[{"Key":"Application","Value":"Tensoraft"},{"Key":"Environment","Value":"staging"}])
    print("Stack creation submitted. Waiting for AWS completion status.",flush=True)
    cf.get_waiter("stack_create_complete").wait(StackName=args.stack,WaiterConfig={"Delay":8,"MaxAttempts":100})
    stack=cf.describe_stacks(StackName=args.stack)["Stacks"][0]
    outputs={x["OutputKey"]:x["OutputValue"] for x in stack["Outputs"]}
    print("Stack status:",stack["StackStatus"],flush=True)
    print("Cloud URL:",outputs["ApiUrl"]+"/",flush=True)
    print("Google callback:",outputs["GoogleRedirect"],flush=True)
    # Credentials remain on the local machine and in Cognito's identity-provider config.
    # Do not print SDK requests or responses from identity-provider operations.
    from modelbuilder.integrations import google_config
    cfg=google_config()
    if not cfg:
        print("Google client not configured locally; federation pending.",flush=True)
        return
    idp=session.client("cognito-idp")
    pool,client=outputs["PoolId"],outputs["ClientId"]
    try:
        idp.create_identity_provider(UserPoolId=pool,ProviderName="Google",ProviderType="Google",
            ProviderDetails={"client_id":cfg[0],"client_secret":cfg[1],"authorize_scopes":"openid email profile"},
            AttributeMapping={"email":"email","email_verified":"email_verified","name":"name"})
        idp.update_user_pool_client(UserPoolId=pool,ClientId=client,ClientName="Tensoraft staging",
            PreventUserExistenceErrors="ENABLED",SupportedIdentityProviders=["Google"],
            AllowedOAuthFlowsUserPoolClient=True,AllowedOAuthFlows=["code"],AllowedOAuthScopes=["openid","email","profile"],
            CallbackURLs=[outputs["ApiUrl"]+"/"],LogoutURLs=[outputs["ApiUrl"]+"/"],ExplicitAuthFlows=["ALLOW_REFRESH_TOKEN_AUTH"],
            AccessTokenValidity=15,IdTokenValidity=15,RefreshTokenValidity=1,
            TokenValidityUnits={"AccessToken":"minutes","IdToken":"minutes","RefreshToken":"days"},EnableTokenRevocation=True)
        print("Google identity provider configured in Cognito. Google redirect registration and live consent still required.",flush=True)
    except ClientError as exc:
        print("Google federation setup did not complete. AWS error code:",exc.response["Error"]["Code"],flush=True)

if __name__=="__main__":main()
