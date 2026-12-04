"""Create or review an AWS staging change set. Never reads OAuth/provider secrets."""
import argparse
import hashlib
import json
import uuid
import boto3
from botocore.exceptions import ClientError
from .template import template
from .build_package import build,candidate_template

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--email",help="Approved test account for new stacks only")
    p.add_argument("--region",default="us-east-1")
    p.add_argument("--stack",default="tensoraft-staging")
    p.add_argument("--apply",action="store_true",help="Apply a reviewed non-destructive change set")
    p.add_argument("--package-bucket")
    p.add_argument("--package-key")
    p.add_argument("--package-version")
    args=p.parse_args()
    session=boto3.Session(region_name=args.region)
    cf=session.client("cloudformation")
    package=(args.package_bucket,args.package_key,args.package_version)
    if any(package):
        if not all(package):raise SystemExit("Provide bucket, key and exact version together")
        expected=hashlib.sha256(build()).hexdigest()
        if args.package_key!="releases/"+expected+".zip":raise SystemExit("Release key must contain the local package SHA256")
        s3=session.client("s3")
        response=s3.get_object(Bucket=package[0],Key=package[1],VersionId=package[2])
        with response["Body"] as stream:raw=stream.read(500001)
        if len(raw)>500000 or hashlib.sha256(raw).hexdigest()!=expected:raise SystemExit("Uploaded package does not match local build")
        selected=candidate_template(*package)
    else:
        selected=template()
    body=json.dumps(selected,separators=(",",":"))
    if len(body.encode())>51200:raise SystemExit("Template exceeds inline CloudFormation limit")
    cf.validate_template(TemplateBody=body)
    try:current=cf.describe_stacks(StackName=args.stack)["Stacks"][0]
    except ClientError as e:
        if e.response["Error"]["Code"]!="ValidationError" or "does not exist" not in e.response["Error"]["Message"]:raise
        current=None
    if current is None:
        if not args.email:raise SystemExit("A new stack requires --email")
        if not args.apply:raise SystemExit("New stack not created. Use --apply to authorize creation.")
        cf.create_stack(StackName=args.stack,TemplateBody=body,Parameters=[{"ParameterKey":"AllowedEmail","ParameterValue":args.email},{"ParameterKey":"DomainPrefix","ParameterValue":"tensoraft-stage-"+uuid.uuid4().hex[:12]}],Capabilities=["CAPABILITY_IAM"],OnFailure="ROLLBACK",TimeoutInMinutes=15,Tags=[{"Key":"Application","Value":"Tensoraft"},{"Key":"Environment","Value":"staging"}])
        cf.get_waiter("stack_create_complete").wait(StackName=args.stack)
    else:
        if args.email:raise SystemExit("Updates preserve the existing approved identity; omit --email")
        if current["StackStatus"] not in ("CREATE_COMPLETE","UPDATE_COMPLETE","UPDATE_ROLLBACK_COMPLETE"):raise SystemExit("Stack is not in a stable state")
        name="release-"+hashlib.sha256(body.encode()).hexdigest()[:16]
        cf.create_change_set(StackName=args.stack,ChangeSetName=name,ChangeSetType="UPDATE",TemplateBody=body,Parameters=[{"ParameterKey":x["ParameterKey"],"UsePreviousValue":True} for x in current["Parameters"]],Capabilities=["CAPABILITY_IAM"])
        try:cf.get_waiter("change_set_create_complete").wait(StackName=args.stack,ChangeSetName=name)
        except Exception:
            status=cf.describe_change_set(StackName=args.stack,ChangeSetName=name)
            raise SystemExit("Change set unavailable: "+str(status.get("StatusReason","unknown")))
        changes=cf.describe_change_set(StackName=args.stack,ChangeSetName=name)
        if changes.get("NextToken"):raise SystemExit("Review all paginated changes manually before applying")
        rows=[x["ResourceChange"] for x in changes.get("Changes",[])]
        for row in rows:print(row["Action"],row["LogicalResourceId"],row.get("Replacement",""))
        unsafe=[x for x in rows if x["Action"]=="Remove" or (x.get("Replacement") in ("True","Conditional") and x["LogicalResourceId"] not in ("ApiPermission","SignupPermission"))]
        if unsafe:raise SystemExit("Destructive/replacement changes refused")
        if not args.apply:
            print("Review-only change set:",name)
            return
        cf.execute_change_set(StackName=args.stack,ChangeSetName=name)
        cf.get_waiter("stack_update_complete").wait(StackName=args.stack)
    stack=cf.describe_stacks(StackName=args.stack)["Stacks"][0]
    print("Stack status:",stack["StackStatus"])
    for output in stack.get("Outputs",[]):
        if output["OutputKey"] in ("ApiUrl","GoogleRedirect"):print(output["OutputKey"]+":",output["OutputValue"])
    print("OAuth and provider credentials are configured separately; no credential changes made.")

if __name__=="__main__":main()
