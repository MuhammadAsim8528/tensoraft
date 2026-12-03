import {api,el,field,block,note,props} from "./ui.js";
const threads=new Map();
export function studio(root,project,button,onNew){
 const key=project?.id||"home", thread=threads.get(key)||[];
 threads.set(key,thread);
 const b=block(root,project?"Studio / "+project.title:"What would you like to build?");
 b.append(note("Describe your goal, then review the AI's recommendations. Studio never changes a model, launches a run, or sends a dataset automatically."));
 const controls=el("div",null,"stack");
 const provider=field(controls,"AI provider","select","",[]);
 const model=field(controls,"Model ID","input","");model.placeholder="Exact model identifier from your provider";model.maxLength=160;
 const history=el("div",null,"studio-history"),status=el("p","","muted");
 function draw(){history.replaceChildren();for(const m of thread){const row=el("article",null,"studio-message");row.append(el("strong",m.role==="user"?"You":"Tensoraft"),el("p",m.content,"studio-text"));history.append(row)}}
 draw();
 const prompt=field(b,"Your message","textarea","");prompt.maxLength=8000;prompt.placeholder="Describe the model, data, or training question…";
 const check=el("input");check.type="checkbox";const label=el("label",null,"row");label.append(check,el("span","I approve sending this conversation to the selected provider. API usage may cost money."));
 const budget=field(controls,"Maximum response tokens","select","1024",[["512","512"],["1024","1,024"],["2048","2,048"]]);
 b.insertBefore(controls,prompt.closest("label"));b.insertBefore(history,prompt.closest("label"));b.append(label);
 const send=button("Ask Tensoraft",async()=>{
  if(!check.checked){status.textContent="Approve the provider request first.";return}
  if(!provider.value||!model.value.trim()||!prompt.value.trim()){status.textContent="Choose a configured provider, model ID and message.";return}
  const text=prompt.value.trim(), messages=[...thread.slice(-19),{role:"user",content:text}];
  send.disabled=true;reset.disabled=true;status.textContent="Contacting selected provider…";check.checked=false;
  try{
   const r=await api("/assistant/ask","POST",{provider:provider.value,model:model.value.trim(),messages,max_output_tokens:Number(budget.value),consent:true});
   thread.push({role:"user",content:text},{role:"assistant",content:r.answer});
   if(thread.length>20)thread.splice(0,thread.length-20);
   draw();prompt.value="";status.textContent=r.provider+" / "+r.model+(r.usage.total_tokens?" · "+r.usage.total_tokens+" tokens":"")+" · advisory only";
  }catch(e){status.textContent=e.message}finally{send.disabled=false;reset.disabled=false}
 },"primary");
 const reset=button("Clear conversation",()=>{thread.splice(0);draw();status.textContent="Conversation cleared."});
 const actions=el("div",null,"row");actions.append(send,reset);if(!project)actions.append(button("Create model project",onNew));b.append(actions,status);
 api("/assistant/providers").then(items=>{provider.replaceChildren();for(const p of items){const o=el("option",p.name+(p.configured?"":" (configure in Settings)"));o.value=p.id;o.disabled=!p.configured;provider.append(o)}const ready=items.find(p=>p.configured);provider.value=ready?.id||"";if(!ready){send.disabled=true;status.textContent="No AI provider credential configured. Open Settings to add one."}}).catch(e=>{send.disabled=true;status.textContent=e.message});
}
