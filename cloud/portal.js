"use strict";
const $=id=>document.getElementById(id),status=(text="",error=false)=>{$("status").textContent=text;$("status").classList.toggle("error",error)};
let cfg,token=null,expires=0,pendingProject=null,view="studio",selected=null,renderGeneration=0,runRequest=null;
const redirect=location.origin+"/";
const providers={colab:"Google Colab",kaggle:"Kaggle",molab:"MoLab",local:"Local notebook"};
const providerLinks={colab:"https://colab.research.google.com/",kaggle:"https://www.kaggle.com/code",molab:"https://molab.marimo.io/"};
const modes={beginner:"Beginner",intermediate:"Intermediate",power:"Power User"};
const encode=bytes=>btoa(String.fromCharCode(...bytes)).replaceAll("+","-").replaceAll("/","_").replaceAll("=","");
const random=()=>encode(crypto.getRandomValues(new Uint8Array(48)));
function pref(key,fallback){try{return localStorage.getItem("tf-cloud-"+key)||fallback}catch{return fallback}}
function savePref(key,value){try{localStorage.setItem("tf-cloud-"+key,value)}catch{}}
function applyPreferences(){const t=pref("theme","signature");document.documentElement.dataset.theme=["signature","dark","light"].includes(t)?t:"signature";$("mode-label").textContent=modes[pref("mode","beginner")]||modes.beginner}
function el(tag,value,cls){const node=document.createElement(tag);if(value!==undefined)node.textContent=value;if(cls)node.className=cls;return node}
function button(label,action,cls){const b=el("button",label,cls);b.type="button";b.onclick=async()=>{if(b.disabled)return;b.disabled=true;status();try{await action()}catch(e){status(e.message,true)}finally{b.disabled=false}};return b}
function field(parent,label,tag,value="",max){const wrap=el("label",label),input=el(tag);input.value=value;if(max)input.maxLength=max;wrap.append(input);parent.append(wrap);return input}
function block(parent,title){const b=el("section",undefined,"block");b.append(el("h2",title));parent.append(b);return b}
function link(label,url){const a=el("a",label);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a}
function options(parent,label,values,current){const s=field(parent,label,"select");for(const [id,name] of Object.entries(values)){const o=el("option",name);o.value=id;s.append(o)}s.value=current;return s}
function loggedIn(){$("auth").hidden=true;$("workspace").hidden=false;$("rail").hidden=false;$("logout").hidden=false}
function expired(){token=null;expires=0;$("auth").hidden=false;$("workspace").hidden=true;$("rail").hidden=true;$("logout").hidden=true;status("Session expired. Sign in again.",true)}
async function request(path,method="GET",body,kind="json"){
 if(!token||Date.now()>=expires){expired();throw Error("Session expired; sign in again.")}
 const headers={"Authorization":"Bearer "+token};if(body!==undefined)headers["Content-Type"]=kind==="zip"?"application/zip":"application/json";
 const r=await fetch(path,{method,headers,body:body===undefined?undefined:kind==="zip"?body:JSON.stringify(body),cache:"no-store",redirect:"error"});
 if(r.status===401){expired();throw Error("Session expired or unauthorized.")}
 if(!r.ok){let error;try{error=(await r.json()).detail}catch{}throw Error(error||"Cloud request failed ("+r.status+")")}
 return kind==="download"?r.blob():r.json()
}
async function collect(path,field){
 const rows=[];let cursor=null;
 for(let i=0;i<5;i++){
  const d=await request(path+(cursor?"?cursor="+encodeURIComponent(cursor):""));rows.push(...d[field]);
  if(!d.next_cursor)return rows;cursor=d.next_cursor
 }
 throw Error("Result exceeds the workspace page limit.")
}
function download(blob,name){const url=URL.createObjectURL(blob),a=el("a");a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000)}
function go(next,project=null){view=next;selected=project;render().catch(e=>status(e.message,true))}
function heading(root,title,desc){root.append(el("p","Tensoraft / "+view,"eyebrow"),el("h1",title),el("p",desc,"muted"))}
function projectCards(root,rows){
 if(!rows.length){root.append(el("p","No projects yet.","muted"));return}
 const grid=el("div",undefined,"grid");root.append(grid);
 for(const p of rows){const card=el("article",undefined,"tile");card.append(el("strong",p.title),el("p",p.objective||"No objective recorded","muted"),el("span","Revision "+p.revision+" · "+p.status,"badge"),button("Open project",()=>go("project",p.id)));grid.append(card)}
}
async function home(root,generation){
 const hero=el("section",undefined,"hero");hero.append(el("p","T E N S O R A F T","eyebrow"),el("h1","What would you like to build?"),el("p","Start with a model brief, prepare a notebook, and bring back your result.","muted"));const actions=el("div",undefined,"row");actions.append(button("New project",()=>go("projects"),"primary"),button("Explore compute",()=>go("compute")));hero.append(actions);root.append(hero);
 const recent=block(root,"Continue working"),rows=await collect("/api/projects","projects");if(generation!==renderGeneration)return;
 projectCards(recent,rows.filter(p=>p.status==="active").sort((a,b)=>b.updated.localeCompare(a.updated)).slice(0,3));
 root.append(el("p","Cloud preview: only the synthetic classifier recipe is available. Use the local workbench for other model families and independent reevaluation.","notice"));
}
async function projects(root,generation){
 heading(root,"Projects","Your project metadata and portable model runs.");
 const create=block(root,"Create a project"),title=field(create,"Project name","input","",100),objective=field(create,"Model objective","textarea","",2000);
 create.append(button("Create project",async()=>{const t=title.value.trim(),o=objective.value;if(!t)throw Error("Enter a project name.");if(!pendingProject||pendingProject.title!==t||pendingProject.objective!==o)pendingProject={id:crypto.randomUUID(),title:t,objective:o};const p=await request("/api/projects","POST",pendingProject);pendingProject=null;go("project",p.id)},"primary"));
 const list=block(root,"Your projects"),rows=await collect("/api/projects","projects");if(generation!==renderGeneration)return;
 projectCards(list,rows.sort((a,b)=>b.updated.localeCompare(a.updated)));
}
async function project(root,id,generation){
 const path="/api/projects/"+id,p=await request(path);if(generation!==renderGeneration)return;
 heading(root,p.title,"Revision "+p.revision+" · "+p.status+" · Portable training workflow");
 const general=block(root,"Project brief"),name=field(general,"Project name","input",p.title,100),objective=field(general,"Objective","textarea",p.objective,2000),actions=el("div",undefined,"row");
 actions.append(button("Save changes",async()=>{await request(path,"PATCH",{expected_revision:p.revision,title:name.value.trim(),objective:objective.value});go("project",id);status("Project updated.")},"primary"),button(p.status==="active"?"Archive project":"Restore project",async()=>{if(!confirm(p.status==="active"?"Archive this project? Existing runs are retained.":"Restore this project?"))return;await request(path,"PATCH",{expected_revision:p.revision,status:p.status==="active"?"archived":"active"});go("project",id)}));general.append(actions);
 const dataPanel=block(root,"Dataset");
 if(p.dataset){
  dataPanel.append(el("p",p.dataset.label_count+" classes · "+p.dataset.counts.join(" / ")+" train / validation / test samples · "+p.dataset.duplicates_removed+" duplicates removed","muted"),el("p","Fingerprint: "+p.dataset.digest,"mono"));
 }else dataPanel.append(el("p","No validated dataset attached. You can use built-in synthetic examples instead.","muted"));
 if(p.status==="active"){
  const input=el("input");input.type="file";input.accept=".csv,text/csv";input.setAttribute("aria-label","Classification dataset CSV");
  const consent=el("label",undefined,"choice"),allowed=el("input");allowed.type="checkbox";consent.append(allowed,el("span","I approve sending this CSV to the cloud for validation. Only the fingerprint and split counts are retained."));
  dataPanel.append(el("p","CSV header: text,label. At least 10 distinct examples per class and 2–8 classes. Maximum 1 MB. Keep your original file for notebook execution.","notice"),input,consent,button("Validate and attach CSV",async()=>{const file=input.files[0];if(!file||!file.size||file.size>1000000||!allowed.checked)throw Error("Choose an eligible CSV and approve validation.");const content=await file.text();await request(path+"/dataset","POST",{expected_revision:p.revision,csv_text:content,consent:true});go("project",id);status("Dataset validated and fingerprint attached.")},"primary"));
  if(p.dataset)dataPanel.append(button("Detach dataset",async()=>{if(confirm("Detach the current dataset? Existing run fingerprints are retained.")){await request(path+"/dataset","POST",{expected_revision:p.revision,csv_text:null,consent:true});go("project",id)}}));
 }
 const planner=block(root,"Prepare training");planner.append(el("p","Custom transformer encoder with bounded architecture settings. Select synthetic examples or your validated dataset. Raw data and API keys are not included in notebooks.","notice"));
 if(p.status==="active"){
  const controls=el("div",undefined,"grid");planner.append(controls);
  const choices=values=>Object.fromEntries(values.map(x=>[String(x),String(x)]));
  const width=options(controls,"Hidden width",choices([16,32,64]),"16"),heads=options(controls,"Attention heads",choices([2,4,8]),"2"),layers=options(controls,"Transformer layers",choices([1,2]),"1"),epochs=options(controls,"Training epochs",choices(Array.from({length:12},(_,i)=>i+1)),"1");
  const pooling=options(controls,"Pooling",{mean:"Mean",max:"Max",first:"First token"},"mean"),sequence=options(controls,"Sequence length",choices([24,48,64]),"24"),batch=options(controls,"Batch size",choices([8,16,32]),"32"),rate=options(controls,"Learning rate",choices([0.001,0.003]),"0.003");
  const advanced=el("div",undefined,"grid");planner.append(advanced);
  const activation=options(advanced,"Block activation",{relu:"ReLU",gelu:"GELU"},"relu"),ffn=options(advanced,"Feed-forward multiplier",choices([2,4]),"2"),dropout=options(advanced,"Dropout",choices([0,0.1,0.2]),"0");
  advanced.hidden=pref("mode","beginner")==="beginner";
  const config=()=>({method:"scratch",width:Number(width.value),heads:Number(heads.value),layers:Number(layers.value),epochs:Number(epochs.value),encoder:{pooling:pooling.value,sequence_length:Number(sequence.value),batch_size:Number(batch.value),learning_rate:Number(rate.value),blocks:Array.from({length:Number(layers.value)},()=>({activation:activation.value,ffn_multiplier:Number(ffn.value),dropout:Number(dropout.value)}))}});
  const dataSource=options(planner,"Training data",p.dataset?{attached:"Attached CSV",synthetic:"Synthetic examples"}:{synthetic:"Synthetic examples"},p.dataset?"attached":"synthetic");
  const provider=options(planner,"Execution environment",providers,"colab"),approval=el("label",undefined,"choice"),check=el("input");check.type="checkbox";approval.append(check,el("span","I approve preparing this notebook for manual execution. No remote resources will be started."));planner.append(approval);
  planner.append(button("Create notebook run",async()=>{if(!check.checked)throw Error("Approve the notebook plan first.");const spec=config();const k=id+":"+p.revision+":"+provider.value+":"+dataSource.value+":"+JSON.stringify(spec);if(!runRequest||runRequest.k!==k)runRequest={k,id:crypto.randomUUID()};await request(path+"/runs","POST",{id:runRequest.id,expected_revision:p.revision,provider:provider.value,consent:true,config:spec,data_source:dataSource.value});runRequest=null;go("project",id);status("Notebook run prepared. Download it below.")},"primary"));
 }else planner.append(el("p","Restore the project to create a run.","muted"));
 const runs=block(root,"Experiments and artifacts"),rows=await collect(path+"/runs","runs");if(generation!==renderGeneration)return;
 if(!rows.length)runs.append(el("p","No notebook runs yet.","muted"));
 for(const r of rows.sort((a,b)=>b.created.localeCompare(a.created))){
  const item=el("article",undefined,"run"),rp=path+"/runs/"+r.id;item.append(el("strong",providers[r.provider]||r.provider),el("p",r.state.replaceAll("_"," ")+" · Project revision "+r.project_revision,"muted"));
  if(r.dataset_digest)item.append(el("p","Upload the original validated CSV as dataset.csv inside the notebook runtime. The notebook checks its fingerprint.","notice"));
  if(r.config)item.append(el("p",r.config.width+" hidden units / "+r.config.heads+" heads / "+r.config.layers+" layers / "+r.config.epochs+" epochs","muted"));
  if(pref("mode","beginner")==="power")item.append(el("p","Recipe SHA-256: "+r.recipe_sha256,"mono"));
  const tools=el("div",undefined,"row");item.append(tools);
  if(r.state!=="cancelled"){
   tools.append(button("Download notebook",async()=>download(await request(rp+"/notebook","GET",undefined,"download"),"tensoraft-"+r.id.slice(0,8)+".ipynb")));
   if(providerLinks[r.provider])tools.append(link("Open "+providers[r.provider],providerLinks[r.provider]));
   if(r.provider==="molab")item.append(el("p","Convert the .ipynb to a marimo notebook using the supported marimo conversion workflow before opening in MoLab.","muted"));
  }
  const workerAction=async(action,extra={})=>{await request(rp+"/worker","POST",{action,...extra});go("project",id)};
  if(r.provider==="local"&&r.state==="planned"&&p.status==="active")tools.append(button("Queue local worker",async()=>{if(confirm("Approve CPU training on your own computer? No AWS compute will start."))await workerAction("queue",{consent:true})},"primary"));
  if(r.state==="worker_queued"){
   const cmd="python -m modelbuilder.managed_worker --project "+id+" --run "+r.id+" --output worker-result-"+r.id.slice(0,8)+"-attempt-"+((r.worker_attempt||0)+1)+(r.dataset_digest?' --dataset "path-to-validated.csv"':"");
   item.append(el("p","From the matching Tensoraft repository on your own computer, run this command. A browser opens for Google sign-in. No API keys are copied. The worker runs one bounded CPU job and uploads its result.","notice"),el("p",cmd,"mono"));
   tools.append(button("Copy worker command",()=>navigator.clipboard.writeText(cmd)),button("Cancel queued job",()=>workerAction("cancel"),"danger"));
  }
  if(["worker_running","worker_cancel_requested"].includes(r.state)){
   item.append(el("p","Worker attempt "+r.worker_attempt+" · lease expires "+new Date(r.worker_lease_until*1000).toLocaleTimeString(),"muted"));
   if(r.worker_progress)item.append(el("p","Worker-reported epoch "+r.worker_progress.epoch+" / "+r.config.epochs+" · Loss "+(r.worker_progress.loss_milli/1000).toFixed(3)+" · Validation accuracy "+(r.worker_progress.accuracy_bps/100).toFixed(2)+"%","muted"));
   if(r.state==="worker_running")tools.append(button("Request cancellation",()=>workerAction("cancel"),"danger"));
   else item.append(el("p","Waiting for worker confirmation; cancellation is not yet confirmed.","notice"));
   tools.append(button("Refresh worker status",()=>go("project",id)));
   if(Date.now()/1000>=r.worker_lease_until)tools.append(button("Reconcile expired lease",()=>workerAction("expire")));
  }
  if(["worker_reconcile","worker_failed"].includes(r.state)){
   item.append(el("p","Confirm the previous process has stopped before retrying. No automatic resubmission.","notice"));
   if(r.worker_attempt<3)tools.append(button("Confirm stopped and requeue",async()=>{if(confirm("I confirm the previous process has stopped."))await workerAction("retry",{confirmed_stopped:true})}));
  }
  if(r.state==="worker_result_ready")item.append(el("p","Worker completed. Result upload pending. If interrupted, import the exact result.zip from the worker output folder.","notice"));
  if(r.state==="planned")tools.append(button("Cancel plan",async()=>{if(confirm("Cancel this local plan? This does not cancel a provider job.")){await request(rp+"/cancel","POST");go("project",id)}},"danger"));
  if(["planned","worker_result_ready","uploading"].includes(r.state)&&p.status==="active"){
   const input=el("input");input.type="file";input.accept=".zip,application/zip";input.setAttribute("aria-label","Result ZIP for "+r.id);item.append(input,button("Import result ZIP",async()=>{const file=input.files[0];if(!file||!file.size||file.size>2000000)throw Error("Choose a ZIP result up to 2 MB.");const blob=new Blob([file],{type:"application/zip"});await request(rp+"/artifact","PUT",blob,"zip");go("project",id);status("Artifact integrity checked and stored; evaluation remains unverified.")}));
   if(r.state==="uploading")item.append(el("p","An upload was interrupted. Retry with the exact same ZIP.","notice"));
  }
  if(r.state==="artifact_received_unverified"){
   item.append(el("p","Stored ZIP: "+r.artifact_size+" bytes. Its manifest and source checksums match the notebook recipe. Weights, training provenance and accuracy are not independently verified.","notice"),button("Download result",async()=>{const result=await request(rp+"/artifact");const u=new URL(result.url);if(u.protocol!=="https:"||!(u.hostname.endsWith(".amazonaws.com")||u.hostname.endsWith(".amazonaws.com.cn")))throw Error("Unexpected artifact URL");location.assign(result.url)}));
  }
  runs.append(item)
 }
}
function compute(root){heading(root,"Compute","Choose the environment that matches your resources.");const b=block(root,"Portable execution");for(const [id,name] of Object.entries(providers)){const row=el("article",undefined,"run");row.append(el("strong",name),el("p",id==="local"?"Run the generated notebook using a compatible local Python environment.":"Manual notebook execution. Account authorization and direct remote job control are not configured in this cloud preview.","muted"));if(providerLinks[id])row.append(link("Open "+name,providerLinks[id]));b.append(row)}root.append(el("p","No cloud GPU or paid job launches from this page. The local Tensoraft application offers additional experimental adapters.","notice"))}
function settings(root){heading(root,"Settings","Appearance and experience preferences.");const b=block(root,"Workspace preferences"),theme=options(b,"Theme",{signature:"Signature",dark:"Full Dark",light:"Light"},pref("theme","signature")),mode=options(b,"Experience",modes,pref("mode","beginner"));theme.onchange=()=>{savePref("theme",theme.value);applyPreferences()};mode.onchange=()=>{savePref("mode",mode.value);applyPreferences()};const auth=block(root,"Account and providers");auth.append(el("p","Google OAuth is required for cloud access. API credentials are not accepted by this preview. The local app provides a Windows credential vault; cloud provider-key storage is a separate release gate.","notice"))}
async function render(){const n=++renderGeneration,root=$("content");root.replaceChildren();for(const b of $("nav").querySelectorAll("button")){if(b.dataset.view===(view==="project"?"projects":view))b.setAttribute("aria-current","page");else b.removeAttribute("aria-current")}if(view==="studio")await home(root,n);else if(view==="projects")await projects(root,n);else if(view==="project")await project(root,selected,n);else if(view==="compute")compute(root);else settings(root)}
function updateAuth(){
 const ready=cfg?.google_ready===true;
 $("signin").disabled=!ready;
 $("auth-state").textContent=ready?"Google sign-in is available.":cfg?.google_ready===false?"Google sign-in is not configured yet. Your workspace is protected until setup is complete.":"Sign-in availability could not be checked. Try again.";
}
async function refreshAuth(){
 $("signin").disabled=true;$("auth-state").textContent="Checking sign-in availability...";
 try{const r=await fetch("/config",{cache:"no-store"});if(!r.ok)throw Error("Unavailable");cfg=await r.json()}catch{cfg=null}
 updateAuth();
}
$("auth-retry").onclick=refreshAuth;
async function initialize(){
 applyPreferences();
 try{
  const r=await fetch("/config",{cache:"no-store"});if(!r.ok)throw Error("Cloud configuration unavailable");cfg=await r.json();
  const query=new URLSearchParams(location.search),code=query.get("code"),error=query.get("error"),returnedState=query.get("state");
  if(code||error){
   const saved=JSON.parse(sessionStorage.getItem("tf-oauth")||"null");sessionStorage.removeItem("tf-oauth");history.replaceState(null,"",redirect);
   if(error||!saved||saved.state!==returnedState||Date.now()-saved.created>600000)throw Error("Sign-in failed or expired. Start again.");
   const reply=await fetch(cfg.domain+"/oauth2/token",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded"},body:new URLSearchParams({grant_type:"authorization_code",client_id:cfg.client_id,code,redirect_uri:redirect,code_verifier:saved.verifier}),redirect:"error"});
   if(!reply.ok)throw Error("Google sign-in could not be completed.");const tokens=await reply.json();if(!tokens.access_token)throw Error("No access token returned");
   token=tokens.access_token;expires=Date.now()+Number(tokens.expires_in||0)*1000;loggedIn();await render();status("Signed in to Tensoraft Cloud.");
  }
 }catch(e){status(e.message,true)}finally{updateAuth()}
}
$("signin").onclick=async()=>{try{await refreshAuth();if(cfg?.google_ready!==true)return;const state=random(),verifier=random(),challenge=encode(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(verifier))));sessionStorage.setItem("tf-oauth",JSON.stringify({state,verifier,created:Date.now()}));const q=new URLSearchParams({client_id:cfg.client_id,response_type:"code",scope:"openid email profile",redirect_uri:redirect,state,code_challenge:challenge,code_challenge_method:"S256",identity_provider:"Google"});location.assign(cfg.domain+"/oauth2/authorize?"+q)}catch(e){status(e.message,true)}};
$("logout").onclick=()=>{token=null;expires=0;sessionStorage.removeItem("tf-oauth");location.assign(cfg.domain+"/logout?"+new URLSearchParams({client_id:cfg.client_id,logout_uri:redirect}))};
for(const b of $("nav").querySelectorAll("button"))b.onclick=()=>go(b.dataset.view);
initialize();
