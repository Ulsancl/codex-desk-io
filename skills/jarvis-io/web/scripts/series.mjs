// Pure functions for an approved public text table. Never navigate, log in or fetch.
const parseJarvisSeries=(text,options)=>{
  options=checkJarvisSeries(options);
  const {headers,unitMarker,from,through,monthColumn,columns}=options;
  if(typeof text!=='string'||text.length>4*1024*1024)throw Error('SERIES_SIZE_LIMIT');
  const tidy=s=>s.trim().replace(/\s+/gu,' ');
  const expected=tidy(headers.join(' '));
  const marker=tidy(unitMarker);
  let header=0,declared=false;
  const rows=new Map(),lineNumbers=new Map();
  const numeric=/^[+-]?[0-9]+(?:\.[0-9]+)?$/;
  const monthly=monthColumn!==undefined;
  let number=0;
  for(const raw of text.split(/\r\n?|\n/u)){
    number++;
    if(raw.length>8192)throw Error('LINE_TOO_LONG');
    const line=raw.trim();
    if(!line)continue;
    if(tidy(line.replace(/^#\s*/,''))===expected){
      if(header)throw Error('AMBIGUOUS_HEADER');
      header=number;continue;
    }
    if(line.startsWith('#')){
      const comment=tidy(line);
      const i=comment.indexOf(marker);
      if(!header&&i>=0&&!/[\p{L}\p{N}]/u.test(comment[i-1]||'')&&
         !/[\p{L}\p{N}]/u.test(comment[i+marker.length]||''))declared=true;
      continue;
    }
    const first=/^([0-9]{4})(?:\s|$)/.exec(line);
    if(!first||+first[1]<from||+first[1]>through)continue;
    if(!header||!declared)throw Error('CHECK_SERIES_HEADER');
    const cells=line.split(/\s+/u);
    if(cells.length!==headers.length||!cells.every(x=>x.length<=36&&numeric.test(x)))
      throw Error('BAD_SERIES_ROW');
    const month=monthly?cells[monthColumn]:null;
    if(monthly&&!/^(?:0?[1-9]|1[0-2])$/.test(month))throw Error('CHECK_MONTH');
    const key=first[1]+(monthly?'-'+month.padStart(2,'0'):'');
    if(rows.has(key))throw Error('DUPLICATE_TIME_KEY');
    rows.set(key,columns.map(c=>cells[c]));
    lineNumbers.set(key,number);
  }
  if(!header||!declared)throw Error('CHECK_SERIES_HEADER');
  const records=[],missing=[],lines=[];
  for(let y=from;y<=through;y++){
    for(let m=1;m<=(monthly?12:1);m++){
      const key=String(y)+(monthly?'-'+String(m).padStart(2,'0'):'');
      if(!rows.has(key)){missing.push(key);continue}
      records.push(rows.get(key));lines.push(lineNumbers.get(key));
    }
  }
  if(!records.length)throw Error('NO_SELECTED_ROWS');
  return {coverage:missing.length?'partial':'complete',missing,headerLine:header,lines,
          table:{headers:columns.map(i=>headers[i]),rows:records}};
};

const checkJarvisSeries=options=>{
  const integer=Number.isInteger;
  const {headers,unitMarker,from,through,monthColumn,columns}=options??{};
  if(!options||Object.keys(options).some(k=>!['headers','unitMarker','from','through','monthColumn','columns'].includes(k))||
     !Array.isArray(headers)||headers.length<2||headers.length>64||
     !Array.from(headers).every(x=>typeof x==='string'&&/^[^\s#]{1,80}$/u.test(x))||
     typeof unitMarker!=='string'||!unitMarker.trim()||/[\r\n\x00]/.test(unitMarker)||unitMarker.length>160||
     !integer(from)||!integer(through)||from<1000||through>9999||from>through||
     !Array.isArray(columns)||columns.length<2||columns.length>16||columns[0]!==0||
     new Set(columns).size!==columns.length||!Array.from(columns).every(i=>integer(i)&&i>=0&&i<headers.length)||
     (monthColumn!==undefined&&(!integer(monthColumn)||monthColumn<1||!columns.includes(monthColumn)))||
     (through-from+1)*(monthColumn===undefined?1:12)>1200)
    throw Error('CHECK_SERIES_PLAN');
  return {headers:[...headers],unitMarker,from,through,columns:[...columns],
          ...(monthColumn===undefined?{}:{monthColumn})};
};

const seriesTarget=(tab,options)=>{
  const {address,title,public:approved,select}=options??{};
  if(approved!==true||typeof address!=='string'||typeof title!=='string'||!title.trim()||
     !/^https:\/\/(?:[a-z0-9-]+\.)+[a-z]{2,63}\/[^?#\\\s]+\.txt$/i.test(address)||
     /^https:\/\/[^/]*\.(?:internal|local|localhost)\//i.test(address)||
     Object.keys(options).some(k=>!['address','title','public','select'].includes(k))||
     typeof tab?.playwright?.evaluate!=='function')throw Error('CHECK_PUBLIC_SERIES_SCOPE');
  return {tab,address,title,key:tab.id,select:checkJarvisSeries(select)};
};

const loadSeriesText=async({tab,address,title,key},signal)=>{
  const check=async()=>{
    signal?.throwIfAborted();
    const [url,t]=await Promise.all([tab.url(),tab.title()]);
    if(tab.id!==key||address!==url||t!==title)throw Error('PAGE_CHANGED');
    signal?.throwIfAborted();
  };
  await check();
  const text=await tab.playwright.evaluate(({address,title})=>{
    if(document.URL!==address||document.contentType!=='text/plain'||
       (document.title!==title&&!(document.title===''&&address==='https://'+title)))return null;
    const raw=document.body.innerText;
    return raw.length<=4*1024*1024?raw:null;
  },{address,title});
  await check();
  if(text===null)throw Error('CHECK_PUBLIC_SERIES_TEXT');
  return text;
};

const readJarvisSeries=async(tab,options,signal)=>{
  const request=seriesTarget(tab,options);
  return parseJarvisSeries(await loadSeriesText(request,signal),request.select);
};

const readSeriesBatch=async(requests,{parallel=3,signal}={})=>{
  if(!Array.isArray(requests)||!requests.length||requests.length>16||
     !Number.isInteger(parallel)||parallel<1||parallel>4)throw Error('CHECK_BATCH_SIZE');
  const groups=new Map(),outputs=[];
  for(const [index,request] of requests.entries()){
    const {tab,...options}=request??{};
    const target=seriesTarget(tab,options);
    if(typeof target.key!=='string'||!target.key)throw Error('TAB_ID_REQUIRED');
    if(!groups.has(target.key))groups.set(target.key,{target,items:[]});
    const group=groups.get(target.key);
    if(tab!==group.target.tab||target.title!==group.target.title||target.address!==group.target.address)
      throw Error('CONFLICTING_TAB');
    group.items.push({index,select:target.select});
  }
  const jobs=[...groups.values()];
  let cursor=0,failed;
  const guard={throwIfAborted(){
    signal?.throwIfAborted();
    if(failed)throw failed;
  }};
  const worker=async()=>{
    while(!failed&&cursor<jobs.length){
      const {target,items}=jobs[cursor++];
      try{
        const text=await loadSeriesText(target,guard);
        for(const {index,select} of items){
          guard.throwIfAborted();
          outputs[index]=parseJarvisSeries(text,select);
        }
      }catch(e){failed??=e??Error('READ_INTERRUPTED')}
    }
  };
  await Promise.all(Array.from({length:Math.min(jobs.length,parallel)},worker));
  guard.throwIfAborted();
  if(outputs.length!==requests.length||outputs.includes(undefined))throw Error('INCOMPLETE_BATCH');
  return outputs;
};

export {checkJarvisSeries,parseJarvisSeries,readJarvisSeries,readSeriesBatch};
