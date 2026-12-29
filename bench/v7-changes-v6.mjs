// Public in-memory diff from feac4587c9dd35d81b473df29b2fda5876a2357b (v6.0.0).
// Only imports and the unrelated PNG CLI are omitted. Used solely by v7-changes.mjs.
const CORE = 'AGFzbQEAAAABCQFgAn9/A39/fwMCAQAFBAEBBAQHEAIGbWVtb3J5AgADcm93AAAKzgEBywEBBn8gAEGAgAJLIAFBgIACIABrS3IEQAALIABBAnQhAiABIQUCQANAIANBBGogAUsNASAC/QAEACAC/QAEgIAI/Tj9pAEhByAHBEAgBEUEQCADIAdoaiEFCyADQSAgB2draiEGIAQgB2lqIQQLIANBBGohAyACQRBqIQIMAAsLAkADQCADIAFPDQEgAigCACACKAKAgAhHBEAgBEUEQCADIQULIANBAWohBiAEQQFqIQQLIANBAWohAyACQQRqIQIMAAsLIAQgBSAGCw==';
let instance;
function kernel(){
  if(!instance){
    const mod=new WebAssembly.Module(Buffer.from(CORE,'base64'));
    if(WebAssembly.Module.imports(mod).length) throw Error('No imports allowed');
    instance=new WebAssembly.Instance(mod).exports;
  }
  return instance;
}
export function changes(a,b,width,height){
  if(!Number.isSafeInteger(width)||!Number.isSafeInteger(height)||width<1||height<1||
      width>32768||width*height>16777216||!(a instanceof Uint8Array)||!(b instanceof Uint8Array)||
      a.byteLength!==width*height*4||b.byteLength!==a.byteLength)throw Error('Check RGBA sizes');
  const {row,memory}=kernel();
  const bytes=new Uint8Array(memory.buffer);
  const stride=width*4, block=Math.floor(32768/width);
  let total=0,x0=width,x1=0,y0=height,y1=0;
  try{
    for(let y=0;y<height;y+=block){
      const rows=Math.min(block,height-y),start=y*stride,end=start+rows*stride;
      bytes.set(a.subarray(start,end),0);
      bytes.set(b.subarray(start,end),131072);
      for(let i=0;i<rows;i++){
        const [n,left,right]=row(i*width,width);
        if(!n) continue;
        total+=n;
        x0=Math.min(left,x0); x1=Math.max(right,x1);
        y0=Math.min(y+i,y0); y1=y+i+1;
      }
    }
    return {changedPixels:total,box:total?[x0,y0,x1-x0,y1-y0]:null};
  } finally {bytes.fill(0)}
}
