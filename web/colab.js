import {api,el,block,note,table} from "./ui.js";
export function colabPanel(root,button){
 const b=block(root,"Google Colab connection");
 b.append(note("Connect with separate read-only consent to inspect available runtime types and assigned runtimes. No runtime is launched and no proxy token is returned to the browser."));
 const body=el("div",null,"stack");b.append(body);
 async function load(){
  body.replaceChildren(el("p","Checking authorization…","muted"));
  try{
   const s=await api("/integrations/colab");body.replaceChildren();
   if(!s.authorized){
    const link=el("a","Authorize Colab access");link.href="/api/integrations/google/start?mode=colab";body.append(link,note("Google Cloud must have the Colab API enabled and the local redirect URI registered."));return;
   }
   body.append(button("Disconnect local session",async()=>{await api("/integrations/colab/disconnect","POST");await load()}));
   const r=await api("/integrations/colab/resources");
   body.append(el("h3","Runtime eligibility"),table(["Variant","Accelerator","Shape","Eligible"],r.specs.map(x=>[x.key.variant||"—",x.key.accelerator||"—",x.key.shape||"—",x.eligible?"Yes":"No"])),el("h3","Assigned runtimes"));
   if(r.runtimes.length)body.append(table(["Runtime","Accelerator","Version"],r.runtimes.map(x=>[x.name,x.runtimeSpec.accelerator||"—",x.version||"—"])));
   else body.append(note("No assigned runtimes."));
  }catch(e){body.append(el("p",e.message,"error"))}
 }
 load();
}
