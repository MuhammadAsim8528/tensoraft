// Layout preferences stay local to the browser; never alter project state.
const $=s=>document.querySelector(s);
export function setupLayout(){
 const media=matchMedia("(max-width: 920px)"),shell=$(".shell"),main=$(".workspace"),header=$(".top"),scrim=$("#panel-scrim");
 const panels={rail:$("#rail"),inspector:$("#inspector-panel")},toggles={rail:$("#toggle-rail"),inspector:$("#toggle-inspector")};
 const defaultPrefs={rail:true,inspector:true};let prefs={...defaultPrefs};
 try{const saved=JSON.parse(localStorage.getItem("tensoraft.layout")||"{}");for(const key of Object.keys(prefs))if(typeof saved[key]==="boolean")prefs[key]=saved[key]}catch{}
 let drawer=null;
 function persist(){try{localStorage.setItem("tensoraft.layout",JSON.stringify(prefs))}catch{}}
 function apply(){
  const narrow=media.matches; shell.classList.toggle("narrow",narrow);
  const modal=narrow&&drawer!==null;
  for(const key of Object.keys(panels)){
   const p=panels[key],open=narrow?drawer===key:prefs[key];
   p.hidden=!open;toggles[key].setAttribute("aria-expanded",String(open));
   toggles[key].title=(open?"Hide ":"Show ")+(key==="rail"?"navigation":"inspector");
   p.classList.toggle("drawer-open",narrow&&open);
   if(narrow&&open){p.setAttribute("role","dialog");p.setAttribute("aria-modal","true")}else{p.removeAttribute("role");p.removeAttribute("aria-modal")}
   p.querySelector(".panel-close").hidden=!narrow;
  }
  shell.classList.toggle("rail-hidden",!prefs.rail);
  shell.classList.toggle("inspector-hidden",!prefs.inspector);
  scrim.hidden=!modal;main.inert=modal;header.inert=modal;
 }
 function change(key){
  if(media.matches){drawer=drawer===key?null:key;apply();if(drawer)panels[key].querySelector(".panel-close").focus();else toggles[key].focus()}
  else{prefs[key]=!prefs[key];persist();apply();toggles[key].focus()}
 }
 function close(){if(!drawer)return;const key=drawer;drawer=null;apply();toggles[key].focus()}
 for(const key of Object.keys(panels)){toggles[key].onclick=()=>change(key);panels[key].querySelector(".panel-close").onclick=close}
 scrim.onclick=close;
 media.addEventListener("change",()=>{const was=drawer;drawer=null;apply();if(was)toggles[was].focus()});
 document.addEventListener("keydown",e=>{
  if(!drawer||!media.matches)return;
  if(e.key==="Escape"){e.preventDefault();close();return}
  if(e.key!=="Tab")return;
  const items=[...panels[drawer].querySelectorAll("button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href]")].filter(x=>x.getClientRects().length&&!x.hidden);
  if(!items.length)return;
  if(e.shiftKey&&document.activeElement===items[0]){e.preventDefault();items.at(-1).focus()}
  else if(!e.shiftKey&&document.activeElement===items.at(-1)){e.preventDefault();items[0].focus()}
 });
 apply();return {closeNavigation:()=>{if(drawer==="rail")close()},revealInspector:()=>{if(media.matches){if(drawer!=="inspector")change("inspector")}else if(!prefs.inspector){prefs.inspector=true;persist();apply()}}};
}
