// Internal worker. Receives the reconciled model on stdin, never opens a URL.
import { mkdir,readdir,writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { loadSheets } from './sheet.mjs';

const font={name:'Helvetica Neue',size:10,color:'#193447'};
const L=n=>String.fromCharCode(64+n);
const lit=v=>typeof v==='string'&&v.startsWith('=')?"'"+v:v;
const visualSize=s=>Array.from(String(s??'')).reduce((n,c)=>n+(c.charCodeAt(0)>255?14:7.4),0);
const check=(ok,reason)=>{if(!ok)throw Error(reason)};
const list=(r,row)=>r.values=[row.map(lit)];
const at=(s,ref)=>s.getRange(ref);
const cell=(s,ref,value)=>list(at(s,ref),[value]);
const line=(s,n,k)=>at(s,'B'+n+':'+L(k+1)+n);

function setup(sheet,title,widths,last){
  sheet.showGridLines=false;
  const range=at(sheet,'B2:'+L(widths.length+1)+last);
  range.format.font=font;
  range.format.verticalAlignment='center';
  range.format.rowHeight=21;
  at(sheet,'A1').format.columnWidth=2;
  widths.forEach((w,i)=>{at(sheet,L(i+2)+'2').format.columnWidthPx=w});
  cell(sheet,'B2',title);
  cell(sheet,'B3',sheet.name);
  const head=line(sheet,2,widths.length);
  head.format.font={...font,bold:true,size:14,color:'#113F5B'};
  head.format.borders={bottom:{style:'thin',color:'#9AB5C4'}};
  head.format.rowHeight=29;
  at(sheet,'B3').format.font={...font,color:'#496173'};
}

function heading(sheet,row,labels,widths){
  const r=line(sheet,row,labels.length);
  list(r,labels);
  r.format.fill='#E0ECF1';
  r.format.font={...font,bold:true};
  r.format.horizontalAlignment='center';
  r.format.wrapText=true;
  r.format.rowHeight=fit(labels,widths,24);
}

function fit(values,widths,minimum=21){
  const lines=Math.max(1,...values.map((v,i)=>Math.ceil(visualSize(v)/(widths[i]-28))));
  return Math.min(395,Math.max(minimum,15*lines+7));
}

function marker(s,n){
  cell(s,'A'+n,'x');
  at(s,'A'+n).format.font={...font,color:'#B0BDC5'};
}

function records(sheet,start,headers,body,widths,tableName){
  const end=L(headers.length+1),last=start+body.length;
  const data=at(sheet,'B'+(start+1)+':'+end+last);
  data.values=body.map(row=>row.map(lit));
  list(line(sheet,start,headers.length),headers);
  const table=sheet.tables.add('B'+start+':'+end+last,true,tableName);
  table.style='TableStyleLight1';
  table.showFilterButton=true;
  heading(sheet,start,headers,widths);
  data.format.wrapText=true;
  data.format.font=font;
  body.forEach((values,i)=>{
    const h=fit(values,widths);
    if(h>22)line(sheet,start+1+i,headers.length).format.rowHeight=h;
  });
  if(body.length>22)sheet.freezePanes.freezeRows(start);
  return data;
}

export function verdict(item,row,start,n){
  const end=start+n-1;
  const range=L(start)+row+':'+L(end)+row;
  if(item.method==='number')
    return '=IF(COUNT('+range+')='+n+',IF(MAX('+range+')=MIN('+range+'),"일치","값 차이"),IF(COUNT('+range+')=0,"자료 없음","일부 누락"))';
  if(item.method==='exact'){
    const refs=Array.from({length:n},(_,j)=>L(start+j)+row);
    const valid=refs.map(r=>'ISTEXT('+r+')').join(',');
    // Some engines coerce exact numeric-looking strings during comparison.
    const matches=refs.slice(1).map(r=>'EXACT("v"&'+refs[0]+',"v"&'+r+')').join(',');
    return '=IF(AND('+valid+'),IF(AND('+matches+'),"일치","값 차이"),"원문 확인")';
  }
  return null;
}

function difference(item,row,start,n,percent){
  if(item.method!=='number')return null;
  const first=L(start)+row,last=L(start+n-1)+row,block=first+':'+last;
  const spread=n===2?last+'-'+first:'MAX('+block+')-MIN('+block+')';
  const places=Number(item.decimals);
  check(Number.isInteger(places)&&places>=0&&places<=12,'BAD_DECIMAL_PLACES');
  return '=IF(COUNT('+block+')='+n+',ROUND(('+spread+')'+(percent?'*100':'')+','+places+'),"미계산")';
}

function comparisonDetail(m,item){
  if(m.value_kind==='text')return item.method==='exact'?'문구 대조':'자료 확인';
  return item.spread??'미계산';
}

function overview(sheet,m){
  const n=m.sources.length,d=m.dimensions.length,start=d+2;
  const end=8+m.items.length,status=L(start+n);
  const text=m.value_kind==='text';
  const delta=text?'비교 방법':(n===2?'자료 2 − 자료 1':'최댓값 − 최솟값')+(m.unit==='%'?' (%p)':'');
  const headers=[...m.dimensions,...m.sources.map(s=>'자료 '+s.number),'판정',delta,
                 m.matrix?'원문 위치 또는 사유':'원문 행 또는 사유'];
  const widths=[...m.dimensions.map((_,i)=>i?145:190),...m.sources.map((_,j)=>
    Math.min(345,Math.max(135,...m.items.map(x=>visualSize(x.display[j])+24)))),132,168,190];
  if(m.interval_label){
    headers.push(m.interval_label+' ('+m.unit+', 작성 시점)');
    widths.push(255);
  }
  const mainWidths=[...widths];
  while(mainWidths.length<(m.interval_label?8:6))mainWidths.push(112);
  setup(sheet,m.title,mainWidths,end);
  marker(sheet,5);
  const criteria=[m.period+' 기준 '+m.measure+' ('+m.unit+')',m.basis,m.as_of?'판본 기준일 '+m.as_of:null];
  cell(sheet,'B5',criteria.filter(Boolean).join(', '));
  line(sheet,5,mainWidths.length).format.font={...font,italic:true};
  for(const [col,v] of [['B','비교 항목'],['D','일치'],['F','확인 필요']]){
    cell(sheet,col+'6',v);at(sheet,col+'6').format.horizontalAlignment='center';
  }
  const summary=line(sheet,6,6);
  summary.format.fill='#F0F5F8';summary.format.font={...font,bold:true};
  if(m.interval_label){
    cell(sheet,'D6','수치 일치');cell(sheet,'F6','수치 확인');
    cell(sheet,'H6','구간 보류');cell(sheet,'I6',m.summary.interval_review);
    at(sheet,'H6:I6').format.fill=m.summary.interval_review?'#FFF0D8':'#E4F2ED';
    at(sheet,'H6:I6').format.font={...font,bold:true};
    at(sheet,'H6').format.horizontalAlignment='center';
  }
  const data=m.items.map(r=>[...r.key,...r.values,r.status,text?comparisonDetail(m,r):'미계산',r.note||null]);
  if(m.interval_label)data.forEach((r,i)=>r.push(m.items[i].interval));
  const bottom=8+m.items.length;
  records(sheet,8,headers,data,widths,'JarvisComparisons');
  if(m.interval_label){
    const col=L(headers.length+1);
    at(sheet,col+'9:'+col+end).setNumberFormat('@');
    for(const [i,item] of m.items.entries()){
      if(item.interval_review)at(sheet,col+(i+9)).format.fill='#FFF0D8';
    }
  }
  const statuses=at(sheet,status+'9:'+status+end);
  const diffCol=L(start+n+1);
  const diffs=at(sheet,diffCol+'9:'+diffCol+end);
  diffs.format.horizontalAlignment=text?'center':'right';
  if(!text)diffs.setNumberFormat('#,##0'+(m.decimals?'.'+'0'.repeat(m.decimals):''));
  at(sheet,L(start+n+2)+'9:'+L(start+n+2)+end).format.horizontalAlignment='center';
  const numbers=at(sheet,L(start)+'9:'+L(start+n-1)+end);
  numbers.format.horizontalAlignment=text?'left':'right';
  numbers.setNumberFormat(text?'@':'#,##0'+(m.decimals?'.'+'0'.repeat(m.decimals):'')+(m.unit==='%'?'%':''));
  const keys=at(sheet,'B9:'+L(start-1)+end);
  keys.setNumberFormat('@');keys.format.horizontalAlignment='left';
  // Write rectangular runs together. A manual verdict must never be replaced
  // with a formula from its neighbour or cleared by an empty spill.
  for(let i=0;i<m.items.length;){
    const kind=m.items[i].method, exact=m.items[i].precision;
    let j=i+1;
    while(j<m.items.length&&m.items[j].method===kind&&m.items[j].precision===exact)j++;
    if(exact)at(sheet,L(start)+(i+9)+':'+L(start+n-1)+(j+8)).setNumberFormat('@');
    if(kind==='number'||kind==='exact'){
      const block=m.items.slice(i,j).map((item,k)=>{
        const r=i+k+9;
        const f=verdict(item,r,start,n);
        return kind==='number'?[f,difference(item,r,start,n,m.unit==='%')]:[f];
      });
      at(sheet,status+(i+9)+':'+(kind==='number'?diffCol:status)+(j+8)).formulas=block;
    }
    i=j;
  }
  statuses.format.horizontalAlignment='center';
  statuses.conditionalFormats.addCustom('='+status+'9<>"일치"',{fill:'#FFF0D8',font:{bold:true,color:'#843B0B'}});
  for(const [ref,f] of [['C6','=COUNTA(B9:B'+bottom+')'],['E6','=COUNTIF('+status+'9:'+status+bottom+',"일치")'],
                        ['G6','=C6-E6']]){
    const r=at(sheet,ref);r.formulas=[[f]];r.setNumberFormat('#,##0');r.format.horizontalAlignment='right';
  }
  return {start,status,end,headerCount:headers.length,view:'A1:'+L(mainWidths.length+1)+Math.min(end,24)};
}

function originals(sheet,m){
  const n=m.sources.length,d=m.dimensions.length;
  const start=9+n, width=[220,150,146,146,146,160,217,150];
  const text=m.value_kind==='text';
  const top=text?['자료','확인일','대상 기간','값 종류','출처 구분','선택한 열','원문 위치','비교 조건']:
    ['자료','확인일','대상 기간','원 단위','발표 계통','선택한 열','절과 표 위치','환산 근거'];
  const sourceRows=m.sources.map(s=>[
    '자료 '+s.number+'   '+s.title, new Date(s.accessed+'T00:00:00.000Z'),s.period,s.unit,
    '계통 '+s.originGroup,s.valueColumn.path.join(' / '),s.locator||null,
    [s.conversion,s.comparisonNote].filter(Boolean).join(', ')||null]);
  if(m.sources.some(s=>s.comparisonNote)){top[7]=text?'범위와 판본':'범위와 판본, 환산 근거';width[7]=268}
  const headers=[...m.dimensions,'자료 번호',m.matrix?'원문 위치':'원문 행','원문 표기','구분'];
  const raw=m.raw.map(r=>[...r.key,r.source,r.row,r.raw||null,r.status]);
  if(m.interval_label){
    headers.push('원문 구간');
    width[headers.length-1]=Math.max(width[headers.length-1],249);
    raw.forEach((r,i)=>r.push(m.raw[i].interval));
    top[7]='구간 종류와 환산 근거';
  }
  setup(sheet,m.title,width,start+raw.length);
  marker(sheet,5);
  cell(sheet,'B5','비교한 자료');
  at(sheet,'B5').format.font={...font,bold:true};
  heading(sheet,6,top,width);
  const src=at(sheet,'B7:I'+(6+n));
  src.values=sourceRows.map(r=>r.map(lit));src.format.wrapText=true;
  at(sheet,'C7:C'+(6+n)).setNumberFormat('yyyy-mm-dd');
  at(sheet,'C7:F'+(6+n)).format.horizontalAlignment='center';
  for(let i=0;i<n;i++){
    const s=m.sources[i];
    if(s.url){
      check(/^https:\/\/[a-z0-9.-]+\/[^\s?"\\]*$/i.test(s.url)&&s.url.length<=255,'CHECK_PUBLIC_LINK');
      const f='=HYPERLINK("'+s.url+'","'+sourceRows[i][0].replaceAll('"','""')+'")';
      at(sheet,'B'+(7+i)).formulas=[[f]];
      at(sheet,'B'+(7+i)).format.font={...font,color:'#145B83',underline:'single'};
    }
    line(sheet,7+i,8).format.rowHeight=fit(sourceRows[i].map((v,j)=>j===1?s.accessed:v),width,25);
  }
  marker(sheet,start-1);
  cell(sheet,'B'+(start-1),m.matrix?'원문 위치와 값':'원문 행과 값');
  at(sheet,'B'+(start-1)).format.font={...font,bold:true};
  records(sheet,start,headers,raw,width,'JarvisOriginals');
  at(sheet,'B'+(start+1)+':'+L(1+d)+(start+raw.length)).setNumberFormat('@');
  const idx=L(2+d),rawCol=L(4+d);
  at(sheet,idx+(start+1)+':'+rawCol+(start+raw.length)).format.horizontalAlignment='right';
  if(m.matrix)at(sheet,idx+(start+1)+':'+L(3+d)+(start+raw.length)).format.horizontalAlignment='center';
  at(sheet,L(5+d)+(start+1)+':'+L(5+d)+(start+raw.length)).format.horizontalAlignment='center';
  at(sheet,rawCol+(start+1)+':'+rawCol+(start+raw.length)).setNumberFormat('@');
  if(text)at(sheet,rawCol+(start+1)+':'+rawCol+(start+raw.length)).format.horizontalAlignment='left';
  return {start,view:'A1:I'+Math.min(start+raw.length,start+19)};
}

function figures(sheet,m){
  const specs=[];
  let row=5;
  for(const img of m.figures){
    check(typeof img.png==='string'&&/^[A-Za-z0-9+/]+=*$/.test(img.png),'BAD_FIGURE');
    const factor=Math.min(1,785/img.width,450/img.height);
    const w=Math.round(img.width*factor),h=Math.round(img.height*factor);
    specs.push({row,w,h,img});
    row+=Math.ceil(h/28)+4;
  }
  setup(sheet,m.title,[350,165,165,165],row);
  for(const {row:r,w,h,img} of specs){
    marker(sheet,r);
    const text=img.caption+' (자료 '+(img.index+1)+')';
    cell(sheet,'B'+r,text);
    at(sheet,'B'+r).format.wrapText=true;
    at(sheet,'B'+r).format.rowHeight=fit([text],[350]);
    sheet.images.add({dataUrl:'data:image/png;base64,'+img.png,
      anchor:{from:{row:r,col:1},extent:{widthPx:w,heightPx:h}}});
  }
  return {view:'A1:E'+row};
}

function verify(book,m,layout){
  const main=book.worksheets.getItem('대조');
  const src=book.worksheets.getItem('원문');
  const {status,start,end,headerCount}=layout;
  const values=at(main,'B9:'+L(headerCount+1)+end).values;
  const verdicts=at(main,status+'9:'+status+end).formulas;
  check(values.length===m.items.length,'ROW_COUNT');
  for(const [i,item] of m.items.entries()){
    const want=[...item.key,...item.values,item.status,comparisonDetail(m,item),item.note||null];
    if(m.interval_label)want.push(item.interval);
    check(want.every((v,j)=>v===(values[i][j]??null)),'COMPARISON_MISMATCH');
    const formula=verdict(item,i+9,start,m.sources.length);
    if(formula)check(verdicts[i][0]===formula,'STATUS_FORMULA');
  }
  const totals=['C6','E6','G6'].map(ref=>at(main,ref).values[0][0]);
  check(totals[0]===m.items.length&&totals[1]===m.summary.counts.agree&&totals[2]===m.summary.review,'SUMMARY_MISMATCH');
  for(const [i,s] of m.sources.entries()){
    const ref=at(src,'B'+(7+i));
    if(s.url)check(ref.formulas[0][0]?.startsWith('=HYPERLINK("'+s.url+'",'),'LINK_MISMATCH');
    else check(!ref.formulas[0][0]&&ref.values[0][0]==='자료 '+s.number+'   '+s.title,'SOURCE_MISMATCH');
  }
}

async function run(){
  check(process.argv.length===3&&process.argv[2]==='--worker','USE_REPORT_COMMAND');
  check(!(await readdir('.')).length,'PRIVATE_STAGE_REQUIRED');
  const chunks=[];
  let count=0;
  for await(const chunk of process.stdin){
    count+=chunk.byteLength;
    check(count<24*1024*1024,'MODEL_TOO_LARGE');chunks.push(chunk);
  }
  const {models,render}=JSON.parse(Buffer.concat(chunks).toString('utf8'));
  check(Array.isArray(models)&&models.length>0&&models.length<=12,'BAD_REPORT_COUNT');
  const tools=await loadSheets();
  const results=[];
  for(const [i,m] of models.entries()){
    const folder='report-'+String(i+1).padStart(2,'0');
    await mkdir(folder,{mode:0o700});
    results.push(await produce(tools,folder,m,render));
  }
  return results;
}

async function produce({Workbook,SpreadsheetFile,FileBlob},folder,m,render){
  const book=Workbook.create({defaultFont:font.name});
  const main=book.worksheets.add('대조'),src=book.worksheets.add('원문');
  const sheets=[main,src];
  if(m.figures.length)sheets.push(book.worksheets.add('그림'));
  const views=[overview(main,m),originals(src,m)];
  if(m.figures.length)views.push(figures(sheets[2],m));
  book.recalculate();
  verify(book,m,views[0]);
  await book.inspect({kind:'table',range:'대조!B5:G12',include:'values,formulas',tableMaxRows:8,tableMaxCols:6});
  await book.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#NUM!|#N/A|#NULL!|#SPILL!|#CALC!',
                      options:{useRegex:true,maxResults:60},summary:'Check calculated values'});
  const output=await SpreadsheetFile.exportXlsx(book);
  const target=join(folder,'comparison.xlsx');
  await output.save(target);
  const copy=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  verify(copy,m,views[0]);
  if(render){
    for(const [i,sheet] of sheets.entries()){
      const preview=await book.render({sheetName:sheet.name,range:views[i].view,format:'png',scale:1});
      await writeFile(join(folder,'sheet-'+(i+1)+'.png'),new Uint8Array(await preview.arrayBuffer()),{flag:'wx'});
    }
  }
  // Probe the reopened file in memory only. The delivered values stay intact.
  let recalculated=false;
  const text=m.value_kind==='text';
  const test=m.items.findIndex(x=>x.method===(text?'exact':'number')&&x.status==='일치');
  if(test>=0){
    const tab=copy.worksheets.getItem('대조'),row=test+9,ref=L(views[0].start)+row;
    const source=at(tab,ref),state=at(tab,views[0].status+row);
    const trials=text?[[source.values[0][0]==='가'?'나':'가','값 차이'],[null,'원문 확인']]:
      [[source.values[0][0]===0?1:0,'값 차이'],[null,'일부 누락']];
    for(const [v,wanted] of trials){
      source.values=[[v]];copy.recalculate();
      check(state.values[0][0]===wanted&&at(tab,'G6').values[0][0]===m.summary.review+1,'RECALC_FAILED');
    }
    recalculated=true;
  }
  return {verified:true,recalculated,sheets:sheets.length};
}

if(import.meta.main??(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)){
  console.log=console.error;
  try{process.stdout.write(JSON.stringify(await run())+'\n')}
  catch(error){
    const reason=String(error.message);
    process.stderr.write(JSON.stringify({error:/^[A-Z_]{2,50}$/.test(reason)?reason:'BOOK_FAILED'})+'\n');
    process.exitCode=1;
  }
}
