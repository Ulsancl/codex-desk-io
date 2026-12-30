import {execFile} from 'node:child_process';
import {resolve} from 'node:path';
import {promisify} from 'node:util';
import {pathToFileURL} from 'node:url';
import {here,home,releaseVersion,health,resolvePython} from './runtime.mjs';
import {scanBytes} from './scan.mjs';

const moduleAt=p=>import(pathToFileURL(resolve(home,p)).href);
const execute=promisify(execFile);

async function verify(test){
  const before=performance.now();
  try{
    const info=await test();
    if(!info)throw Error('mismatch');
    return {status:'passed',ms:Number((performance.now()-before).toFixed(2)),...info};
  }catch{
    return {status:'failed',error:'CHECK_LOCAL_MODULE'};
  }
}

async function worker(python,role,keys){
  if(!python)return Object.fromEntries(keys.map(name=>[name,{status:'skipped',unavailable:'PYTHON_REQUIRED'}]));
  try{
    const result=await execute(python,['-I','-B','-X','utf8',resolve(here,'selftest.py'),role],{
      windowsHide:true,shell:false,encoding:'utf8',timeout:60000,maxBuffer:16384,
      env:{...process.env,JARVIS_IO_NODE:process.execPath}
    });
    const value=JSON.parse(result.stdout);
    for(const key of keys){
      if(!['passed','review','skipped','failed'].includes(value[key]?.status))throw Error('check response');
    }
    return Object.fromEntries(keys.map(k=>[k,value[k]]));
  }catch{return Object.fromEntries(keys.map(name=>[name,{status:'failed',error:'CHECK_PYTHON_MODULE'}]))}
}

export async function selftest({quick=false}={}){
  const start=performance.now();
  const checks={};
  checks.lines=await verify(()=>{
    const data=Buffer.alloc(8503,97);
    for(const pos of [0,2,5,7,9,12,15,16,17,30,31,8485,8502])data[pos]=10;
    const result=scanBytes(data);
    return result.lf===13&&result.lines===13&&{backend:result.backend};
  });
  checks.regions=await verify(async()=>{
    const {changes,comparePixels}=await moduleAt('windows/scripts/changes.mjs');
    const im=new Uint8Array(173*71*4),copy=im.slice();
    copy[copy.length-1]=255;
    const filtered=comparePixels(im,copy,173,71,255);
    if(filtered.rawChangedPixels!==1||filtered.changedPixels!==0||filtered.box!==null)return false;
    const out=changes(im,copy,173,71);
    return out.changedPixels===1&&out.box.join(',')==='172,70,1,1'&&{lastPixel:true};
  });
  checks.terms=await verify(async()=>{
    const {searchSources}=await moduleAt('web/scripts/research.mjs');
    const line='한국어 샘플\n';
    const result=searchSources([{id:'a',text:line.repeat(3500)+'기준 문구'}],
      ['기준 문구','샘플','없는 값'])[0];
    return result.matches.map(x=>x.status).join('/')==='unique/multiple/missing'&&
      result.matches[0].hits[0].line===3501&&{backend:result.backend};
  });
  checks.series=await verify(async()=>{
    const {parseJarvisSeries}=await moduleAt('web/scripts/series.mjs');
    const out=parseJarvisSeries('# unit count\n# year n\n2024 0\n2026 3\n',{
      headers:['year','n'],unitMarker:'unit count',columns:[0,1],from:2024,through:2026
    });
    return out.missing.length===1&&out.missing[0]==='2025'&&out.table.rows[0][1]==='0'&&{gap:true};
  });
  if(!quick){
    const {files,vision}=resolvePython();
    const jobs=[
      worker(files,'documents',['decimal','hwp_records','opendocument','pdf','documents']),
      worker(vision,'images',['image','korean_ocr'])
    ];
    checks.server=vision?await verify(()=>{
      const data=health(vision);
      return data.communicated&&data.windowAccess===false&&data.inputTested===false&&
        {communicated:true,tools:data.tools.length,applicationProfiles:Object.keys(data.applications).length,
         guardedClickDeclared:data.controlProbe?.click_guard===true,windows:data.windows,pillow:data.pillow};
    }):{status:'skipped',unavailable:'PYTHON_REQUIRED'};
    for(const result of await Promise.all(jobs))Object.assign(checks,result);
  }
  const totals={passed:0,skipped:0,review:0,failed:0};
  for(const {status} of Object.values(checks))totals[status]++;
  const status=totals.failed?'failed':(totals.skipped||totals.review?'partial':'passed');
  return {name:'Jarvis IO',version:releaseVersion(),scope:quick?'memory':'local',status,totals,
    checks,screenTested:false,inputTested:false,browserTested:false,ms:Number((performance.now()-start).toFixed(2))};
}
