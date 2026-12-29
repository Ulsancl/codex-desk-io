// Maintainer only. Provide the path to a separate directory with wabt@1.0.37.
import {readFileSync,writeFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {resolve} from 'node:path';

const [, , directory, flag]=process.argv;
if(!directory || (flag && flag!=='--check'))throw Error('build.mjs WABT_DIRECTORY [--check]');
const load=createRequire(resolve(directory,'package.json'));
if(load('wabt/package.json').version!=='1.0.37') throw Error('Expected wabt@1.0.37');
const wabt=await load('wabt')();
const data=readFileSync(new URL('./changes.wat',import.meta.url),'utf8');
const mod=wabt.parseWat('changes.wat',data,{simd:true});
try {
  mod.resolveNames();
  mod.validate();
  const {buffer}=mod.toBinary({write_debug_names:false});
  const wasm=new WebAssembly.Module(buffer);
  if(WebAssembly.Module.imports(wasm).length) throw Error('Unexpected imports');
  const dest=new URL('../scripts/changes.mjs',import.meta.url);
  const source=readFileSync(dest,'utf8');
  const pattern=/^const CORE = '[A-Za-z0-9+/=]*';/gm;
  if(source.match(pattern)?.length!==1) throw Error('Missing build marker');
  const current=source.replace(pattern,"const CORE = '"+Buffer.from(buffer).toString('base64')+"';");
  if(current!==source) {
    if(flag)throw Error('Stale module');
    writeFileSync(dest,current);
  }
  console.log('Verified changes.wat, '+buffer.length+' bytes, zero imports');
} finally { mod.destroy(); }
