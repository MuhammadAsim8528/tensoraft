"""Cloud worker operations over the existing tenant-scoped run ledger."""
def worker_view(row):return run_view(row)

def worker_request(event,project,jobs,key,run):
    data=json_body(event,{"action","consent","epoch","token","artifact_sha256","reason","confirmed_stopped","progress"})
    action=data.pop("action",None)
    if action=="status":return reply(200,worker_view(run))
    if action in ("queue","claim","retry") and project.get("status","active")!="active":
        return problem(409,"Restore the project before starting work")
    now=int(time.time())
    # Claim response can be lost. Same secret and active epoch return the original claim.
    if action=="claim" and run["state"]=="worker_running" and now<min(int(run["worker_lease_until"]),int(run["worker_deadline"])):
        if secrets.compare_digest(token_hash(data.get("token")),run.get("worker_token_hash","")):
            return worker_claim_reply(run)
    try:patch=worker_transition(run,action,data,now)
    except WorkerConflict as exc:return problem(409,str(exc))
    names={"#state":"state","#version":"worker_version"}
    values={":prior_state":run["state"],":prior_version":int(run.get("worker_version",0))}
    conditions="#state=:prior_state AND "+("#version=:prior_version" if "worker_version" in run else "attribute_not_exists(#version)")
    if "worker_version" not in run:values.pop(":prior_version")
    updates=[]
    patch["updated"]=utc()
    for index,(name,value) in enumerate(patch.items()):
        n=f"#p{index}";v=f":p{index}";names[n]=name;values[v]=value;updates.append(n+"="+v)
    try:
        updated=jobs.update_item(Key=key,ConditionExpression=conditions,UpdateExpression="SET "+", ".join(updates),
            ExpressionAttributeNames=names,ExpressionAttributeValues=values,ReturnValues="ALL_NEW")["Attributes"]
    except ClientError as e:
        if conditional(e):return problem(409,"Job changed concurrently; reload status")
        raise
    return worker_claim_reply(updated) if action=="claim" else reply(200,worker_view(updated))

def worker_claim_reply(row):
    result=worker_view(row)
    nb=strict_json(saved_recipe(row))
    result["source_sha256"]=nb["metadata"]["tensoraft"]["source_sha256"]
    return reply(200,result)
