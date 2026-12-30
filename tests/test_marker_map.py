"""Automatic table geometry, uncertain OCR, explicit mappings and real image geometry."""
import json
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/jarvis-io/scripts'))
import evidence
import marker_map
import tables


class Map(unittest.TestCase):
    def setUp(self):
        self.geometry=evidence.load_request(ROOT/'examples/status-geometry.json')
        self.sample=ROOT/'examples/markers.png'
        self.data=self.sample.read_bytes()
        self.plan=evidence.load_request(ROOT/'examples/status-mapped.json')
        self.labels=evidence.load_request(ROOT/'examples/status-review.json')['sources'][0]['select']
        self.terms=[item['text'] for k in ('columns','rows','legend') for item in self.labels[k]]
        self.files=[('panel',self.sample),('log',ROOT/'examples/status-log.csv')]
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.draft=Path(folder.name)/'draft.json'
        self.groups=[]

    def recognize(self,jobs,lang):
        self.assertEqual(lang,'ko')
        self.groups.append([box for _,box,_ in jobs])
        return [[dict(text=term)] for term in self.terms]

    def test_calibrate_without_using_the_body_names_or_the_other_file(self):
        with patch('ocr_batch.read',side_effect=self.recognize):
            out=marker_map.run(self.sample,self.geometry,self.draft)
            self.assertTrue(out['saved'])
            self.assertFalse(out['approved'])
            self.assertEqual(out['status'],'draft')
            self.assertNotIn('문서 1',str(out))
            self.assertEqual(out['review'],[])
            self.assertEqual(out['x'],[256,357,465,573,681,789,878])
            self.assertEqual(out['y'],[166,219,269,319,369,419,469])
            selection=json.loads(self.draft.read_bytes())
            self.assertEqual(selection['source_sha256'],self.labels['source_sha256'])
            self.assertEqual(selection['rows'][0]['text'],'목록 점검')
            self.assertEqual(len(self.groups),3)
            for group in self.groups[1:]:
                for (x,y,w,h),(a,b,c,d) in zip(self.groups[0],group):
                    self.assertTrue(x<=a and y<=b and a+c<=x+w and b+d<=y+h)
            bound=marker_map.bind(self.plan,[('panel',self.draft)])
            out=evidence.reconcile(tables.collect(bound,self.files))
            self.assertEqual(len(self.groups),4)
            self.assertEqual(out['summary']['counts']['agree'],33)
            self.assertEqual(self.plan['sources'][0]['select'],{'mapping':'external'})

    def test_conflict_is_retained_and_no_vote_means_no_draft(self):
        def first(jobs,lang):
            answer=self.recognize(jobs,lang)
            if len(self.groups)==1:
                answer[0]=[]
                answer[1]=[dict(text='discrepancy')]
            return answer
        with patch('ocr_batch.read',side_effect=first):
            out=marker_map.run(self.sample,self.geometry,values=False)
            self.assertEqual([r['reason'] for r in out['review']],['partial','conflict'])
            self.assertNotIn('discrepancy',str(out))
        def no_winner(jobs,lang):
            answer=self.recognize(jobs,lang)
            answer[-1]=[dict(text='term'+str(len(self.groups)))]
            return answer
        with patch('ocr_batch.read',side_effect=no_winner):
            out=marker_map.run(self.sample,self.geometry,self.draft,values=True)
            self.assertEqual(out['status'],'unresolved')
            self.assertNotIn('selection',out)
            self.assertEqual(len(out['review'][0]['candidates']),3)
            self.assertFalse(out['saved'])
            self.assertFalse(self.draft.exists())

    def test_clipped_masked_and_inconsistent_requests(self):
        invalid=[dict(shape=[True,6]),dict(shape=[6,0]),dict(row_band=[45,166,195,301]),
                 dict(column_band=[256,125,620,40]),dict(row_band=[256,166,55,303]),
                 dict(masks=[[256,166,1,1]]),dict(masks=[[46,172,1,1]]),dict(masks=[[519,58,1,1]]),
                 dict(legend=[]),dict(scale=1.5),dict(path='other.png')]
        with patch.object(marker_map,'read_local',side_effect=AssertionError('should not read')):
            for change in invalid:
                with self.assertRaises(ValueError):marker_map.run(self.sample,self.geometry|change)
        with patch('ocr_batch.read',side_effect=AssertionError('no OCR')):
            with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):
                marker_map.run(self.sample,self.geometry|dict(source_sha256='0'*64))
            with self.assertRaisesRegex(ValueError,'MARKER_COUNT_MISMATCH'):
                marker_map.run(self.sample,self.geometry|dict(shape=[5,6]))
            with Image.open(self.sample) as img:
                img.paste('white',(292,181,315,207))
                with self.assertRaisesRegex(ValueError,'MARKER_COUNT_MISMATCH'):
                    marker_map.locate(img,self.geometry)

    def test_explicit_mapping_only_and_no_overwrite(self):
        with patch.object(tables,'read_local',side_effect=AssertionError('matrix not bound')):
            with self.assertRaisesRegex(ValueError,'MAPPING_REQUIRED'):tables.collect(self.plan,self.files)
        self.draft.write_text('untouched',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):
            marker_map.run(self.sample,self.geometry,self.draft)
        self.assertEqual(self.draft.read_text(encoding='utf8'),'untouched')
        with patch.object(marker_map,'read_local',side_effect=AssertionError('unrequested map')):
            for links in [[('log',self.draft)],[('panel',self.draft)]*2]:
                with self.assertRaisesRegex(ValueError,'MAPPING_SCOPE_MISMATCH'):marker_map.bind(self.plan,links)
        self.draft.write_text(json.dumps(self.labels),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'MAP_REQUIRES_OCR'):
            marker_map.bind(self.plan,[('panel',self.draft)])

    def test_revalidate_image_before_writing(self):
        with patch('ocr_batch.read',side_effect=self.recognize), \
             patch.object(marker_map,'read_local',side_effect=[self.data,self.data+b'x']):
            with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):
                marker_map.run(self.sample,self.geometry,self.draft)
            self.assertFalse(self.draft.exists())

    def test_variable_pitch_odd_widths_and_missing_rows(self):
        r=random.Random(359)
        for i in range(100):
            n=r.randint(2,12)
            m=r.randint(2,10)
            centers=[]
            for _ in range(n):centers.append((centers[-1] if centers else 0)+r.randint(25,130))
            marks=[[v-5+r.randint(-1,1),j*30+4,11,11] for v in centers for j in range(m)]
            r.shuffle(marks)
            middle=marker_map._boundaries(marks,0,n,m,0,centers[-1]+33)
            self.assertEqual(len(middle),n+1)
            for j,c in enumerate(centers):self.assertTrue(middle[j]<=c-6 and c+7<=middle[j+1])
        with self.assertRaisesRegex(ValueError,'MARKERS_MISALIGNED'):
            marker_map._boundaries([[1,0,12,10],[24,1,12,10]],0,1,2,0,50)
        with self.assertRaisesRegex(ValueError,'MARKERS_TOO_CLOSE'):
            marker_map._boundaries([[1,0,12,10],[12,1,12,10]],0,2,1,0,50)


if __name__=='__main__':unittest.main()
