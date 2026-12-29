// Resolve the shipped definition by name, independent of example order.
import {readFileSync} from 'node:fs';

const definitions={guard:'bindWebIO',research:'readSources',vision:'reviewTab'};

export function snippet(name){
  if(!Object.hasOwn(definitions,name))throw Error('Unknown module');
  const file=new URL('../skills/jarvis-io/web/references/'+name+'.md',import.meta.url);
  const doc=readFileSync(file,'utf8');
  const blocks=Array.from(doc.matchAll(/^```(?:js|javascript)\r?\n([\s\S]*?)\r?\n```\r?$/gm),x=>x[1]);
  const declaration=new RegExp('^const\\s+'+definitions[name]+'\\s*=','m');
  const matching=blocks.filter(block=>declaration.test(block));
  if(matching.length!==1)throw Error('Expected one definition of '+definitions[name]);
  return matching[0];
}
