import {api,el,field,props,block,note,table} from "./ui.js";
export const methodOf=c=>c.method||"scratch";
export function familyOf(families,c){const f=families.find(x=>x.id===methodOf(c));if(!f)throw Error("Unknown model family");return f}
const names={width:"Hidden width",heads:"Attention heads",layers:"Blocks",epochs:"Epochs",sequence_length:"Sequence length",context_length:"Context length",ffn_multiplier:"Feed-forward expansion",activation:"Activation",dropout:"Dropout",norm_first:"Normalization order",pooling:"Pooling",batch_size:"Batch size",learning_rate:"Learning rate",weight_decay:"Weight decay",seed:"Training seed",classifier_dropout:"Classifier dropout",train_embeddings:"Embeddings",train_block_0:"Encoder block 01",train_block_1:"Encoder block 02",train_pooler:"Pooler"};
const nameOf=k=>names[k]||k.replaceAll("_"," ");
function valueLabel(key,v){
 if(key==="norm_first")return v?"Pre-norm":"Post-norm";
 if(key.startsWith("train_"))return v?"Trainable":"Frozen";
 if(key==="pooling")return {mean:"Masked mean",max:"Masked max",first:"First token"}[v];
 if(key==="ffn_multiplier")return v+"×";
 if(key==="dropout"||key==="classifier_dropout")return (v*100).toFixed(0)+"%";
 return String(v)
}
export function defaults(families,method){return structuredClone(familyOf(families,{method}).defaults)}
export function effectiveConfig(families,c){
 const f=familyOf(families,c),key=f.design.option_key,base=defaults(families,f.id),out={...base,...structuredClone(c)};
 out[key]={...base[key],...(c[key]||{})};
 if(f.id==="scratch")out.encoder.blocks=Array.from({length:out.layers},(_,i)=>({...f.design.block_default,...(c.encoder?.blocks?.[i]||{})}));
 return out
}
function enumControl(parent,key,choices,current){
 const input=field(parent,nameOf(key),"select",String(current),choices.map(v=>[String(v),valueLabel(key,v)]));
 return ()=>{const v=choices.find(v=>String(v)===input.value);if(v===undefined)throw Error("Choose "+nameOf(key));return v}
}
function groupControls(parent,choices,values,keys=Object.keys(choices)){
 const readers={};for(const k of keys)if(choices[k])readers[k]=enumControl(parent,k,choices[k],values[k]);
 if(keys.includes("seed")&&Object.hasOwn(values,"seed")){
  const x=field(parent,nameOf("seed"),"input",values.seed);Object.assign(x,{type:"number",min:"0",max:"2147483647",step:"1"});
  readers.seed=()=>{const v=Number(x.value);if(!x.value.trim()||!Number.isInteger(v)||v<0||v>2147483647)throw Error("Invalid training seed");return v}
 }
 return ()=>Object.fromEntries(Object.entries(readers).map(([k,read])=>[k,read()]))
}
export function designControls(parent,families,initial){
 const choice=field(parent,"Model family","select",methodOf(initial),families.map(f=>[f.id,f.name+" / "+f.task]));
 const detail=el("div",null,"stack");parent.append(detail);
 let read=()=>defaults(families,choice.value);
 function redraw(){
  const f=familyOf(families,{method:choice.value}),d=f.design,key=d.option_key,c=effectiveConfig(families,methodOf(initial)===f.id?initial:f.defaults);
  detail.onchange=null;detail.replaceChildren(note(f.description),props([["Task",f.task],["Initialization",f.initialization],["Data",f.dataset_format==="corpus"?"Plain-text corpus":"Labeled CSV"],["Runtime",f.dependencies_present?"Dependencies detected":"Required libraries missing"]]));
  if(d.fixed)detail.append(props(Object.entries(d.fixed).map(([k,v])=>[nameOf(k),v])));
  const top=groupControls(detail,d.top_choices,c);
  detail.append(el("h3",({scratch:"Encoder and training settings",pretrained_bert:"Fine-tuning and training settings",scratch_lm:"Decoder and training settings"})[f.id]));
  const options=groupControls(detail,d.choices,c[key],[...Object.keys(d.choices),"seed"]);
  let blockReaders=[],blockArea=null;
  if(f.id==="scratch"){
   detail.append(note("Each block has independent feed-forward width, activation, dropout and normalization. Token width and attention head count are shared."));blockArea=el("div",null,"stack");detail.append(blockArea);
   function drawBlocks(values){
    const count=top().layers;blockArea.replaceChildren();blockReaders=[];
    for(let i=0;i<count;i++){const section=block(blockArea,"Encoder block "+String(i+1).padStart(2,"0"));blockReaders.push(groupControls(section,d.block_choices,values[i]||d.block_default))}
   }
   drawBlocks(c.encoder.blocks);
   detail.onchange=e=>{if(e.target.closest("label")?.firstElementChild?.textContent===nameOf("layers")){let values=blockReaders.map(fn=>fn());drawBlocks(values)}};
  }
  if(f.id==="pretrained_bert")detail.append(note("The classification head is always trainable. Frozen groups retain their original weights. Width, attention heads and layer count are fixed by the checkpoint."));
  read=()=>{const next={...defaults(families,f.id),...top(),[key]:options()};if(f.id==="scratch")next.encoder.blocks=blockReaders.map(fn=>fn());return next}
 }
 choice.onchange=redraw;redraw();return {read:()=>read(),choice}
}
export function planCard(parent,plan){
 parent.replaceChildren(el("h2","Design review"),props([["Family",plan.family.name],["Task",plan.family.task],["Initialization",plan.family.initialization],["Local data requirement",plan.family.requires_dataset?"Required":"Optional fixture"],["Maximum parameters",plan.estimated_max_parameters?.toLocaleString()??"Depends on vocabulary and labels"],["Maximum trainable parameters",plan.estimated_max_trainable_parameters?.toLocaleString()??"Depends on model"],["Epochs",plan.config.epochs]]));
 const c=plan.config,key=c.encoder?"encoder":c.bert?"bert":"decoder";parent.append(props(Object.entries(c[key]).filter(([k])=>k!=="blocks").map(([k,v])=>[nameOf(k),valueLabel(k,v)])));
 for(const [i,b] of (c.encoder?.blocks||[]).entries())parent.append(el("h3","Block "+(i+1)),props(Object.entries(b).map(([k,v])=>[nameOf(k),valueLabel(k,v)])));
 const ol=el("ol");for(const step of plan.steps)ol.append(el("li",step));parent.append(ol,note(plan.limitations.join(" ")));
}
export function graphNodes(families,raw){
 const c=effectiveConfig(families,raw),method=methodOf(c),w=c.width,h=c.heads;
 if(method==="pretrained_bert"){const d=c.bert,status=k=>d[k]?"Trainable":"Frozen";return [["embed","WordPiece embedding",status("train_embeddings")+" · width 128 · sequence "+d.sequence_length],["bert.0","Encoder block 01",status("train_block_0")+" · 2 attention heads · FFN 512"],["bert.1","Encoder block 02",status("train_block_1")+" · 2 attention heads · FFN 512"],["pool","Pooler",status("train_pooler")],["head","Classification head","Trainable · dropout "+valueLabel("classifier_dropout",d.classifier_dropout)]]}
 if(method==="scratch_lm"){const d=c.decoder;return [["tokenizer","Byte-level BPE tokenizer","Train-only vocabulary · up to 512 tokens"],["embed","Token + position embedding","Width "+w+" · context "+d.context_length],...Array.from({length:c.layers},(_,i)=>["decoder."+i,"Causal decoder "+String(i+1).padStart(2,"0"),h+" heads · causal mask · MLP "+d.ffn_multiplier*w+" / "+d.activation]),["norm","Final layer normalization","Width "+w],["head","Language modeling head","Vocabulary logits · tied embeddings"]]}
 const d=c.encoder;return [["embed","Token embedding","Width "+w+" · train-only vocabulary"],["pos","Position embedding","Sequence length "+d.sequence_length],...d.blocks.map((b,i)=>["encoder."+i,"Encoder block "+String(i+1).padStart(2,"0"),h+" heads · FFN "+b.ffn_multiplier*w+" · "+b.activation+" · "+valueLabel("norm_first",b.norm_first)]),["pool","Sequence pooling",valueLabel("pooling",d.pooling)],["head","Classification head","Dataset-defined labels"]];
}
export function architectureEditor(parent,families,raw,node){
 const c=effectiveConfig(families,raw),f=familyOf(families,c),d=f.design,key=d.option_key,opts=c[key];let topKeys=[],optionKeys=[],blockIndex=null;
 if(f.id==="scratch"){
  if(node==="embed")topKeys=["width"];
  else if(node==="pos")optionKeys=["sequence_length"];
  else if(node.startsWith("encoder.")){blockIndex=Number(node.split(".")[1]);topKeys=["heads"];parent.append(note("Block-specific settings apply only to this block; attention head count is shared."))}
  else if(node==="pool")optionKeys=["pooling"];
 }else if(f.id==="pretrained_bert"){
  optionKeys=({embed:["train_embeddings","sequence_length"],"bert.0":["train_block_0"],"bert.1":["train_block_1"],pool:["train_pooler"],head:["classifier_dropout"]})[node]||[];
  parent.append(note("Pretrained checkpoint dimensions are fixed. Weight groups can be frozen or trained without changing their shapes."));
 }else if(node==="embed"){topKeys=["width"];optionKeys=["context_length"]}
 else if(node.startsWith("decoder.")){topKeys=["heads","layers"];optionKeys=["ffn_multiplier","activation"];parent.append(note("These portable GPT-style settings apply to all decoder blocks."))}
 if(!topKeys.length&&!optionKeys.length&&blockIndex===null){parent.append(note("This node has a fixed contract in this model family. Use Full model design for training settings."));return null}
 const top=groupControls(parent,d.top_choices,c,topKeys),option=groupControls(parent,d.choices,opts,optionKeys),readBlock=blockIndex===null?null:groupControls(parent,d.block_choices,opts.blocks[blockIndex]);
 return ()=>{const next=structuredClone(c);Object.assign(next,top());Object.assign(next[key],option());if(readBlock)Object.assign(next.encoder.blocks[blockIndex],readBlock());return next}
}
export function configDiff(before,after,prefix=""){
 const rows=[];for(const k of Object.keys(after)){
  if(k==="dataset_id")continue;
  const path=prefix?prefix+"."+k:k,v=after[k],old=before?.[k];
  if(v!==null&&typeof v==="object")rows.push(...configDiff(old,v,path));
  else if(old!==v)rows.push([path,String(old??"—")+" → "+String(v)])
 }return rows
}
export function metricsFor(m){
 if(!m)return [];
 const base=[["Initialization",m.initialization],["Parameters",m.parameters?.toLocaleString()??"—"],...(m.trainable_parameters!=null?[[m.provenance_trust?"Configured trainable parameters":"Trainable parameters",m.trainable_parameters.toLocaleString()]]:[])];
 if(m.task==="causal_lm")base.push(["Vocabulary",m.vocab_size],["Context",m.context_length],["Test perplexity",m.test.perplexity.toFixed(3)],["Test loss",m.test.loss.toFixed(4)],["Held-out target tokens",m.test.count],["Activation",m.decoder?.activation??"—"],["Feed-forward multiplier",m.decoder?.ffn_multiplier??"—"],["Training seed",m.decoder?.seed??"—"]);
 else base.push(["Test accuracy",(m.test.accuracy*100).toFixed(1)+"%"],["Macro F1",m.test.macro_f1.toFixed(3)],["Test examples",m.test.count],...(m.sequence_length?[["Sequence length",m.sequence_length]]:[]));
 return [...base,...(m.provenance_trust?[["Origin","Imported notebook"],["Trust","User-reported training"],["Evaluation","Recomputed locally"],["Reported runtime",m.reported_device],["Verification seconds",m.seconds]]:[["Training seconds",m.seconds]])]
}
export function evaluationDetails(parent,m){
 if(m.parameter_groups){const section=block(parent,"Parameter groups");section.append(table(["Group","Parameters","Policy"],Object.entries(m.parameter_groups).map(([k,v])=>[k,v.parameters.toLocaleString(),v.trainable?"Trainable":"Frozen"])));if(m.frozen_parameters_verified)section.append(note(Object.values(m.parameter_groups).some(v=>!v.trainable)?"Frozen parameter hashes verified unchanged.":"All parameter groups were trainable."))}
 if(m.test?.per_class&&m.labels){const section=block(parent,"Held-out class metrics");section.append(table(["Class","Precision","Recall","F1","Support"],m.test.per_class.map((x,i)=>[m.labels[i],x.precision.toFixed(3),x.recall.toFixed(3),x.f1.toFixed(3),x.support])));section.append(el("h3","Confusion matrix"),note("Rows = true classes; columns = predicted classes."),table(["True / predicted",...m.labels],m.test.confusion_matrix.map((r,i)=>[m.labels[i],...r])))}
 if(m.history?.length){const section=block(parent,"Epoch history"),lm=m.task==="causal_lm";section.append(table(["Epoch","Training loss",lm?"Validation perplexity":"Validation macro F1"],m.history.map(x=>[x.epoch,x.loss.toFixed(4),lm?x.validation.perplexity.toFixed(3):x.validation.macro_f1.toFixed(3)])))}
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
 const choose=field(b,"Run","select",selected?.state==="succeeded"?selected.id:runs[0].id,runs.map(x=>[x.id,x.id.slice(0,8)+" · rev "+x.rev+" · "+(methodOf(x.config)==="scratch_lm"?"Text generation":"Classification")+(x.metrics?.provenance_trust?" · Imported":"")]));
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
