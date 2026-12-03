import {el,field,block,note} from "./ui.js";
export const MODES=[["beginner","Beginner","Guided model design, plain-language help and fewer technical controls."],["intermediate","Intermediate","Review model architecture, data, experiments and deployment."],["power","Power User","Full workbench, revisions, operations and detailed configuration."]];
export function mode(){return MODES.some(x=>x[0]===localStorage.getItem("tensoraft.mode"))?localStorage.getItem("tensoraft.mode"):"beginner"}
export function setMode(value){if(!MODES.some(x=>x[0]===value))return;localStorage.setItem("tensoraft.mode",value);document.documentElement.dataset.experience=value;window.dispatchEvent(new Event("tensoraft-mode"))}
export function experienceSettings(root){
 const b=block(root,"Experience");
 const select=field(b,"Workspace mode","select",mode(),MODES.map(x=>x.slice(0,2)));
 select.onchange=()=>setMode(select.value);
 b.append(note("Experience is a presentation preference, not a permission boundary. Your projects and model revisions are retained when switching modes."));
}
export function welcome(root,projects,button,openProject,onNew,onProjects){
 const hero=el("section",null,"welcome-hero");
 hero.append(el("p","T E N S O R A F T","eyebrow"),el("h1","Build, fine-tune and deploy AI models"),el("p","From idea to a tested model, in one workspace.","muted"));
 root.append(hero);
 if(!localStorage.getItem("tensoraft.mode")){
  const modes=block(root,"Choose your experience");
  const options=el("div",null,"mode-options");let selected="beginner";
  const choices=MODES.map(([id,name,detail])=>{
   const c=button("",()=>{selected=id;choices.forEach((x,j)=>x.setAttribute("aria-pressed",String(MODES[j][0]===id)))});
   c.className="mode-choice";c.setAttribute("aria-pressed",String(id===selected));c.append(el("strong",name),el("span",detail,"muted"));return c
  });
  options.append(...choices);modes.append(options,button("Continue",()=>{setMode(selected);modes.remove()},"primary"));
 }
 const actions=el("div",null,"row welcome-actions");actions.append(button("Build a model",onNew,"primary"),button("Browse projects",onProjects));root.append(actions);
 if(projects.length){
  const recent=block(root,"Continue working");
  const list=el("div",null,"recent-projects");
  for(const p of projects.slice(0,3)){
   const tile=button("",()=>openProject(p));tile.className="recent-project";tile.append(el("strong",p.title),el("span","Revision "+p.rev+" · "+(p.config?.method||"scratch"),"muted"));list.append(tile)
  }
  recent.append(list);
 }
}
