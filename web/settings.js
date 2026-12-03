import {colabPanel} from "./colab.js";
import {kagglePanel} from "./kaggle.js";
import {experienceSettings} from "./preferences.js";
import {integrationSettings} from "./integration_settings.js";
import {api,el,field,props,block,note,table} from "./ui.js";
export function applyTheme(mode){
  if(!["signature","light","dark","system"].includes(mode))mode="signature";
  localStorage.setItem("tensoraft.theme",mode);
  document.documentElement.dataset.theme=mode==="system"?(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"):mode;
}
function link(url,label){const a=el("a",label);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a}
function dialog(title,description,expected,fn,button){
 const d=el("dialog",null,"confirm-dialog"),body=el("div",null,"stack");body.append(el("h2",title),el("p",description,"muted"));
 const input=expected?field(body,"Type the exact project name","input",""):null;
 const error=el("p","","error"),row=el("div",null,"row between");
 const confirm=button("Confirm",async()=>{if(input&&input.value!==expected){error.textContent="The project name does not match.";return}confirm.disabled=true;try{await fn();d.close()}catch(e){error.textContent=e.message}finally{confirm.disabled=false}},"danger");
 row.append(button("Cancel",()=>d.close()),confirm);body.append(error,row);d.append(body);document.body.append(d);d.addEventListener("close",()=>d.remove(),{once:true});d.showModal();(input||confirm).focus();
}
export function projectSettings(root,p,button,onChange,onRemoved){
 const b=block(root,"General");let title=field(b,"Project name","input",p.title),objective=field(b,"Objective","textarea",p.objective||"");title.maxLength=100;objective.maxLength=2000;
 b.append(note("Renaming or editing the project brief does not change the architecture revision or existing models."),button("Save changes",async()=>{const result=await api("/projects/"+p.id,"PATCH",{title:title.value,objective:objective.value,expected_metadata_revision:p.metadata_revision});await onChange(result)},"primary"));
 const lifecycle=block(root,"Project lifecycle");lifecycle.append(props([["State",p.status],["Metadata revision",p.metadata_revision],["Model revision",p.rev]]),el("p","Archive hides the project from the active workspace without removing its data. Move to Trash is reversible; permanent deletion is not available in this local release.","muted"));
 for(const [action,label,cls] of [["archive","Archive project",""],["trash","Move to Trash","danger"]]){
  lifecycle.append(button(label,()=>dialog(label,action==="archive"?"All model revisions and artifacts are retained. Restore the project from Archived projects to work on it again.":"The project will be hidden from the workspace. Its files remain on disk until a separately implemented permanent purge.",action==="trash"?p.title:null,async()=>{await api("/projects/"+p.id+"/lifecycle","POST",{action,expected_metadata_revision:p.metadata_revision,confirmation:action==="trash"?p.title:null});await onRemoved()},button),cls));
 }
}
export function library(root,button,open,onChanged){
 const b=block(root,"Projects");let status=field(b,"Show","select","active",[["active","Active projects"],["archived","Archived projects"],["trashed","Trash"]]),search=field(b,"Search","input",""),result=el("div",null,"stack");
 b.append(result);let generation=0,rows=[];
 function draw(){let filter=search.value.toLowerCase().trim(),matches=rows.filter(p=>p.title.toLowerCase().includes(filter));result.replaceChildren();if(!matches.length){result.append(note(filter?"No matching projects.":"No projects in this view."));return}
 result.append(table(["Name","Model revision","State","Action"],matches.map(p=>[p.title,p.rev,p.status,p.status==="active"?button("Open",()=>open(p)):button("Restore",async()=>{await api("/projects/"+p.id+"/lifecycle","POST",{action:"restore",expected_metadata_revision:p.metadata_revision});await onChanged();await load()})])))}
 async function load(){let id=++generation;result.replaceChildren(el("p","Loading…","muted"));try{let items=await api("/projects?status="+status.value);if(id!==generation)return;rows=items;draw()}catch(e){if(id===generation)result.replaceChildren(el("p",e.message,"error"))}}
 status.addEventListener("change",load);search.addEventListener("input",draw);load()
}
export function computePage(root,p,button,families=[],onImported){
 const b=block(root,"Execution environment");b.append(el("p","Reading local hardware…","muted"));
 api("/compute").then(c=>{
  let l=c.local;b.replaceChildren(el("h2","Execution environment"),props([["Operating system",l.system],["Python",l.python],["PyTorch",l.torch],["Local execution",l.execution],["CUDA detected",l.cuda_detected?"Yes":"No"],["Free disk",(l.disk_free_bytes/1073741824).toFixed(1)+" GiB"],["Pretrained libraries",l.pretrained_dependencies?"Installed":"Missing"]]));
  for(const dev of l.devices)b.append(props([["Detected accelerator",dev.name],["VRAM",(dev.memory_bytes/1073741824).toFixed(1)+" GiB"]]));
  b.append(note("The local service runs CPU jobs only. Detected hardware does not imply the local GPU runner is implemented."));
  const family=p?families.find(x=>x.id===(p.config.method||"scratch")):null;
  const box=block(root,"External compute");for(const x of c.providers){
   const row=el("section",null,"provider-row");row.append(el("h3",x.name),el("span",x.state.replaceAll("_"," "),"mono muted"),el("p",x.detail,"muted"));
   const actions=el("div",null,"row");if(x.url)actions.append(link(x.url,"Open provider"));if(x.docs)actions.append(link(x.docs,"Setup documentation"));
   if(x.mode!=="unavailable"){
    if(!p)row.append(note("Open an active model project to export its notebook."));
    else if(!family?.notebook)row.append(note("Notebook export is unavailable for this model family."));
    else if(family.requires_dataset&&!p.config.dataset_id)row.append(note("Import the compatible dataset before exporting the notebook."));
    else actions.append(button("Download training notebook",()=>{location.href="/api/projects/"+p.id+"/notebook?revision="+p.rev}));
   }
   row.append(actions);box.append(row)
  }
  box.append(note("All three supported model families can export their reviewed training source as a notebook. CPU execution is verified; CUDA execution must be verified on a GPU runtime. This is a manual execution path, not an account connection. Return a downloaded result ZIP using the import panel below. Remote job control and automatic sync remain pending."));
  colabPanel(root,button);
  kagglePanel(root,p,button);
  if(p&&family?.notebook&&(!family.requires_dataset||p.config.dataset_id)&&onImported){
   const section=block(root,"Return trained model"),file=el("input"),feedback=el("p","","muted");
   file.type="file";file.accept=".zip,application/zip";file.setAttribute("aria-label","Notebook result ZIP");
   section.append(note("Select the result ZIP from the exported notebook for this exact revision and dataset. The local service does not execute uploaded source. It rebuilds the model, checks weights, and recomputes validation/test metrics. Reported training is not attested."),props([["Project revision",p.rev],["Maximum ZIP","24 MB"]]),file);
   const go=button("Verify and import result",async()=>{
    const selected=file.files[0];if(!selected||selected.size>24000000||!selected.size)throw Error("Select a nonempty ZIP under 24 MB");
    go.disabled=true;file.disabled=true;feedback.textContent="Validating weights and evaluating on local data…";
    try{
     const response=await fetch("/api/projects/"+p.id+"/results/import?revision="+p.rev,{method:"POST",headers:{"Content-Type":"application/zip"},body:selected,cache:"no-store"});
     const result=await response.json();if(!response.ok)throw Error(typeof result.detail==="string"?result.detail:"Import rejected");
     feedback.textContent="Imported and locally evaluated.";await onImported(p,result)
    }catch(e){feedback.textContent=e.message;feedback.className="error"}finally{go.disabled=false;file.disabled=false}
   },"primary");section.append(go,feedback);
  }
 }).catch(e=>b.replaceChildren(el("p",e.message,"error")))
}
export function settings(root,button){
 const app=block(root,"Appearance");const theme=field(app,"Theme","select",localStorage.getItem("tensoraft.theme")||"signature",[["signature","Signature"],["light","Light"],["dark","Full Dark"],["system","System"]]);theme.onchange=()=>applyTheme(theme.value);app.append(note("This preference is stored in your browser."));
 const privacy=block(root,"Privacy and data");privacy.append(props([["Access","Loopback only"],["Accounts","Single-user local alpha"],["Training data","Stored locally"],["Export","No raw rows included by default"],["Cloud credentials","See integration settings"]]),note("Do not expose this service publicly. Multi-tenant authentication, remote credential storage and permanent data purge are not implemented."));
 experienceSettings(root);
 integrationSettings(root,button);
 computePage(root,null,button);
}
