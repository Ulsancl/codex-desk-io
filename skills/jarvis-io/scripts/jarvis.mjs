#!/usr/bin/env node
// Fixed entry points only. Desktop authority is supplied separately from a run plan.
import { spawn } from 'node:child_process';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { here,health,releaseVersion,resolvePython } from './runtime.mjs';

const python={
  'compare-pdf':'print_compare.py',
  progress:'document_progress.py',
  workflow:'workflow.py',
  review:'review_files.py',
  research:'research.py',
  packet:'packet.py',
  batch:'batch.py',
  run:'engine.py',receive:'page_bridge.py',chrome:'chrome_link.py',entry:'entry_once.py',
  confirm:'confirm.py',
  word:'word.py',cached:'read_cached.py',pdf:'pdf_reader.py',office:'office_read.py',edit:'office_edit.py',
  picture:'picture.py',grid:'grid_check.py',evidence:'evidence.py',report:'report.py',tables:'tables.py',
  chart:'chart_check.py',fill:'fill.py'
};
const commands={
  'compare-pdf':'REFERENCE.pdf ACTUAL.pdf (--page N [--page N] | --all-pages) [--dpi 144]  두 PDF에서 지정한 쪽의 글자층과 표시 차이 확인',
  progress:'SOURCE --out RUN (--request PLAN.json | --app APP [--app APP])  편집기를 열지 않고 저장된 위치와 진행 기록을 대조',
  workflow:'plan|prepare|resume-prepare|inspect|create|resume|step|verify REQUEST --out FOLDER --app APP [--app APP] [--step-app APP] [--close-copy] [--capture DIR --questions FILE] [--recover-prepare-once] [--reviewed SHA256] [--timing]  조사와 앱 입력을 각각 검토하고 원표부터 저장본까지 함께 확인',
  review:'EVIDENCE [--tables JSON | --page ID JSON ...] [--report HTML] [--excel XLSX] [--word DOCX] [--word-pdf PDF] [--reference-pdf PDF] [--notepad TXT] [--minimum-sources N] [--expected SHA256]  옮긴 자료와 저장본을 앱을 열지 않고 대조',
  research:'plan|collect|resume|verify|index|analyze|verify-analysis|resume-analysis REQUEST --out FOLDER [--reviewed SHA256] [--capture DIR --questions FILE] [--timing]  승인한 Chrome 표를 수집해 첫 조사나 후속 비교에 사용',
  packet:'plan|create|resume|verify STUDY --out FOLDER --app APP [--app APP] [--step-app APP] [--reviewed SHA256] [--recover-app 1] [--close-copy] [--recover-worker-once] [--recover-editor-once] [--timing]  선택한 앱을 차례로 실행하고 저장본을 함께 검증',
  batch:'plan|create|resume|verify PLAN.json SOURCE [--out FOLDER] [--result FILE] [--recover-app 1] [--recover-editor-once] [--close-copy] [--timing] [--events]  셀·문단·줄을 저장하고 확인 지점에서 재개',
  entry:'review|execute|recover PLAN.json FILE JOURNAL [--open] [--recover-once] [--events]  한 곳 입력 후 저장과 중단 복구',
  chrome:'pair --extension ID --site ORIGIN | status [--diagnose] [--live] [--site ORIGIN] | update [--optional-https] [--backups|--restore ID|--resume ID] [--apply --reviewed SHA256] | access --live | login-test | pages --url URL | read --table URL NUMBER --out NEW_FOLDER  공개 본문과 표 확인',
  run:'PLAN.json [--plan | --out NEW_FOLDER] [--input ID FILE ...] [--resume | --recover-once] [--jobs 1..4] [--events] [--show]  목표별 실행, 저장과 재검증',
  receive:'--extension ID --url URL --out NEW.json  선택한 Chrome 표를 한 번만 수신',
  confirm:'PLAN.json BOOK.xlsx TEXT.docx NOTE.txt  세 파일의 지정 위치에 같은 문장이 저장됐는지 확인',
  check:'[--json]  이 PC의 구성과 예제 처리 결과를 한국어로 한 번에 확인',
  apps:'[APP] [--json]  앱별 지원 형식, 허용 동작과 조건 표시. 실제 창에 접근하지 않음',
  doctor:'[--quick]  설치 파일 또는 의존성 검사',
  selftest:'[--quick]  합성 예제로 실제 동작 확인. 앱과 브라우저는 열지 않음',
  health:'[--observed-version VERSION]  새 서버와 대화에서 확인한 버전 비교. 화면 접근과 입력은 하지 않음',
  evidence:'PLAN.json [--details]  여러 자료를 항목별로 대조',
  find:'PLAN.json --source ID FILE [--source ID FILE ...] [--context N]  선택한 원문에서 문구 위치 대조',
  tables:'read|map|compare|report|verify ...  표의 범위와 기호를 확인하고 문서를 대조',
  chart:'BOOK.xlsx PLAN.json [--image PICTURE] [--details]  차트 계열과 원본 범위 대조',
  fill:'check|create|verify TEMPLATE TABLE PLAN.json [FOLDER]  표의 행별로 서식 사본 작성',
  report:'create|verify|batch|verify-batch PLAN.json FOLDER  엑셀과 워드 보고서',
  picture:'IMAGE PLAN.json [--out-dir FOLDER]  사진과 표 읽기',
  diff:'BEFORE AFTER PLAN.json  지정한 이미지 범위의 바뀐 픽셀과 위치 확인',
  grid:'IMAGE BOOK.xlsx SHEET RANGE PLAN.json [--details]  표와 엑셀 셀 대조',
  office:'FILE PLAN.json [--out-dir FOLDER]  HWP 5·HWPX·PPTX·ODT·ODP 구역과 표 분석',
  edit:'check|create|verify SOURCE PLAN.json [COPY]  DOCX, HWPX, PPTX의 선택한 문구 수정',
  pdf:'FILE.pdf PLAN.json [--out-dir FOLDER]  페이지별 판독',
  sheet:'create|create-read|read|read-book ...  새 통합 문서 또는 범위 판독',
  cached:'BOOK.xlsx SHEET RANGE [SHEET RANGE ...]  저장된 값만 확인',
  word:'create|read|patch ...  워드 문서 만들기, 읽기, 사본 수정',
  text:'create|read|patch ...  UTF-8 파일 만들기, 줄 읽기, 사본 수정',
  draw:'create PLAN.json OUTPUT.svg  도형과 글자 배치',
  scan:'FILE  로컬 파일의 바이트와 줄 수',
  lines:'FILE FIRST:LAST [LINE ...]  여러 줄 범위를 원래 순서대로 읽기'
};

function argument(ok){
  if(!ok)throw Error('CHECK_COMMAND');
}
function print(value){
  process.stdout.write(JSON.stringify(value)+'\n');
}
function help(command){
  if(command)argument(Object.hasOwn(commands,command));
  const entries=command?[[command,commands[command]]]:Object.entries(commands);
  console.log(['Jarvis IO v'+releaseVersion(),'node jarvis.mjs 명령 [인수]',
    ...entries.map(([key,label])=>'  '+key+' '+label),
    'picture와 grid는 OCR 환경을 사용합니다. PDF, Office, tables에서 그림 속 글자를 읽을 때는 명령 앞에 --ocr를 붙이세요.',
    '실제 화면 조작은 사용자가 선택한 앱과 CLI의 개별 승인 절차를 따릅니다.',
    '본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.'].join('\n'));
}

async function runPython(command,args,useVision){
  const {files,vision}=resolvePython();
  const executable=useVision?vision:files;
  if(!executable)throw Error(useVision?'CHECK_VISION_PYTHON':'CHECK_DOCUMENT_PYTHON');
  const program=resolve(here,python[command]);
  const child=spawn(executable,['-I','-B','-X','utf8',program,...args],{
    stdio:'inherit',windowsHide:true,shell:false,
    env:{...process.env,JARVIS_IO_NODE:process.execPath}
  });
  return new Promise((accept,reject)=>{
    child.once('error',()=>reject(Error('RUNTIME_FAILED')));
    child.once('exit',(code,signal)=>accept(signal?1:code??1));
  });
}

export async function main(argv){
  const args=[...argv];
  const ocr=args[0]==='--ocr';
  if(ocr)args.shift();
  const name=args.shift()||'help';
  if(ocr)argument(['run','pdf','office','picture','grid','tables'].includes(name));
  if(['--version','version'].includes(name)){
    argument(!args.length);
    console.log('Jarvis IO v'+releaseVersion());
    return 0;
  }
  if(['-h','--help','help'].includes(name)){
    argument(args.length<=1);
    help(args[0]);
    return 0;
  }
  argument(Object.hasOwn(commands,name));
  if(args.length===1&&args[0]==='--help'){
    help(name);
    return 0;
  }
  if(name==='check'){
    argument(!args.length||args.length===1&&args[0]==='--json');
    const {checkLocal,describe}=await import('./readiness.mjs');
    const out=await checkLocal();
    if(args[0]==='--json')print(out);
    else console.log(describe(out));
    return out.status==='failed'?1:out.status==='partial'?2:0;
  }else if(name==='selftest'){
    argument(!args.length||args.length===1&&args[0]==='--quick');
    const {selftest}=await import('./selftest.mjs');
    const out=await selftest({quick:args[0]==='--quick'});
    print(out);
    return out.status==='failed'?1:out.status==='partial'?2:0;
  }else if(name==='doctor'){
    argument(!args.length||args.length===1&&args[0]==='--quick');
    const {doctor}=await import('./doctor.mjs');
    print(await doctor({quick:args[0]==='--quick'}));
  }else if(name==='apps'){
    const asJSON=args.at(-1)==='--json';
    if(asJSON)args.pop();
    argument(args.length<=1&&(!args.length||/^[a-z][a-z_]{1,31}$/.test(args[0])));
    const {describeApps,describeText}=await import('./apps.mjs');
    const result=describeApps(health(resolvePython().vision),args[0]);
    if(asJSON)print(result);
    else console.log(describeText(result));
  }else if(name==='health'){
    argument(!args.length||args.length===2&&args[0]==='--observed-version');
    print(health(resolvePython().vision,args[1]));
  }else if(Object.hasOwn(python,name)){
    return runPython(name,args,ocr||['picture','grid','entry','batch','packet','research','workflow','progress'].includes(name));
  }else if(name==='diff'){
    const {difference}=await import('./difference.mjs');
    print(await difference(args));
  }else if(name==='find'){
    const {runFind}=await import('./find.mjs');
    print(await runFind(args));
  }else if(name==='lines'){
    argument(args.length>=2);
    const {readLineRanges}=await import('./scan.mjs');
    print(readLineRanges(args[0],args.slice(1)));
  }else if(name==='scan'){
    argument(args.length===1);
    const {scanFile}=await import('./scan.mjs');
    print(scanFile(args[0]));
  }else if(name==='text'){
    const {runText}=await import('./text.mjs');
    await runText(args);
  }else if(name==='draw'){
    const {runDraw}=await import('./draw.mjs');
    runDraw(args);
  }else if(name==='sheet'){
    const {runSheet}=await import('./sheet.mjs');
    const start=performance.now();
    const log=console.log;
    console.log=console.error;
    try{
      const value=await runSheet(args);
      print({ok:true,...value,ms:Math.round(performance.now()-start)});
    }finally{console.log=log}
  }else throw Error('CHECK_COMMAND');
  return 0;
}

export async function cli(){
  try{process.exitCode=await main(process.argv.slice(2))}
  catch(error){
    const code=error.code||error.message;
    const message=typeof code==='string'&&/^[A-Z_0-9]{2,64}$/.test(code)?code:'CHECK_ARGUMENTS_OR_FILE';
    console.error(JSON.stringify({error:message,help:'node jarvis.mjs help'}));
    process.exitCode=1;
  }
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)await cli();
