import {api,el,field,block,note,props} from "./ui.js";

const labels={stored_unverified:"Saved securely · not yet verified",environment_unverified:"Environment configured · not yet verified",not_configured:"Not connected",vault_unavailable:"Credential vault unavailable"};

export function integrationSettings(root,button){
 const section=block(root,"Accounts and API providers");
 const content=el("div",null,"stack");
 section.append(note("Credentials are stored on this Windows computer, never in project files or browser storage. Saving a key does not verify provider access."),content);
 let active=true;
 async function load(){
   if(!active)return;
   content.replaceChildren(el("p","Checking integrations…","muted"));
   try{
     const data=await api("/integrations");
     if(!active)return;
     content.replaceChildren();
     const account=el("section",null,"provider-row");
     account.append(el("h3","Google account"),props([["OAuth client",data.google.configured?"Configured":"Not configured"],["Identity",data.google.identity?.email||"Not signed in"]]));
     if(data.google.identity) account.append(button("Sign out",async()=>{await api("/integrations/google/logout","POST");await load()}));
     else if(data.google.configured){
       const signIn=el("a","Continue with Google");signIn.href="/api/integrations/google/start";signIn.className="primary";account.append(signIn);
       account.append(note("Register this exact authorized redirect URI in Google Cloud before sign-in: "+data.google.redirect_uri));
     }else account.append(note("Import a Google web OAuth client with provision_google.py. Do not paste a client secret into a project."));
     account.append(note("Local identity pilot only. Google sign-in does not currently isolate projects or authorize cloud compute."));
     content.append(account);
     for(const provider of data.providers){
       const row=el("section",null,"provider-row");
       row.append(el("h3",provider.name),el("p",labels[provider.state]||provider.state,"muted"));
       const key=field(row,"API token","input","");key.type="password";key.autocomplete="off";key.spellcheck=false;key.maxLength=8192;
       const feedback=el("p","","muted"),actions=el("div",null,"row");
       const save=button("Save securely",async()=>{
         if(!key.value.trim()){feedback.textContent="Enter a token first.";return}
         save.disabled=true;remove.disabled=true;
         try{await api("/integrations/keys/"+provider.id,"POST",{value:key.value.trim()});key.value="";await load()}
         catch(e){feedback.textContent=e.message;feedback.className="error"}
         finally{save.disabled=false;remove.disabled=false}
       },"primary");
       const remove=button("Remove saved token",async()=>{
         save.disabled=true;remove.disabled=true;
         try{await api("/integrations/keys/"+provider.id,"DELETE");key.value="";await load()}
         catch(e){feedback.textContent=e.message;feedback.className="error"}
         finally{save.disabled=false;remove.disabled=false}
       });
       actions.append(save,remove); if(["openai","anthropic","gemini","openrouter","groq","huggingface"].includes(provider.id)){const check=button("Test connection",async()=>{check.disabled=true;try{const r=await api("/integrations/keys/"+provider.id+"/check","POST");feedback.textContent=r.detail;feedback.className="muted"}catch(e){feedback.textContent=e.message;feedback.className="error"}finally{check.disabled=false}});actions.append(check)}row.append(actions,feedback);content.append(row);
     }
   }catch(e){content.replaceChildren(el("p",e.message,"error"))}
 }
 load();
 return ()=>{active=false};
}
