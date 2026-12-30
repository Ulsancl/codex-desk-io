// Consumes only internally decoded segments. No path resolution or file access from stdin.
import {expandSelections,searchScope} from './find.mjs';
try{
  const chunks=[];
  let bytes=0;
  for await(const chunk of process.stdin){
    bytes+=chunk.length;
    if(bytes>32*1024*1024)throw Error();
    chunks.push(chunk);
  }
  const scope=JSON.parse(Buffer.concat(chunks).toString('utf8'));
  expandSelections(scope.sources);
  process.stdout.write(JSON.stringify(await searchScope(scope)));
}catch{process.exitCode=1}
