// This function runs in Chrome's isolated world. It must have no outer dependencies.
export function readTable(index,includeFigures,wholePage=false,diagnose=false){
  const fail=code=>{if(diagnose)return {problem:code};throw Error(code)};
  try{
  const url=location.href;
  if(!/^https:\/\/(?:[a-z0-9-]+\.)+[a-z]{2,63}\/[^?#]*$/.test(url)||
     /\.(?:local|internal|localhost|invalid|test)$/.test(location.hostname)||
     !Number.isInteger(index)||index<1||index>30)return fail('address');
  const visible=(e,requireViewport=true)=>{
    const b=e.getBoundingClientRect();
    return e.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true})&&
      b.width>0&&b.height>0&&(!requireViewport||(b.top<innerHeight&&b.bottom>0&&b.left<innerWidth&&b.right>0))&&
      !e.closest('[aria-hidden=true],[hidden],[inert]');
  };
  const text=(e,max,requireViewport=true)=>{
    if(!visible(e,requireViewport))throw Error('clipped');
    if(e.isContentEditable||e.querySelector('input,textarea,select,button,[contenteditable],table,[hidden],[aria-hidden=true]'))
      throw Error('controls');
    const value=e.innerText.trim().replace(/\s+/gu,' ');
    if(value.length>max)throw Error('size');
    return value;
  };
  const tables=Array.from(document.querySelectorAll('table')).filter(t=>t.rows?.length>=2);
  const table=tables.filter(t=>visible(t,!wholePage))[index-1];
  if(!table){
    if(tables.some(t=>visible(t,false)))return fail('position');
    if(location.hostname==='www.usgs.gov'&&tables.length)return fail('overview');
    return fail('missing');
  }
  if(table.rows.length>251)return fail('size');
  const [headers,...rows]=Array.from(table.rows,(r,i)=>{
    if(!r.cells.length||r.cells.length>32)throw Error('size');
    return Array.from(r.cells,c=>{
      if(c.colSpan!==1||c.rowSpan!==1||(i===0&&c.tagName!=='TH'))throw Error('shape');
      return text(c,i===0?120:240,!wholePage);
    });
  });
  if(headers.includes('')||new Set(headers).size!==headers.length||rows.some(r=>r.length!==headers.length))return fail('shape');
  const heading=Array.from(document.querySelectorAll('h1')).find(e=>visible(e));
  const figures=includeFigures?Array.from(document.querySelectorAll('figcaption')).filter(e=>visible(e))
    .slice(0,8).map(e=>text(e,180)).filter(Boolean):[];
  return {schema:1,url,heading:heading?text(heading,180):'',table:{headers,rows},figures};
  }catch(error){
    return fail(['shape','clipped','controls','size'].includes(error.message)?error.message:'unsupported');
  }
}

export function endpoint(value){
  const parts=/^([1-9][0-9]{3,4})-([A-Za-z0-9_-]{32})$/.exec(value.trim());
  if(!parts||Number(parts[1])<1024||Number(parts[1])>65535)throw Error();
  return {url:'http://127.0.0.1:'+parts[1]+'/table',key:parts[2]};
}
