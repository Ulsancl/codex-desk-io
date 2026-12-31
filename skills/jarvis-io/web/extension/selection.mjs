// This function runs in Chrome's isolated world. It must have no outer dependencies.
export function readTable(index,includeFigures,wholePage=false,diagnose=false,expectedUrl=null){
  const fail=code=>{if(diagnose)return {problem:code};throw Error(code)};
  try{
    const url=location.href;
    if(expectedUrl!==null&&url!==expectedUrl)return fail('address');
    const many=Array.isArray(index);
    const indexes=many?index:[index];
    if(!/^https:\/\/(?:[a-z0-9-]+\.)+[a-z]{2,63}\/[^?#]*$/.test(url)||
       /\.(?:local|internal|localhost|invalid|test)$/.test(location.hostname)||
       indexes.length<1||indexes.length>3||new Set(indexes).size!==indexes.length||
       indexes.some(n=>!Number.isInteger(n)||n<1||n>30))return fail('address');
    const visible=(e,requireViewport=true)=>{
      const b=e.getBoundingClientRect();
      return e.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true})&&
        b.width>0&&b.height>0&&(!requireViewport||(b.top<innerHeight&&b.bottom>0&&b.left<innerWidth&&b.right>0))&&
        !e.closest('[aria-hidden=true],[hidden],[inert]');
    };
    const text=(e,max,requireViewport=true)=>{
      if(!visible(e,requireViewport))throw Error('clipped');
      if(e.isContentEditable||e.querySelector('input,textarea,select,button,[contenteditable],table,[hidden],[aria-hidden=true],[inert]'))
        throw Error('controls');
      if(e.childElementCount){
        // innerText can include transparent descendants. Abort before reading the cell.
        const children=e.querySelectorAll('*');
        if(children.length>256)throw Error('size');
        for(const child of children){
          if(!child.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true}))
            throw Error('clipped');
        }
      }
      const value=e.innerText.trim().replace(/\s+/gu,' ');
      if(value.length>max)throw Error('size');
      return value;
    };
    const tables=Array.from(document.querySelectorAll('table')).filter(t=>t.rows?.length>=2);
    const available=tables.filter(t=>visible(t,!wholePage));
    if(indexes.some(n=>n>available.length)){
      if(available.length||tables.some(t=>visible(t,false)))return fail('position');
      if(location.hostname==='www.usgs.gov'&&tables.length)return fail('overview');
      return fail('missing');
    }
    // One synchronous selection for the entire approved group in this document.
    function extract(table){
      if(table.rows.length>252)throw Error('size');
      const records=Array.from(table.rows);
      const first=Array.from(records[0].cells);
      const layout=[];
      const last=records.at(-1);
      // Exclude a single full-width row only if it consists solely of a visible
      // reference link. Never expand merged cells into made-up observations.
      if(first.length>1&&last.cells.length===1&&last.cells[0].colSpan===first.length){
        const cell=last.cells[0];
        const link=cell.querySelector('a[href]');
        if(link&&cell.rowSpan===1&&cell.children.length===1&&visible(link,!wholePage)&&
           text(cell,240,!wholePage)===link.innerText.trim().replace(/\s+/gu,' ')&&
           !/\d/u.test(link.innerText)){
          records.pop();
          layout.push('reference_footer');
        }
      }
      if(records.length<2||records.length>251)throw Error('size');
      const marked=first.every(c=>c.tagName==='TH');
      if(!marked){
        const styled=first.every(c=>c.tagName==='TD'&&(
          c.querySelector('strong,b,h1,h2,h3,h4,h5,h6')||c.getAttribute?.('role')==='columnheader'));
        if(!styled)throw Error('shape');
        layout.push('styled_header');
      }
      const [headers,...rows]=records.map((r,i)=>{
        if(!r.cells.length||r.cells.length>32)throw Error('size');
        return Array.from(r.cells,c=>{
          if(c.colSpan!==1||c.rowSpan!==1)throw Error('shape');
          return text(c,i===0?120:240,!wholePage);
        });
      });
      if(marked&&headers.length>1&&!headers[0]&&records.slice(1).every((r,i)=>
          r.cells[0].tagName==='TH'&&rows[i][0])){
        headers[0]='[row]';
        layout.push('blank_corner');
      }
      if(headers.includes('')||new Set(headers).size!==headers.length||rows.some(r=>r.length!==headers.length))throw Error('shape');
      return {table:{headers,rows},...(layout.length?{layout}:{})};
    }
    const data=indexes.map(n=>extract(available[n-1]));
    const heading=Array.from(document.querySelectorAll('h1')).find(e=>visible(e));
    const figures=includeFigures?Array.from(document.querySelectorAll('figcaption')).filter(e=>visible(e))
      .slice(0,8).map(e=>text(e,180)).filter(Boolean):[];
    const label=heading?text(heading,180):'';
    if(location.href!==url)return fail('address');
    const pages=data.map(entry=>({schema:1,url,heading:label,figures,...entry}));
    return many?{pages}:pages[0];
  }catch(error){
    return fail(['shape','clipped','controls','size'].includes(error.message)?error.message:'unsupported');
  }
}

export function endpoint(value){
  const parts=/^([1-9][0-9]{3,4})-([A-Za-z0-9_-]{32})$/.exec(value.trim());
  if(!parts||Number(parts[1])<1024||Number(parts[1])>65535)throw Error();
  return {url:'http://127.0.0.1:'+parts[1]+'/table',key:parts[2]};
}
