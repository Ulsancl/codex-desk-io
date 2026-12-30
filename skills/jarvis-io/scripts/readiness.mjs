// One local diagnostic. Never enumerates windows, changes a profile or opens a site.
import {doctor} from './doctor.mjs';
import {selftest} from './selftest.mjs';

const names={
  lines:'여러 줄 위치 계산',regions:'이미지 변화 감지',terms:'문구 검색',series:'시계열의 누락 확인',
  server:'로컬 MCP 서버 통신',decimal:'정밀한 숫자 대조',hwp_records:'한글 HWP 5 본문 기록 해석',
  opendocument:'OpenDocument 시트 판독',pdf:'가상 PDF 읽기',documents:'Excel·Word 작성 및 재검사',
  image:'그림 가림과 범례 분석',korean_ocr:'한국어 글자 인식과 동시 처리'
};
const states={passed:'통과',skipped:'미실행',review:'검토',failed:'실패'};
const location='압축 파일의 검증값을 확인하고 온전한 배포본에서 설치 상태를 대조하세요.';
const generic='같은 폴더에서 node jarvis.mjs doctor로 지원 모듈을 확인하세요.';
function advice(key,data){
  const issue=data.unavailable||data.error||data.review||'';
  if(issue==='PYTHON_REQUIRED'){
    return ['server','image','korean_ocr'].includes(key)
      ?'화면용 Python이 있으면 JARVIS_IO_NATIVE_PYTHON 경로를 확인하세요.'
      :'문서용 Python이 있으면 JARVIS_IO_PYTHON 경로를 확인하세요.';
  }
  if(key==='korean_ocr'){
    if(issue==='WINDOWS_REQUIRED')return '이 한국어 인식 시험은 Windows에서 실행할 수 있습니다.';
    if(issue==='OCR_DIFFERENT')return '한국어 판독이 예상과 달랐습니다. 실제 자료는 원문과 대조하세요.';
    return 'Windows 한국어 OCR, 맑은 고딕, 이미지용 Python의 WinRT 모듈을 확인하세요.';
  }
  if(key==='documents')return '문서용 Python의 python-docx·lxml과 Node.js의 @oai/artifact-tool을 확인하세요.';
  if(key==='server')return 'node jarvis.mjs health로 로컬 응답을 확인하세요. 앱 승인은 별도입니다.';
  if(key==='image')return '이미지용 Python에서 Pillow를 사용할 수 있는지 확인하세요.';
  if(key==='pdf')return '문서용 Python에서 pypdfium2, Pillow와 예제 PDF용 reportlab을 확인하세요.';
  return generic;
}

export function summarize(inventory,proof){
  if(inventory.version!==proof.version||proof.scope!=='local'||
     proof.screenTested!==false||proof.inputTested!==false||proof.browserTested!==false)
    throw Error('CHECK_DIAGNOSTIC_SCOPE');
  const files={skill:inventory.skill,windows:inventory.modules.windows,web:inventory.modules.web,
    native:inventory.nativeWindows.files,office:inventory.officeRead,officeCopy:inventory.officeCopy,
    publicTables:inventory.publicTables,text:inventory.text,svg:inventory.svg,picture:inventory.picture,
    ...inventory.fileModules};
  const missing=Object.keys(files).filter(k=>files[k]!==true);
  const tasks=[],tips=new Set(missing.length?[location]:[]);
  const totals={passed:0,failed:0,review:0,skipped:0};
  for(const [key,name] of Object.entries(names)){
    const data=proof.checks?.[key];
    if(!data||!Object.hasOwn(states,data.status))throw Error('CHECK_DIAGNOSTIC_RESULT');
    const status=data.status;
    totals[status]++;
    tasks.push({key,name,status,...(Number.isFinite(data.ms)?{ms:data.ms}:{})});
    if(status!=='passed')tips.add(advice(key,data));
  }
  const server=proof.checks.server;
  const status=totals.failed||missing.length?'failed':totals.review||totals.skipped?'partial':'passed';
  return {product:'Jarvis IO',version:proof.version,status,scope:'local',totals,checks:tasks,
    moduleFiles:{groups:Object.keys(files).length,missing},
    serverCommunicated:server.status==='passed'&&server.communicated===true,
    declaredApplicationProfiles:server.status==='passed'?server.applicationProfiles:null,
    live:{browser:'untested',screen:'untested',input:'untested',approval:'untested',profile:'untested'},
    advice:[...tips]};
}

export function describe(summary){
  const {totals:s,checks,version,moduleFiles,advice:tips}=summary;
  const header=['자비스 IO v'+version+'  ·  로컬 점검',
    '예제와 통신 '+checks.length+'건 중 '+s.passed+'건 통과  ·  검토 '+s.review+
    '건  ·  미실행 '+s.skipped+'건  ·  실패 '+s.failed+'건',
    moduleFiles.missing.length?'배포 파일을 확인할 기능  '+moduleFiles.missing.join(', '):
      '구성 파일 '+moduleFiles.groups+'개 기능 묶음 확인',''];
  const lines=checks.map(task=>'['+states[task.status]+']  '+task.name);
  const note=summary.serverCommunicated&&Number.isInteger(summary.declaredApplicationProfiles)?
    '서버에 등록된 앱 유형은 '+summary.declaredApplicationProfiles+'개입니다. 설치 여부는 확인하지 않았습니다.':
    '로컬 서버 통신을 확인하지 못했습니다.';
  return [...header,...lines,'',note,
    '개인 문서·브라우저·화면·실제 입력과 CLI 프로필 승인은 시험하지 않았습니다.',
    ...(tips.length?['','확인할 사항',...tips.map(s=>'• '+s)]:[]),
    '전체 시간  '+(summary.ms/1000).toFixed(2)+'초'].join('\n');
}

export async function checkLocal(){
  const start=performance.now();
  const [inventory,proof]=await Promise.all([doctor({quick:true}),selftest()]);
  return {...summarize(inventory,proof),ms:Number((performance.now()-start).toFixed(2))};
}
