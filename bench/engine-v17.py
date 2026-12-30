"""Run from v17 repo root with OUTPUT_PARENT and a trusted v16 checkout. Synthetic files only."""
from pathlib import Path
import json,time,subprocess,sys,shutil,statistics
from concurrent.futures import ThreadPoolExecutor
root=Path.cwd()
qa=Path(sys.argv[1]).resolve()
old=Path(sys.argv[2]).resolve()/'jarvis.mjs'
new=root/'jarvis.mjs'
node=shutil.which('node')
def raw(version,*args):
 p=subprocess.run([node,version,*args],capture_output=True,timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 if p.returncode:raise RuntimeError((p.returncode,p.stdout[:260],p.stderr[:260]))
 return p.stdout.decode('utf8').strip()
assert 'v16.0.0' in raw(old,'--version')
assert 'v17.0.0' in raw(new,'--version')
board='examples/markers.png'
rep='examples/status-review.json'
log='examples/status-log.csv'
mark='examples/markers.json'
reg='examples/evidence.json'
base=qa/('time-'+str(time.time_ns()))
base.mkdir()
note='문서 검토 현황 대조\n대조 항목 36건\n대표값 일치 33건\n확인 필요 3건\n세부 사항은 같은 작업의 Excel 및 Word 보고서를 확인하세요.\n'
tmpl=base/'memo.json'
tmpl.write_text(json.dumps(dict(text=note),ensure_ascii=False),encoding='utf8')
rows=[]
def run16(i):
 def call(*args):return json.loads(raw(old,*args))
 dest=base/f'v16-{i}'
 with ThreadPoolExecutor(max_workers=2) as pool:
  scene=pool.submit(call,'--ocr','picture',board,mark)
  audit=pool.submit(call,'evidence',reg)
  screen=scene.result()
  assert audit.result()['review']==2
 args=['--source','panel',board,'--source','log',log]
 assert call('--ocr','tables','report',rep,dest,*args)['verified']
 memo=base/f'note-{i}.txt'
 with ThreadPoolExecutor(max_workers=2) as pool:
  verify=pool.submit(call,'--ocr','tables','verify',rep,dest,*args)
  call('text','create',tmpl,memo)
  assert memo.read_text(encoding='utf-8-sig')==note
  assert verify.result()['verified']
 return screen
def run17(i,resume=False):
 dest=base/f'v17-{i}'
 args=['--ocr','run','examples/goals.json','--headless','--details','--input','board',board,'--input','markers',mark,'--input','registry',reg,'--input','review',rep,'--input','log',log,'--out',dest]
 if resume:args.append('--resume')
 data=json.loads(raw(new,*args))
 assert data['status']=='verified' and data['goals']['review']['reused']==resume
 assert data['goals']['review']['summary']['counts']['agree']==33 and data['goals']['review']['summary']['review']==3
 assert data['goals']['audit']['summary']['review']==2
 assert (dest/'summary-review.txt').read_text(encoding='utf-8-sig')==note
 return data['details']['screen']
for i in range(5):
 pair={}
 for label,worker in ([('v16',run16),('v17',run17)] if i%2==0 else [('v17',run17),('v16',run16)]):
  t=time.perf_counter();screen=worker(i);pair[label]=round((time.perf_counter()-t)*1000,1)
  if 'first' not in pair:pair['first']=screen
  else:assert pair.pop('first')==screen
 t=time.perf_counter();run17(i,True);pair['resume']=round((time.perf_counter()-t)*1000,1)
 rows.append(pair)
 print(i+1,pair,flush=True)
print('Medians', {k:statistics.median(row[k] for row in rows) for k in rows[0]})
(base/'timings.json').write_text(json.dumps(rows),encoding='utf8')
