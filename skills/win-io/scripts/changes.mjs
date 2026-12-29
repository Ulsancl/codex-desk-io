// Read-only comparison of two already-authorized images. A change is not success.
import {createRequire} from 'node:module';
import {readFileSync,lstatSync} from 'node:fs';
import {dirname,resolve,parse,sep,join} from 'node:path';
import {pathToFileURL} from 'node:url';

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

function readPNG(name){
  if(!name||/^[\\/]{2}|[\r\n\0]/.test(name)||name.replace(/^[a-z]:[\\/]/i,'').includes(':')||
      !/\.png$/i.test(name))throw Error('Use a local PNG');
  const path=resolve(name),root=parse(path).root;
  let dir=root;
  for(const part of path.slice(root.length).split(sep)){
    dir=join(dir,part);
    const stat=lstatSync(dir);
    if(stat.isSymbolicLink() || (dir===path && (!stat.isFile()||stat.size>67108864)))
      throw Error('Expected a local regular file');
  }
  const data=readFileSync(path);
  if(data.subarray(0,8).toString('hex')!=='89504e470d0a1a0a')throw Error('Expected PNG');
  return data;
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  try{
    if(process.argv.length!==4)throw Error('changes.mjs BEFORE.png AFTER.png');
    const req=createRequire(import.meta.url);
    const modules=process.env.CODEX_NODE_MODULES || resolve(dirname(process.execPath),'..','node_modules');
    const sharp=req(req.resolve('sharp',{paths:[modules]}));
    const input=process.argv.slice(2).map(readPNG);
    const [a,b]=await Promise.all(input.map(p=>sharp(p,{limitInputPixels:16777216})
      .toColourspace('srgb').ensureAlpha().raw().toBuffer({resolveWithObject:true})));
    if(a.info.width!==b.info.width||a.info.height!==b.info.height)throw Error('Different size');
    console.log(JSON.stringify(changes(a.data,b.data,a.info.width,a.info.height)));
  }catch(err){console.error(err.code||err.message);process.exitCode=1}
}
