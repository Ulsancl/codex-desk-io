// Capability report from the live local health handshake. Never open an application.
const labels=new Map([
  ['calculator','계산기'],['notepad','메모장'],['word','Microsoft Word'],['excel','Microsoft Excel'],
  ['powerpoint','Microsoft PowerPoint'],['paint','그림판'],['notepadpp','Notepad++'],
  ['vscode','Visual Studio Code'],
  ['acrobat','Adobe Acrobat'],['sumatra','SumatraPDF'],['hwp','한글'],['hcell','한셀'],
  ['hshow','한쇼'],['hword','한워드'],['hpdf','한PDF'],['lo_writer','LibreOffice Writer'],
  ['lo_calc','LibreOffice Calc'],['lo_impress','LibreOffice Impress'],['lo_draw','LibreOffice Draw']
]);
const actions={move:'포인터 이동',click:'클릭',scroll:'스크롤',drag:'영역 안에서 드래그',digit:'숫자 한 자리',
  type:'한 줄 입력',navigate:'본문 이동',save:'저장',commit_cell:'셀 편집 확정'};
export function describeApps(health,selected){
  if(health?.communicated!==true||health.windowAccess!==false||health.inputTested!==false||
     !health.applications)throw Error('CHECK_LOCAL_HEALTH');
  if(selected!==undefined&&(!labels.has(selected)||!Object.hasOwn(health.applications,selected)))
    throw Error('UNKNOWN_APPLICATION');
  const result=[];
  for(const [key,name] of labels){
    if(selected&&selected!==key)continue;
    const spec=health.applications[key];
    if(!spec)continue;
    const supported=spec.actions.map(action=>{
      if(!Object.hasOwn(actions,action))throw Error('UNKNOWN_APPLICATION_ACTION');
      if(action==='click'&&spec.requires_click_guard)return '검증한 버튼만 클릭';
      if(key==='hwp'&&['save','type','navigate'].includes(action))return 'HWPX '+actions[action];
      return actions[action];
    });
    const details=[];
    if(spec.controls_only)details.push('접근성 지점 확인만 가능');
    if(spec.folder_required)details.push('상위 폴더 필수');
    if(spec.requires_window_id)details.push('창 번호 필수');
    if(spec.editor_only)details.push('본문만 보기 가능');
    if(spec.requires_click_guard)details.push('click_guard 필수');
    if(spec.actions.includes('drag'))details.push('드래그 시 창 번호·문서명·drag_area 필수');
    if(key==='excel')details.push('빈 셀 검사 가능');
    if(key==='word'||key==='notepad')details.push('삽입 위치 검사 가능');
    result.push({id:key,name,extensions:spec.extensions,actions:supported,
      conditions:details,experimental:spec.experimental===true});
  }
  return {version:health.version,mode:'capabilities',count:result.length,
    applications:result,installedAppsChecked:false,permissionChecked:false,screenTested:false,inputTested:false};
}

export function describeText(report){
  const lines=['자비스 IO v'+report.version+'  ·  Windows 앱 유형 '+report.count+'개',
    '서버에 등록된 기능을 표시합니다. 이 PC의 설치 여부·접근 승인·실제 동작은 확인하지 않습니다.'];
  for(const entry of report.applications){
    lines.push('',
      entry.name+'  ('+entry.id+')'+(entry.experimental?'  [실험 기능]':'')+
        (entry.extensions.length?'  '+entry.extensions.join(', '):''),
      '  '+['화면 판독',...entry.actions].join(' · '));
    if(entry.conditions.length)lines.push('  '+entry.conditions.join(' · '));
  }
  return lines.join('\n');
}
