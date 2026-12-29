// Scope decoder reads explicitly named local files only. The search stage
// receives bounded text, with a stable locator attached to each independent line.
import { spawnSync } from 'node:child_process';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { here,home,resolvePython } from './runtime.mjs';

const check=(ok,code)=>{if(!ok)throw Error(code)};

function preview(text,offset,n,length){
  let a=Math.max(0,offset-n),b=Math.min(text.length,offset+length+n);
  if(a&&/[\udc00-\udfff]/.test(text[a]))a--;
  if(b<text.length&&/[\udc00-\udfff]/.test(text[b]))b++;
  return {text:text.slice(a,b),leadingCut:a>0,trailingCut:b<text.length};
}

function at(segments,indices,hit,query,radius){
  const i=hit.line-1;
  check(i>=0&&i<segments.length,'BAD_LINE_INDEX');
  const offset=hit.offset-indices[i];
  const [location,text]=segments[i];
  check(offset>=0&&text.slice(offset,offset+query.length)===query,'POSITION_MISMATCH');
  const result={...location,offset_utf16:offset};
  if(radius)result.context=preview(text,offset,radius,query.length);
  return result;
}

export async function searchScope(scope,{context=0,backend='auto'}={}){
  check(Number.isInteger(context)&&context>=0&&context<=96,'BAD_CONTEXT_SIZE');
  check(['auto','js','wasm-simd'].includes(backend),'BAD_SEARCH_BACKEND');
  const {searchSources}=await import(pathToFileURL(resolve(home,'web/scripts/research.mjs')).href);
  const {terms,sources,mode}=scope;
  const parts=terms.filter(t=>t.match==='contains');
  const full=new Set(terms.filter(t=>t.match==='entire').map(t=>t.text));
  const found=terms.map(t=>({id:t.id,match:t.match,results:[]}));
  const copies=new Map(),documents=[];
  let size=0;
  for(const {id,origin,same_file_as,segments,scope:selection} of sources){
    const starts=[],equal=new Map();
    let position=0;
    const merged=segments.map(([where,text],i)=>{
      starts.push(position);
      if(full.has(text)){
        if(!equal.has(text))equal.set(text,[]);
        const hits=equal.get(text);
        if(hits.length<2)hits.push({line:i+1,offset:position});
      }
      position+=text.length+1;
      return text;
    }).join('\n');
    const data=parts.length?searchSources([{id,text:merged}],parts.map(t=>t.text),{backend})[0]:null;
    const entry={id,scope:selection,segments:segments.length,backend:data?.backend??'whole-line'};
    if(origin)entry.origin=origin;
    if(same_file_as)entry.same_file_as=same_file_as;
    if(copies.has(merged))entry.same_selection_as=copies.get(merged);
    else copies.set(merged,id);
    documents.push(entry);
    let next=0;
    for(const [index,term] of terms.entries()){
      const hits=term.match==='entire'?(equal.get(term.text)??[]):data.matches[next++].hits;
      const row={source:id,status:['missing','unique','multiple'][hits.length],
        locations:hits.map(hit=>at(segments,starts,hit,term.text,context))};
      size+=Buffer.byteLength(JSON.stringify(row));
      check(size<=2*1024*1024,'REDUCE_SEARCH_SCOPE');
      found[index].results.push(row);
    }
  }
  // Identical passages or shared origins are evidence for review. They are
  // deliberately not interpreted as factual support or a source count.
  return {read_only:true,mode,sources:documents,terms:found};
}

export async function runFind(args){
  const [file,...rest]=args;
  check(file&&rest.length,'CHECK_SEARCH_ARGUMENTS');
  let context=0;
  const inputs=[];
  for(let i=0;i<rest.length;){
    const key=rest[i++];
    if(key==='--context'&&!context){
      const value=rest[i++];
      check(typeof value==='string'&&/^[1-9][0-9]?$/.test(value)&&Number(value)<=96,'BAD_CONTEXT_SIZE');
      context=Number(value);
    }else{
      check(key==='--source'&&i+1<rest.length&&/^[a-z][a-z0-9_-]{0,39}$/.test(rest[i])&&
            !rest[i+1].startsWith('-'),'CHECK_SOURCE_ARGUMENTS');
      inputs.push(key,rest[i++],rest[i++]);
    }
  }
  check(inputs.length&&inputs.length<=96&&(!file.startsWith('-')||file==='-'),'CHECK_SEARCH_ARGUMENTS');
  const runner=resolvePython().files;
  check(runner,'CHECK_DOCUMENT_PYTHON');
  const p=spawnSync(runner,['-I','-B','-X','utf8',resolve(here,'search_scope.py'),file,...inputs],{
    stdio:[file==='-'?'inherit':'ignore','pipe','pipe'],maxBuffer:34*1024*1024,
    windowsHide:true,shell:false,timeout:30000});
  if(p.status!==0){
    let code='SEARCH_DECODE_FAILED';
    try{
      const offer=JSON.parse(p.stderr.toString('utf8')).error;
      if(/^[A-Z_]{2,64}$/.test(offer))code=offer;
    }catch{}
    throw Error(code);
  }
  try{
    const payload=JSON.parse(p.stdout.toString('utf8'));
    return await searchScope(payload,{context});
  }finally{p.stdout.fill(0)}
}
