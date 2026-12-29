"""Compare Office copies with independent conversions and shared template parsing."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/jarvis-io/scripts'))
import fill
import office_edit
import word
from evidence import load_request


class Independent:
    def __init__(self,data,kind,example,verify):
        self.data,self.kind=data,kind

    def render(self,request,saved=None):
        result,info,hashes=office_edit.transform(self.data,self.kind,request)
        if saved is not None:
            office_edit._verify(saved,self.kind,office_edit.validate(request),hashes)
            result=saved
        fill._no_pending(result,self.kind)
        return result


def run(n,pairs):
    if not (1<=n<=128 and 1<=pairs<=8):raise ValueError('Use 1 to 128 copies and 1 to 8 pairs')
    with TemporaryDirectory(prefix='jarvis-fill-') as tmp:
        folder=Path(tmp)
        template=folder/'original.docx'
        word.create(ROOT/'examples/fill-template.json',template)
        csv=folder/'records.csv'
        csv.write_text('구분,수량,예상 금액\n'+'\n'.join(
            f'품목 {i:03},{i*3},{i*1022}' for i in range(1,n+1)),encoding='utf8')
        plan=load_request(ROOT/'examples/fill.json')
        plan['select']={'rows':[1,n+1],'columns':[1,3]}
        results=[]
        normal=fill.Template
        for i in range(pairs):
            row={}
            for k in (i%2,1-i%2):
                mode='shared' if k else 'individual'
                output=folder/(mode+str(i))
                with patch.object(fill,'Template',normal if k else Independent):
                    a=fill.run('create',template,csv,plan,output)
                    b=fill.run('verify',template,csv,plan,output)
                if a['count']!=n or not b['saved_copies_verified']:raise ValueError('VERIFY_FAILED')
                for j in sorted({1,(n+1)//2,n}):
                    data=word.read(output/f'copy-{j:03}.docx',table=1,rows='2:2')
                    if data['rows'][0]['cells']!=[f'품목 {j:03}',f'{j*3}개',f'{j*1022:,}원']:
                        raise ValueError('CELL_MISMATCH')
                row[mode]=a['ms']
                row[mode+'Verify']=b['ms']
            results.append(row)
        return dict(copies=n,pairs=pairs,verified=True,ms=results,
                    medianMs={k:round(median(r[k] for r in results),3) for k in results[0]})


if __name__=='__main__':
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('--copies',type=int,default=48)
    p.add_argument('--pairs',type=int,default=4)
    args=p.parse_args()
    print(json.dumps(run(args.copies,args.pairs),indent=2))
