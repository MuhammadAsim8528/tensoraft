import {api,el,field,props,block,note} from "./ui.js";
export const methodOf=c=>c.method||"scratch";
export function familyOf(families,c){const f=families.find(x=>x.id===methodOf(c));if(!f)throw Error("Unknown model family");return f}
export function defaults(method){return {method,width:32,heads:4,layers:1,epochs:method==="pretrained_bert"?4:8,...(method==="scratch_lm"?{decoder:{context_length:64,ffn_multiplier:4,activation:"gelu_new",batch_size:8,learning_rate:0.003,seed:42}}:{})}}
export function designControls(parent,families,initial){
 const choice=field(parent,"Model family","select",methodOf(initial),families.map(f=>[f.id,f.name+" / "+f.task]));
 const detail=el("div",null,"stack");parent.append(detail);
 let controls={},decoderControls={};
 function redraw(){let f=familyOf(families,{method:choice.value}),same=methodOf(initial)===choice.value,c=same?initial:defaults(choice.value);
  detail.replaceChildren(note(f.description),props([["Task",f.task],["Initialization",f.initialization],["Data",f.dataset_format==="corpus"?"Plain-text corpus":"Labeled CSV"],["Runtime",f.dependencies_present?"Dependencies detected":"Required libraries missing"]]));
  controls={};decoderControls={};
  if(choice.value!=="pretrained_bert"){for(const [k,opts] of Object.entries({width:[16,32,64],heads:[2,4,8],layers:[1,2]}))controls[k]=field(detail,k,"select",c[k],opts.map(x=>[x,String(x)]))}
  else detail.append(note("Fixed pretrained dimensions: hidden size 128, two blocks, two attention heads."));
  controls.epochs=field(detail,"Epochs","select",c.epochs,Array.from({length:choice.value==="pretrained_bert"?4:12},(_,i)=>[i+1,String(i+1)]));
  if(choice.value==="scratch_lm"){
   const d=c.decoder||defaults("scratch_lm").decoder;
   detail.append(el("h3","Decoder and training settings"));
   for(const [key,label,opts] of [["context_length","Context length",[64,128]],["ffn_multiplier","Feed-forward expansion",[2,4]],["activation","Activation",["gelu_new","relu","silu"]],["batch_size","Batch size",[4,8]],["learning_rate","Learning rate",[0.001,0.003]]])decoderControls[key]=field(detail,label,"select",d[key],opts.map(x=>[x,String(x)]));
   decoderControls.seed=field(detail,"Training seed","input",d.seed);Object.assign(decoderControls.seed,{type:"number",min:"0",max:"2147483647",step:"1"});
  }
 }
 choice.onchange=redraw;redraw();
 return {read:()=>({...defaults(choice.value),...Object.fromEntries(Object.entries(controls).map(([k,v])=>[k,Number(v.value)])),...(choice.value==="scratch_lm"?{decoder:Object.fromEntries(Object.entries(decoderControls).map(([k,v])=>[k,k==="activation"?v.value:Number(v.value)]))}:{})}),choice}
}
export function planCard(parent,plan){
 parent.replaceChildren(el("h2","Design review"),props([["Family",plan.family.name],["Task",plan.family.task],["Initialization",plan.family.initialization],["Local data requirement",plan.family.requires_dataset?"Required":"Optional fixture"],["Maximum parameters",plan.estimated_max_parameters?.toLocaleString()??"Depends on vocabulary and labels"],["Epochs",plan.config.epochs]]));
 if(plan.config.decoder)parent.append(props(Object.entries(plan.config.decoder).map(([k,v])=>[k.replaceAll("_"," "),v])));
 const ol=el("ol");for(const step of plan.steps)ol.append(el("li",step));parent.append(ol,note(plan.limitations.join(" ")));
}
export function graphNodes(c){
 const method=methodOf(c),w=c.width,h=c.heads;
 if(method==="pretrained_bert")return [["embed","WordPiece embedding","Frozen · width 128"],["bert.0","Encoder block 01","Frozen · 2 attention heads"],["bert.1","Encoder block 02","Trainable · 2 attention heads"],["pool","Pooler","Trainable"],["head","Classification head","Trainable · dataset labels"]];
 if(method==="scratch_lm"){const d=c.decoder||defaults(method).decoder;return [["tokenizer","Byte-level BPE tokenizer","Train-only vocabulary · up to 512 tokens"],["embed","Token + position embedding","Width "+w+" · context "+d.context_length],...Array.from({length:c.layers},(_,i)=>["decoder."+i,"Causal decoder "+String(i+1).padStart(2,"0"),h+" heads · causal mask · MLP "+d.ffn_multiplier*w+" / "+d.activation]),["norm","Final layer normalization","Width "+w],["head","Language modeling head","Vocabulary logits · tied embeddings"]]}
 return [["embed","Token embedding","Width "+w],["pos","Position embedding","Sequence length 24"],...Array.from({length:c.layers},(_,i)=>["encoder."+i,"Encoder block "+String(i+1).padStart(2,"0"),w+" hidden · "+h+" attention heads"]),["pool","Mean pooling","Masked sequence reduction"],["head","Classification head","Dataset-defined labels"]];
}
export function metricsFor(m){
 if(!m)return [];
 return [["Initialization",m.initialization],["Parameters",m.parameters?.toLocaleString()??"—"],...(m.task==="causal_lm"?[["Vocabulary",m.vocab_size],["Context",m.context_length],["Test perplexity",m.test.perplexity.toFixed(3)],["Test loss",m.test.loss.toFixed(4)],["Held-out target tokens",m.test.count],["Activation",m.decoder?.activation??"—"],["Feed-forward multiplier",m.decoder?.ffn_multiplier??"—"],["Training seed",m.decoder?.seed??"—"]]:[["Test accuracy",(m.test.accuracy*100).toFixed(1)+"%"],["Macro F1",m.test.macro_f1.toFixed(3)],["Test examples",m.test.count]]),["Training seconds",m.seconds]]
}
export function scoreLabel(m){return !m?"—":m.task==="causal_lm"?"PPL "+m.test.perplexity.toFixed(2):"F1 "+m.test.macro_f1.toFixed(3)}
export function datasetView(r,p,family,button,onSaved){
 const corpus=family.dataset_format==="corpus",b=block(r,corpus?"Training corpus":"Labeled dataset");
 b.append(note(corpus?"UTF-8 plain text, one distinct document per line. 15–256 documents, total 32 KiB, each document at most 1,000 bytes. Equivalent documents are deduplicated before splitting. Tokenizer training uses only training documents.":"CSV header: text,label. Up to 1 MB / 2,000 rows, 2–8 labels, at least 10 distinct examples per label. Equivalent text is deduplicated."));
 let file=el("input");file.type="file";file.accept=corpus?".txt,text/plain":".csv,text/csv";file.setAttribute("aria-label",corpus?"Corpus text file":"Labeled CSV");b.append(file);
 let paste=corpus?field(b,"Or paste documents (one per line)","textarea",""):null;
 b.append(button("Import as new revision",async()=>{
  if(file.files[0]&&paste?.value.trim())throw Error("Choose a file or pasted corpus, not both");
  let selected=file.files[0],content=selected?await selected.text():paste?.value;
  if(!content?.trim())throw Error(corpus?"Choose or paste a corpus":"Choose a CSV");
  if(new TextEncoder().encode(content).length>(corpus?32768:1000000))throw Error("Dataset exceeds byte limit");
  const body={expected_revision:p.rev,[corpus?"text_corpus":"csv_text"]:content};let result=await api("/projects/"+p.id+"/dataset","POST",body);await onSaved(result.project)
 },"primary spaced"));
 let summary=block(r,"Dataset summary");api("/projects/"+p.id+"/dataset").then(d=>{
  summary.append(props([["Source",d.mode],["Format",d.format],...(d.labels?[["Labels",d.labels.join(", ")]]:[]),["Training",d.counts[0]],["Validation",d.counts[1]],["Test",d.counts[2]],["Deduplicated",d.duplicates_removed??"—"],...(d.utf8_bytes?[["Corpus bytes",d.utf8_bytes]]:[])]));
  if(d.mode==="missing")summary.append(note("A compatible dataset must be imported before training."));
 }).catch(e=>summary.append(el("p",e.message,"error")))
}
export function playground(r,runs,selected,button,release=false){
 const b=block(r,release?"Export model":"Model inference");
 const choose=field(b,"Run","select",selected?.state==="succeeded"?selected.id:runs[0].id,runs.map(x=>[x.id,x.id.slice(0,8)+" · rev "+x.rev+" · "+(methodOf(x.config)==="scratch_lm"?"Text generation":"Classification")]));
 if(release){b.append(note("The archive contains actual weights, tokenizer or vocabulary, recipe, evaluation and checksums. Raw training data is not included. Small models can still memorize their data."),button("Download model",()=>{location.href="/api/runs/"+choose.value+"/export"},"primary"));return}
 let form=el("div",null,"stack"),result=block(r,"Output");b.append(form);
 let version=0;
 function render(){
  const run=runs.find(x=>x.id===choose.value),lm=methodOf(run.config)==="scratch_lm";version++;form.replaceChildren();result.replaceChildren(el("h2","Output"),note("Run inference with the selected trained artifact."));
  const input=field(form,lm?"Completion prompt":"Input text","textarea","");
  input.placeholder=lm?"Type a prefix for your model to continue":"Enter text to classify";
  const max=lm?field(form,"Maximum new tokens","select",16,[8,16,24,32].map(x=>[x,String(x)])):null;
  const temp=lm?field(form,"Sampling temperature","select","0",[["0","Greedy (deterministic)"],["0.5","0.5"],["0.8","0.8"],["1","1.0"]]):null;
  const seed=lm?field(form,"Sampling seed","input","42"):null;
  if(seed){seed.type="number";seed.min="0";seed.max="2147483647";seed.step="1"}
  const go=button(lm?"Generate text":"Run inference",async()=>{
   if(!input.value.trim())throw Error("Enter input text");let id=++version;go.disabled=true;
   try{
    let body={text:input.value};if(lm)Object.assign(body,{max_new_tokens:Number(max.value),temperature:Number(temp.value),seed:Number(seed.value)});
    let d=await api("/runs/"+run.id+"/predict","POST",body);if(id!==version)return;
    result.replaceChildren(el("h2",lm?"Generated continuation":"Prediction"));
    if(lm){result.append(el("pre",d.continuation||"(Model emitted end-of-sequence)"),props([["Generated tokens",d.generated_tokens],["Prompt truncated",d.prompt_truncated?"Yes":"No"],["Stop reason",d.stop_reason]]),note("Generated by your exported model weights locally, not a connected chatbot."))}
    else{result.append(el("div",d.label,"metric"));let bars=el("div",null,"bars");for(let [label,score] of Object.entries(d.scores)){let line=el("div",null,"row between");line.append(el("span",label),el("span",(score*100).toFixed(1)+"%","mono"));let bar=el("div",null,"bar"),i=el("i");i.style.width=score*100+"%";bar.append(i);bars.append(line,bar)}result.append(bars,note("Softmax scores are not calibrated confidence."))}
   }finally{go.disabled=false}
  },"primary");form.append(go,note(lm?"This tiny decoder learns continuation patterns. It is not a general-purpose chat assistant.":"Classification uses the saved model and label vocabulary."))
 }
 choose.onchange=render;render();
}
