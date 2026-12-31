// Format the private input template only. The values are entered by Excel.
import {loadSheets} from './sheet.mjs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const A=n=>String.fromCharCode(65+n);
const font=(size,color,bold=false)=>({name:'Malgun Gothic',size,color,bold});
const get=(tab,address)=>tab.getRange(address);
const put=(tab,address,item)=>{get(tab,address).values=[[escapeLiteral(item)]]};
const escapeLiteral=value=>typeof value==='string'&&/^[=+@'-]/u.test(value.trim())?"'"+value:value;
const pixels=text=>Array.from(text).reduce((n,ch)=>n+(ch.charCodeAt(0)>127?15:8),0);
function init(tab,widths,n){
  const all=get(tab,'A1:'+A(widths.length-1)+n);
  tab.showGridLines=false;
  all.format.font=font(10,'#18394A');
  all.format.verticalAlignment='center';
  all.format.rowHeightPx=30;
  widths.forEach((width,i)=>{get(tab,A(i)+1).format.columnWidthPx=width});
}
function band(tab,n,text,widths,major){
  const r=get(tab,'A'+n+':'+A(widths.length-1)+n);
  r.merge();
  r.format.font=font(major?15:11,major?'#FFFFFF':'#124254',true);
  r.format.fill=major?'#16394B':'#DFEDF0';
  r.format.wrapText=true;
  r.format.rowHeightPx=Math.max(major?49:36,Math.ceil(pixels(text)*1.35/(widths.reduce((a,b)=>a+b,0)-48))*29+9);
  put(tab,'A'+n,text);
}
function columns(tab,n,head,widths){
  const r=get(tab,'A'+n+':'+A(widths.length-1)+n);
  r.values=[head.map(escapeLiteral)];
  r.format.fill='#0B665E';
  r.format.font=font(10,'#FFFFFF',true);
  r.format.wrapText=true;
  r.format.rowHeightPx=Math.max(36,...head.map((v,i)=>20*Math.ceil(pixels(v)/(widths[i]-28))+12));
}
export async function create(model){
  const {Workbook,SpreadsheetFile}=await loadSheets();
  const book=Workbook.create();
  const tab=book.worksheets.add('비교');
  const ref=book.worksheets.add('출처');
  const widths=[239,...Array(model.maxSeries).fill(166),146,181];
  const last=A(widths.length-1);
  init(tab,widths,model.last);
  band(tab,1,model.title,widths,true);
  band(tab,2,model.note,widths,false);
  for(const group of model.groups){
    band(tab,group.start,group.title,widths,false);
    const head=['항목',...group.labels];
    while(head.length<model.maxSeries+1)head.push('');
    columns(tab,group.start+1,[...head,group.diff_label??'첫 값 − 둘째 값','대조 결과'],widths);
    for(const [i,row] of group.rows.entries()){
      const n=group.start+i+2;
      const block=get(tab,'A'+n+':'+last+n);
      block.format.wrapText=true;
      block.format.rowHeightPx=Math.max(35,Math.ceil(pixels(row.subject)/208)*20+12);
      if(i%2===0)block.format.fill='#F0F6F8';
      put(tab,'A'+n,row.subject);
      const amounts=get(tab,'B'+n+':'+A(model.maxSeries+1)+n);
      const normal='#,##0'+(row.precision>0?'.'+'0'.repeat(row.precision):'');
      amounts.format.numberFormat=row.precision<0?'0.0000E+00':normal+';[Red]-'+normal+';0';
      if(row.digits)row.digits.forEach((precision,j)=>{
        const mask=precision<0?'0.0000E+00':'#,##0'+(precision?'.'+'0'.repeat(precision):'');
        get(tab,A(j+1)+n).format.numberFormat=mask+';[Red]-'+mask+';0';
      });
      amounts.format.horizontalAlignment='right';
      get(tab,'B'+n+':'+A(model.maxSeries)+n).format.font=font(10,'#154D85');
      if(row.diff)get(tab,A(model.maxSeries+1)+n).formulas=[['=B'+n+'-C'+n]];
      get(tab,last+n).format.font=font(10,row.review?'#75400E':'#086454',true);
      get(tab,last+n).format.horizontalAlignment='center';
    }
    if(group.note){
      const n=group.start+2+group.rows.length;
      band(tab,n,group.note,widths,false);
      get(tab,'A'+n+':'+last+n).format.fill='#F7F9F9';
      get(tab,'A'+n+':'+last+n).format.font=font(10,'#375568');
    }
  }
  const widths2=[65,218,169,130,520];
  init(ref,widths2,model.sources.length+6);
  band(ref,1,'자료의 출처와 열람일',widths2,true);
  columns(ref,3,['번호','출처','원출처 구분','열람일','원문 링크'],widths2);
  model.sources.forEach((entry,i)=>{
    const n=4+i,block=get(ref,'A'+n+':E'+n);
    block.format.wrapText=true;
    block.format.rowHeightPx=Math.min(480,Math.max(54,...entry.map((v,k)=>21*Math.ceil(pixels(v)/(widths2[k]-19))+14)));
    block.values=[entry.map(escapeLiteral)];
    if(i%2===0)block.format.fill='#EAF2F6';
    get(ref,'E'+n).format.font=font(10,'#144F7A');
  });
  band(ref,model.sources.length+5,'표의 원문과 위치는 함께 생성한 report.html 또는 evidence.json에서 확인할 수 있습니다.',widths2,false);
  book.recalculate();
  const out=await SpreadsheetFile.exportXlsx(book);
  await out.save(resolve('template.xlsx'));
}
// One empty initialization per explicitly requested real workbook. Never saved.
async function initializeExport(){
  const {Workbook,SpreadsheetFile}=await loadSheets();
  const book=Workbook.create();
  const sheet=book.worksheets.add('Ready');
  sheet.getRange('A1').values=[['Ready']];
  await SpreadsheetFile.exportXlsx(book);
}

if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===import.meta.url){
  try{
    const early=process.argv[2]==='--during-capture';
    if((!early&&process.argv[2]!=='--worker')||process.argv.length!==3)throw Error();
    const ready=early?initializeExport().then(()=>true,()=>false):Promise.resolve(true);
    const data=[];let bytes=0;
    for await(const p of process.stdin){
      bytes+=p.length;
      if(bytes>2*1024*1024)throw Error();
      data.push(p);
    }
    if(bytes||!early){
      if(!(await ready))throw Error();
      await create(JSON.parse(Buffer.concat(data).toString('utf8')));
    }
  }catch{process.stderr.write('STUDY_TEMPLATE_FAILED\n');process.exitCode=1}
}
