import {mode,welcome} from "./preferences.js";
import {studio} from "./studio.js";
import { api, el, btn, field, props, block, table, note } from "./ui.js";
import {setupLayout} from "./layout.js";
import {applyTheme,projectSettings,library,computePage,settings} from "./settings.js";
import {methodOf,familyOf,defaults,effectiveConfig,designControls,planCard,graphNodes,architectureEditor,configDiff,metricsFor,evaluationDetails,scoreLabel,datasetView,playground} from "./model_views.js";
const $=s=>document.querySelector(s), S={project:null,projects:[],families:[],view:"Overview",runs:[],selected:null,run:null,pending:false,active:false};
const layout=setupLayout();
const sections=[["Overview","01"],["Architecture","02"],["Data","03"],["Experiments","04"],["Playground","05"],["Releases","06"],["Compute","07"],["Operations","08"]];

function msg(text=""){ $("#message").textContent=text; }
async function action(fn){try{msg();await fn()}catch(e){msg(e.message)}}
function button(text,fn,cls){return btn(text,()=>action(fn),cls)}
function navButton(label,fn,active,disabled=false){const b=button(label,fn,active?"active":"");b.title=label;b.disabled=disabled;if(active)b.setAttribute("aria-current","page");return b}
function projectList(){const query=$("#project-filter").value.trim().toLowerCase(),matches=S.projects.filter(p=>p.title.toLowerCase().includes(query));$("#projects").replaceChildren(...matches.map(p=>navButton(p.title,()=>openProject(p),S.project?.id===p.id)));if(!matches.length)$("#projects").append(el("p",query?"No matching projects":"No active projects","nav-empty muted"))}
function nav(){
 $("#global-nav").replaceChildren(...["Studio","Projects","Settings"].map(v=>navButton(v,()=>{S.view=v;layout.closeNavigation();render()},S.view===v)));
 $("#nav").replaceChildren(...sections.filter(([n])=>mode()!=="beginner"||!["Architecture","Operations"].includes(n)||S.view===n).map(([n,k])=>navButton(k+"  "+n,()=>{S.view=n;layout.closeNavigation();render()},S.view===n&&!!S.project,!S.project)));
 projectList()
}
$("#project-filter").addEventListener("input",projectList);
async function load(){S.projects=await api("/projects");if(S.project)S.project=S.projects.find(p=>p.id===S.project.id)||null;nav()}
async function refreshRuns(){if(!S.project)return;const id=S.project.id, runs=await api("/projects/"+id+"/runs");if(S.project?.id!==id)return;S.runs=runs;S.active=runs.some(r=>["queued","running","cancel_requested"].includes(r.state));S.run=runs.find(r=>r.id===S.run?.id)||runs[0]||null;$("#activity").textContent=S.run?S.run.state+(S.run.progress?" · epoch "+S.run.progress.epoch:""):"No run yet"}
let lastScreen="";
function head(title,desc,kicker){const screen=(S.project?.id||"workspace")+"/"+S.view;if(screen!==lastScreen){$(".workspace").scrollTop=0;$("#inspector-panel").scrollTop=0;lastScreen=screen}$("#title").textContent=title;$("#subtitle").textContent=desc;$("#kicker").textContent=kicker;$("#actions").replaceChildren();$("#crumb").textContent=S.project?S.project.title+" / "+S.view:"Projects";$("#revision").textContent=S.project?"rev "+String(S.project.rev).padStart(2,"0"):"";$("#canvas").replaceChildren();$("#inspector").replaceChildren();return $("#canvas")}
function intro(){
 const r=head("Design a model","Define the behavior, choose a real model family, review the design.","CREATE");
 const wrap=el("div",null,"intro"),f=block(wrap,"1 / Model brief");
 const name=field(f,"Name","input",""),objective=field(f,"What should the model learn?","textarea","");
 name.maxLength=100;objective.maxLength=2000;name.placeholder="e.g. Research abstract completion";objective.placeholder="Describe the expected inputs, outputs and intended use.";
 f.append(note("Your brief is saved as project context. Automatic AI interpretation is not connected yet; the following design uses explicit selections."));
 const design=block(wrap,"2 / Model design"),controls=designControls(design,S.families,defaults(S.families,"scratch"));
 const review=block(wrap,"3 / Review");review.append(note("Review the validated architecture and execution steps before creating the project."));
 let generation=0;
 const previewButton=button("Review build plan",async()=>{
  if(!name.value.trim())throw Error("Enter a project name");
  const id=++generation;const snapshot={title:name.value.trim(),objective:objective.value.trim(),config:controls.read()};
  previewButton.disabled=true;
  try{let plan=await api("/design/preview","POST",snapshot.config);if(id!==generation)return;planCard(review,plan);const createButton=button("Create reviewed model",async()=>{
   if(id!==generation)throw Error("Review the updated design");
   createButton.disabled=true;
   try{let created=await api("/projects","POST",{...snapshot,config:plan.config});await load();if(wrap.isConnected)await openProject(created)}
   catch(e){createButton.disabled=false;throw e}
  },"primary");review.append(createButton)}finally{previewButton.disabled=false}
 },"primary");design.append(previewButton);
 const invalidate=()=>{generation++;review.replaceChildren(el("h2","3 / Review"),note("Design changed. Review again before creating."))};
 wrap.addEventListener("input",invalidate);wrap.addEventListener("change",invalidate);r.append(wrap);
 $("#inspector").append(el("h3","Model families"),...S.families.map(x=>note(x.name+" / "+x.task)),note("Local CPU execution. Arbitrary custom code and cloud dispatch are not enabled."));
}
async function saveConfig(config){
 const p=S.project;const result=await api("/projects/"+p.id+"/spec","PUT",{...config,expected_revision:p.rev});
 if(S.project?.id===p.id){S.project=result;await load();render()}
}
function overview(r){
 const p=S.project,c=p.config,f=familyOf(S.families,c);
 const b=block(r,"Model brief");b.append(el("p",p.objective||"No objective recorded"),props([["Initialization",f.initialization],["Task",f.task],["Dataset",c.dataset_id?"Imported "+f.dataset_format:f.requires_dataset?"Required / not imported":"Built-in synthetic fixture"],["Target","CPU"]]));
 const design=block(r,"Model design"),controls=designControls(design,S.families,c),review=el("div",null,"stack");design.append(review);
 let generation=0;design.addEventListener("change",()=>{generation++;review.replaceChildren()});
 design.append(button("Review configuration change",async()=>{
  const id=++generation,config=controls.read(),plan=await api("/design/preview","POST",config);if(id!==generation)return;
  planCard(review,plan);
  const detach=Boolean(c.dataset_id&&familyOf(S.families,config).dataset_format!==f.dataset_format);
  if(detach)review.append(note("Changing task detaches the current incompatible dataset. Previous revisions and datasets are preserved."));
  review.append(button("Apply reviewed configuration",async()=>{if(id!==generation||S.project?.id!==p.id||S.project?.rev!==p.rev)throw Error("Review the current revision");if(detach&&!confirm("Detach the current dataset from the new revision?"))return;await saveConfig({...plan.config,detach_dataset:detach})},"primary"))
 }));
 const ready=S.runs.some(x=>x.state==="succeeded"&&x.rev===p.rev),needsData=f.requires_dataset&&!c.dataset_id;
 const next=block(r,"Next step");
 const target=S.active?"Experiments":needsData?"Data":ready?"Playground":"Experiments";
 next.append(el("p",S.active?"A run is pending or active. Inspect its progress.":needsData?"Import a compatible dataset to unlock training.":ready?"A trained model is available for this revision.":"Review the architecture and submit a training job."),button(target==="Data"?"Open data":target==="Playground"?"Open playground":"Open experiments",()=>{S.view=target;render()},"primary"),button("Inspect architecture",()=>{S.view="Architecture";render()}))
}
function architecture(r){
 const p=S.project,c=effectiveConfig(S.families,p.config),f=familyOf(S.families,c),nodes=graphNodes(S.families,c);
 if(!nodes.some(n=>n[0]===S.selected))S.selected=nodes[2]?.[0]||nodes[0][0];
 r.append(el("p","Architecture / forward pass","eyebrow"));
 let graph=el("div",null,"graph spaced");
 for(const [id,label,meta] of nodes){if(graph.children.length)graph.append(el("div",null,"connector"));let node=button("",()=>{S.selected=id;render();layout.revealInspector()},"node"+(id===S.selected?" selected":""));node.setAttribute("aria-pressed",String(id===S.selected));node.append(el("strong",label),el("small",meta));graph.append(node)}
 r.append(graph);
 const ins=$("#inspector"),n=nodes.find(x=>x[0]===S.selected);
 ins.append(el("h3",n[1]),el("code",n[0],"muted"),el("p",n[2],"muted"),props([["Width",f.design.fixed?.width??c.width],["Task",f.task],["Revision",p.rev]]));
 const form=el("div",null,"stack"),read=architectureEditor(form,S.families,c,n[0]);
 let review=el("div",null,"stack"),generation=0;form.addEventListener("change",()=>{generation++;review.replaceChildren()});
 if(read)form.append(button("Review architecture change",async()=>{
  const id=++generation,next=read(),changes=configDiff(c,next);
  if(!changes.length){review.replaceChildren(note("No changes to apply."));return}
  const plan=await api("/design/preview","POST",next);if(id!==generation)return;
  review.replaceChildren(el("h3","Proposed changes"),props(changes),note("A new immutable revision will be created. Existing trained artifacts stay unchanged."));if(plan.estimated_max_parameters)review.append(props([["Maximum parameters",plan.estimated_max_parameters.toLocaleString()],["Maximum trainable parameters",plan.estimated_max_trainable_parameters?.toLocaleString()??"—"]]));
  review.append(button("Apply architecture change",async()=>{if(id!==generation||S.project?.id!==p.id||S.project?.rev!==p.rev)throw Error("Review the current revision");await saveConfig(plan.config)},"primary"))
 }),review);
 ins.append(form,button("Full model design",()=>{S.view="Overview";render()}),button("Revision history",async()=>{
  let rows=await api("/projects/"+p.id+"/revisions"),box=el("div",null,"stack");
  for(let x of rows){box.append(el("p","rev "+x.revision+" · "+methodOf(x.config)));if(x.revision!==p.rev)box.append(button("Restore revision "+x.revision,async()=>{if(!confirm("Restore this configuration as a new revision?"))return;const restored=await api("/projects/"+p.id+"/restore","POST",{source_revision:x.revision,expected_revision:p.rev});if(S.project?.id===p.id){S.project=restored;await load();render()}}))}
  ins.replaceChildren(box)
 }))
}
function data(r){let p=S.project;datasetView(r,p,familyOf(S.families,p.config),button,async updated=>{if(S.project?.id===p.id){S.project=updated;await load();render()}})}
function experiments(r){const launch=button("Train on CPU",async()=>{if(S.pending)return;S.pending=true;try{S.run=await api("/projects/"+S.project.id+"/runs","POST",{expected_revision:S.project.rev,request_key:crypto.randomUUID()});await refreshRuns()}finally{S.pending=false;if(S.view==="Experiments")render()}},"primary");launch.disabled=S.pending||(familyOf(S.families,S.project.config).requires_dataset&&!S.project.config.dataset_id)||!familyOf(S.families,S.project.config).dependencies_present;launch.textContent=S.active?"Queue training":"Train on CPU";$("#actions").append(launch);let b=block(r,"Runs");if(familyOf(S.families,S.project.config).requires_dataset&&!S.project.config.dataset_id)b.append(note("Import a compatible dataset to enable training."));b.append(note("One local CPU worker, up to ten pending runs across all projects. Queued jobs run in order; held jobs require explicit resume after restart."));if(!S.runs.length){b.append(note("No experiments yet. Training uses the current immutable revision."));return}b.append(table(["Run","Revision","State","Evaluation",""],S.runs.map(x=>[x.id.slice(0,8),x.rev,x.state==="queued"?"Queued #"+x.queue_position:x.metrics?.provenance_trust?"Imported":x.state,scoreLabel(x.metrics),button("Inspect",()=>{S.run=x;render()})])));let x=S.run;if(!x)return;let detail=block(r,"Run "+x.id.slice(0,8));detail.append(props([["State",x.state],["Queue position",x.queue_position??"—"],["Revision",x.rev],["Epoch",x.progress?.epoch??"—"],["Loss",x.progress?.loss?.toFixed(4)??"—"]]));if(x.error)detail.append(el("p",x.error,"error"));if(x.state==="held")detail.append(button("Resume held run",async()=>{await api("/runs/"+x.id+"/resume","POST");await refreshRuns();render()},"primary"));if(["running","queued","held"].includes(x.state))detail.append(button(x.state==="running"?"Request cancellation":"Cancel pending run",async()=>{await api("/runs/"+x.id+"/cancel","POST");await refreshRuns();render()}));if(x.metrics){let m=x.metrics;detail.append(props(metricsFor(m)),note(m.fixture||"Held-out results do not guarantee generalization."),button("Open playground",()=>{S.view="Playground";render()}));evaluationDetails(r,m)}
}
function output(r,release){const ready=S.runs.filter(x=>x.state==="succeeded");if(!ready.length){r.append(note("Train a model before inference or export."));return}playground(r,ready,S.run,button,release)}
function operations(r){let b=block(r,"Local service health");api("/health").then(h=>{b.append(props([["Database",h.database],["Uptime",h.uptime_seconds+" s"],["Active run",h.active_run||"None"],["Queue availability",h.queue_available?"Available":"Restart required"],["Pending queue limit",h.queue_limit]]),el("pre",JSON.stringify(h.run_counts,null,2)));let a=block(r,"Recent lifecycle events");a.append(table(["Event","Entity","Time"],h.recent_events.map(x=>[x.kind,x.entity.slice(0,8),x.recorded_at])))}).catch(e=>b.append(el("p",e.message,"error")));r.append(note("Local health and audit only. Production telemetry and alerts are not yet installed."))}
async function openProject(p){layout.closeNavigation();S.project=p;S.view="Overview";S.run=null;S.runs=[];S.active=false;S.selected=null;await refreshRuns();if(S.project?.id===p.id)render()}
function render(){nav();
 if(S.view==="Studio"){const r=head("Studio","AI-assisted model development. Review every proposed change.","WORKSPACE");if(!S.project)welcome(r,S.projects,button,openProject,()=>{$("#new").click()},()=>{S.view="Projects";render()});studio(r,S.project,button,()=>{$("#new").click()});return}
 if(S.view==="Projects"){let r=head("Projects","Manage active, archived and trashed projects.","WORKSPACE");library(r,button,openProject,load);$("#actions").append(button("New model",()=>{S.project=null;S.view="New";nav();intro()},"primary"));return}
 if(S.view==="Settings"){settings(head("Settings","Workspace preferences, privacy and compute.","WORKSPACE"),button);return}
 if(!S.project){intro();return}const c=S.project.config,r=head(S.project.title,familyOf(S.families,c).name+" / "+familyOf(S.families,c).initialization+" / local CPU",S.view.toUpperCase());$("#actions").append(button("Project settings",()=>{S.view="Project settings";render()}));if(S.view!=="Architecture")$("#inspector").append(el("h3","Model properties"),props([["Revision",S.project.rev],["Task",familyOf(S.families,c).task],["Method",c.method||"scratch"],["Epochs",c.epochs]]));({Overview:overview,Architecture:architecture,Data:data,Experiments:experiments,Playground:r=>output(r,false),Releases:r=>output(r,true),Operations:operations,Compute:r=>computePage(r,S.project,button,S.families,async(p,run)=>{if(S.project?.id===p.id){S.run=run;await refreshRuns();S.view="Experiments";render()}}),"Project settings":r=>projectSettings(r,S.project,button,async p=>{S.project=p;await load();render()},async()=>{S.project=null;S.run=null;S.active=false;S.view="Projects";await load();render()})})[S.view](r)}
$("#new").onclick=()=>{layout.closeNavigation();S.project=null;S.view="New";S.runs=[];S.active=false;S.run=null;S.selected=null;nav();intro();$("#activity").textContent="No active run"};
$("#theme").onclick=()=>applyTheme(document.documentElement.dataset.theme==="dark"?"light":"dark");
applyTheme(localStorage.getItem("tensoraft.theme")||"signature"); document.documentElement.dataset.experience=mode(); window.addEventListener("tensoraft-mode",nav);
let polling=false;
async function poll(){if(polling||document.hidden||!S.project||!S.active)return;polling=true;try{await refreshRuns();if(S.view==="Experiments")render()}catch(e){msg(e.message)}finally{polling=false}}
setInterval(poll,1800);
async function initialize(){
 $("#new").disabled=true;$("#connection").textContent="Connecting";msg();
 try{S.families=await api("/model-families");await load();$("#connection").textContent="Local API connected";$("#new").disabled=false;S.view="Studio";render()}
 catch(e){$("#connection").textContent="Local API unavailable";const r=head("Workspace unavailable","Check that the local Tensoraft service is running.","CONNECTION");r.append(note(e.message),button("Retry connection",initialize,"primary"))}
}
initialize();
