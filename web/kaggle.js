import {api,el,field,block,note,table} from "./ui.js";
export function kagglePanel(root,p,button){
 if(!p||p.config.dataset_id||(p.config.method||"scratch")!=="scratch")return;
 const b=block(root,"Kaggle research pilot");
 b.append(note("Synthetic classifier only. No uploaded dataset or credential is included in the notebook. Check Kaggle's terms and available quota; use only permitted research workloads."));
 const owner=field(b,"Kaggle username","input","");owner.maxLength=50;
 const gpu=field(b,"Accelerator","select","cpu",[["cpu","CPU"],["NvidiaTeslaT4","Tesla T4 (subject to quota)"]]);
 const confirmBox=el("input");confirmBox.type="checkbox";const label=el("label",null,"row");label.append(confirmBox,el("span","I approve creating and running a private notebook on my Kaggle account."));b.append(label);
 const message=el("p","","muted"),jobs=el("div",null,"stack");
 let requestKey=crypto.randomUUID();
 const url="/projects/"+p.id+"/kaggle";
 function valid(){return /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,49}$/.test(owner.value.trim())}
 async function reload(){
  try{
   const rows=await api(url+"/jobs");jobs.replaceChildren();
   if(!rows.length){jobs.append(note("No submitted jobs"));return}
   jobs.append(table(["Notebook","State","Actions"],rows.map(j=>{
    const actions=el("div",null,"row"),a=el("a","Open on Kaggle");a.href="https://www.kaggle.com/code/"+j.ref;a.target="_blank";a.rel="noopener noreferrer";
    actions.append(a,button("Refresh",async()=>{await api(url+"/jobs/"+j.id+"/refresh","POST");await reload()}));
    return [j.ref,j.state,actions]
   })));
  }catch(e){jobs.replaceChildren(el("p",e.message,"error"))}
 }
 const download=button("Download private notebook bundle",()=>{if(!valid())throw Error("Enter your Kaggle username");location.href="/api"+url+"/bundle?"+new URLSearchParams({revision:p.rev,owner:owner.value.trim(),accelerator:gpu.value})});
 const launch=button("Submit private job",async()=>{
  if(!valid()||!confirmBox.checked){message.textContent="Enter your username and explicitly approve execution.";return}
  launch.disabled=true;confirmBox.checked=false;message.textContent="Submitting via official Kaggle CLI…";
  try{const r=await api(url+"/jobs","POST",{revision:p.rev,owner:owner.value.trim(),accelerator:gpu.value,request_key:requestKey,consent:true});
   message.textContent="Job "+r.state+". Check provider status before retrying. Results can be downloaded from Kaggle and verified in Return trained model.";
   requestKey=crypto.randomUUID();await reload()
  }catch(e){message.textContent=e.message}finally{launch.disabled=false}
 },"primary");
 b.append(download,launch,message,jobs);reload();
}
