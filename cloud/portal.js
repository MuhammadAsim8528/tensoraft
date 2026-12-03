"use strict";
const $=id=>document.getElementById(id),status=text=>{$("status").textContent=text};
let cfg,token=null,expires=0,pending=null;
const redirect=location.origin+"/";
const encode=bytes=>btoa(String.fromCharCode(...bytes)).replaceAll("+","-").replaceAll("/","_").replaceAll("=","");
const random=()=>encode(crypto.getRandomValues(new Uint8Array(48)));
async function request(path,method="GET",body){
 if(!token||Date.now()>=expires)throw Error("Session expired; sign in again.");
 const r=await fetch(path,{method,headers:{"Authorization":"Bearer "+token,"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body),cache:"no-store",redirect:"error"});
 const d=await r.json();if(!r.ok)throw Error(d.detail||"Cloud request failed");return d
}
async function list(){
 const data=await request("/api/projects"),root=$("projects");root.replaceChildren();
 if(!data.projects.length){root.textContent="No projects yet.";return}
 for(const p of data.projects){const row=document.createElement("article"),h=document.createElement("strong"),text=document.createElement("p");h.textContent=p.title;text.textContent=p.objective||"No objective";row.append(h,text);root.append(row)}
 if(data.truncated)root.append(document.createTextNode("Showing the first 100 projects."));
}
function loggedIn(){$("auth").hidden=true;$("workspace").hidden=false}
async function initialize(){
 try{
  const r=await fetch("/config",{cache:"no-store"});if(!r.ok)throw Error("Cloud configuration unavailable");cfg=await r.json();
  const query=new URLSearchParams(location.search),code=query.get("code"),error=query.get("error"),returnedState=query.get("state");
  if(code||error){
   const saved=JSON.parse(sessionStorage.getItem("tf-oauth")||"null");sessionStorage.removeItem("tf-oauth");history.replaceState(null,"",redirect);
   if(error||!saved||saved.state!==returnedState||Date.now()-saved.created>600000)throw Error("Sign-in failed or expired. Start again.");
   const reply=await fetch(cfg.domain+"/oauth2/token",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded"},body:new URLSearchParams({grant_type:"authorization_code",client_id:cfg.client_id,code,redirect_uri:redirect,code_verifier:saved.verifier}),redirect:"error"});
   if(!reply.ok)throw Error("Google sign-in could not be completed.");
   const tokens=await reply.json();if(!tokens.access_token)throw Error("No access token returned");
   token=tokens.access_token;expires=Date.now()+Number(tokens.expires_in||0)*1000;loggedIn();await list();status("Signed in to AWS staging.");
  }
 }catch(e){status(e.message)}finally{$("signin").disabled=!cfg}
}
$("signin").onclick=async()=>{
 try{const state=random(),verifier=random(),challenge=encode(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(verifier))));
 sessionStorage.setItem("tf-oauth",JSON.stringify({state,verifier,created:Date.now()}));
 const q=new URLSearchParams({client_id:cfg.client_id,response_type:"code",scope:"openid email profile",redirect_uri:redirect,state,code_challenge:challenge,code_challenge_method:"S256",identity_provider:"Google"});
 location.assign(cfg.domain+"/oauth2/authorize?"+q)}catch(e){status(e.message)}
};
$("logout").onclick=()=>{token=null;expires=0;sessionStorage.removeItem("tf-oauth");location.assign(cfg.domain+"/logout?"+new URLSearchParams({client_id:cfg.client_id,logout_uri:redirect}))};
$("refresh").onclick=()=>list().catch(e=>status(e.message));
$("create").onsubmit=async e=>{
 e.preventDefault();$("submit").disabled=true;
 const title=$("title").value.trim(),objective=$("objective").value;
 if(!pending||pending.title!==title||pending.objective!==objective)pending={id:crypto.randomUUID(),title,objective};
 try{await request("/api/projects","POST",pending);pending=null;$("create").reset();await list();status("Project created.")}
 catch(e){status(e.message)}finally{$("submit").disabled=false}
};
initialize();
