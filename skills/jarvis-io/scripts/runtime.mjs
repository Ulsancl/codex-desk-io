// Resolve known local executables without a shell, PATH search, or profile edits.
import { existsSync, readFileSync, statSync } from 'node:fs';
import { dirname, isAbsolute, resolve } from 'node:path';
import { homedir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

export const here=dirname(fileURLToPath(import.meta.url));
export const home=resolve(here,'../../jarvis-io');
export const desktop=resolve(home,'windows/scripts');

export function releaseVersion(){
  const s=readFileSync(resolve(desktop,'jarvis_mcp.py'),'utf8');
  const match=/^VERSION='([0-9]+\.[0-9]+\.[0-9]+)'/m.exec(s);
  if(!match)throw Error('CHECK_RELEASE_VERSION');
  return match[1];
}

export function executable(name){
  if(!name||!isAbsolute(name)||/^[\\/]{2}|[\x00-\x1f]/.test(name)||
    /:/.test(name.replace(/^[a-z]:[\\/]/i,'')))return false;
  if(process.platform==='win32'&&!/(?:^|[\\/])python(?:[0-9]+(?:\.[0-9]+)?)?\.exe$/i.test(name))return false;
  try{return statSync(name).isFile()}catch{return false}
}

export function resolvePython(env=process.env){
  const explicit=env.JARVIS_IO_PYTHON||env.DESK_IO_PYTHON;
  const sub=process.platform==='win32'?'python/python.exe':'python/bin/python3';
  const candidates=explicit?[explicit]:[
    resolve(dirname(process.execPath),'../..',sub),
    resolve(homedir(),'.cache','codex-runtimes','codex-primary-runtime','dependencies',sub)
  ];
  const files=candidates.find(executable);
  const override=env.JARVIS_IO_NATIVE_PYTHON||env.DESK_IO_NATIVE_PYTHON;
  const local=env.LOCALAPPDATA;
  const automatic=process.platform==='win32'&&local&&isAbsolute(local)?[
    resolve(local,'JarvisIO/python-ocr/Scripts/python.exe'),
    resolve(local,'DeskIO/python-ocr-v5/Scripts/python.exe')
  ]:[];
  const vision=override?[override].find(executable):automatic.find(executable)||files;
  return {files,vision};
}

export function health(python,observed){
  if(observed!==undefined&&(typeof observed!=='string'||!/^\d{1,5}\.\d{1,5}\.\d{1,5}$/u.test(observed)))
    throw Error('CHECK_OBSERVED_VERSION');
  if(!executable(python))throw Error('CHECK_VISION_PYTHON');
  const script=resolve(desktop,'jarvis_mcp.py');
  if(!existsSync(script))throw Error('SERVER_MISSING');
  const requests=[
    {id:1,method:'initialize',params:{protocolVersion:'2025-06-18',capabilities:{},
                                     clientInfo:{name:'Jarvis IO diagnostics',version:releaseVersion()}}},
    {method:'notifications/initialized'},
    {id:2,method:'tools/list'},
    {id:3,method:'tools/call',params:{name:'health',arguments:{}}}
  ];
  const response=spawnSync(python,['-I','-B','-X','utf8',script,'--stdio'],{
    windowsHide:true,shell:false,timeout:15000,encoding:'utf8',maxBuffer:512*1024,
    input:requests.map(x=>JSON.stringify({jsonrpc:'2.0',...x})+'\n').join('')
  });
  if(response.status!==0)throw Error('HEALTH_UNAVAILABLE');
  try{
    const answers=response.stdout.trim().split(/\r?\n/).map(line=>JSON.parse(line));
    if(answers.length!==3||!answers.every((r,i)=>r.id===i+1&&r.result&&!r.error&&!r.result.isError))
      throw Error();
    const tools=answers[1].result.tools.map(t=>t.name);
    const data=JSON.parse(answers[2].result.content[0].text);
    const version=releaseVersion();
    if(answers[0].result.serverInfo.version!==version||data.version!==version||
       data.server!=='jarvis_io'||data.window_access!==false||tools.join(',')!=='health,chrome_tables,research_set,study_workflow,compare_pdf,review_files,plan_goals,document_progress,document_batch,document_set,run_goals,locate,observe,act,desktop_plan,desktop_run,desktop_scan,desktop_progress,desktop_seek,desktop_table,desktop_target,desktop_acquire,desktop_scene,desktop_step,chrome_pages,chrome_access,chrome_explore,chrome_login')
      throw Error();
    return {server:data.server,version,tools,communicated:true,
            connection:'fresh_stdio',runtimeVersions:data.runtime_versions,
            sessionComparison:observed===undefined?null:{reported:observed,fresh:version,matches:observed===version},
            windows:data.windows,pillow:data.pillow,ocrLanguages:data.ocr,
            applications:data.applications,drag:data.drag,controlProbe:data.control_probe,desktopGoal:data.desktop_goal,desktopScan:data.desktop_scan,desktopProgress:data.desktop_progress,desktopSeek:data.desktop_seek,desktopTable:data.desktop_table,desktopTarget:data.desktop_target,desktopScene:data.desktop_scene,chromePages:data.chrome_pages,chromeExplore:data.chrome_explore,documentBatch:data.document_batch,documentSet:data.document_set,researchSet:data.research_set,
            studyWorkflow:data.study_workflow,documentProgress:data.document_progress,comparePDF:data.compare_pdf,windowAccess:false,inputTested:false};
  }catch{throw Error('INVALID_HEALTH_RESPONSE')}
}
