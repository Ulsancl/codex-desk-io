import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const read=file=>JSON.parse(readFileSync(new URL(file,import.meta.url),'utf8'));
const raw=read('./v5-ms.json'), previous=read('./ui-ms.json'), shots=read('./v4-ms.json');
function med(values){
  assert(values.length&&values.every(x=>Number.isFinite(x)&&x>0));
  const s=[...values].sort((a,b)=>a-b);
  return (s[s.length>>1]+s[(s.length-1)>>1])/2;
}
const readings=raw.calcView;
assert.equal(readings.sameRegion,readings.v4.length);
const show=groups=>console.table(Object.fromEntries(Object.entries(groups).map(([title,a])=>
  [title,{n:a.length,medianMs:+med(a).toFixed(3),min:Math.min(...a),max:Math.max(...a)}])));
show({v4RGB:readings.v4,v4PNG:readings.v4FullPNG,checkedRGB:readings.v5Checked,
  checkedROI:readings.v5RegionPNG,pair:raw.calcPairs.map(p=>p.total),sampleClicks:raw.lab.click,
  sampleViews:raw.lab.view,sampleOCR:raw.lab.ocr,sampleReadWithOCR:raw.lab.readAndOcr});
console.log('Historical references (different runs, do not conflate capture, input and CLI time):');
const pair=med(raw.calcPairs.map(p=>p.total));
console.log({priorSky:med(shots.capture.sky),priorPair:med(previous.calculator.direct),
  captureRatio:+(med(shots.capture.sky)/med(readings.v5Checked)).toFixed(2),
  pairRatio:+(med(previous.calculator.direct)/pair).toFixed(2),sixPairsWithShell:raw.calcRun.wallMs});
for(const [key,item] of Object.entries(read('./v5-changes.json'))){
  if(!item.timings)continue;
  const {scalar,simd}=item.timings;
  console.log(key,{scalar:med(scalar),simd:med(simd),ratio:+(med(scalar)/med(simd)).toFixed(2)});
}
