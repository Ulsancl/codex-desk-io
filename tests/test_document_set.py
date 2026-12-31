"""No browser access, app launches or input. Validate complete and interrupted study sets."""
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts'),str(ROOT/'tests')]
from test_study import fixture
from test_grid_check import NS,RELS,LINKS,TYPES
from docx import Document
from batch_records import digest
from local_files import encode,decode
from run_state import Progress,exclusive
from jarvis_mcp import Session
import packet,packet_guard,read_cached as wb,study,study_report,study_templates
import packet_watch


def xml_book(model,numbers=None):
    fixed,formulas,refs=packet_guard.expected_cells(model)
    buf=BytesIO()
    with ZipFile(buf,'w') as book:
        book.writestr(TYPES,'<Types/>')
        book.writestr('xl/workbook.xml',f'<workbook xmlns="{NS}" xmlns:r="{RELS}"><sheets>'
            '<sheet name="비교" r:id="rId1"/><sheet name="출처" r:id="rId2"/></sheets></workbook>')
        book.writestr(LINKS,'<Relationships xmlns="'+wb.P[1:-1]+'">'+''.join(
            f'<Relationship Id="rId{i}" Type="{RELS}/worksheet" Target="worksheets/t{i}.xml"/>'
            for i in (1,2))+'</Relationships>')
        for i,block in enumerate([fixed|(numbers or {}),refs],1):
            cells={}
            for addr,v in block.items():
                literal=type(v) is str
                value=escape(v) if literal else str(v)
                kind='str' if literal else 'n'
                cells[addr]=f'<c r="{addr}" t="{kind}"><v>{value}</v></c>'
            if i==1:
                for addr,expr in formulas.items():
                    row=addr[1:]
                    n=numbers.get('B'+row,0)-numbers.get('C'+row,0) if numbers else 0
                    cells[addr]=f'<c r="{addr}"><f>{expr}</f><v>{n}</v></c>'
            sheet=f'<worksheet xmlns="{NS}"><sheetData>'
            for n in sorted({int(k[1:]) for k in cells}):
                sheet+=f'<row r="{n}">'+''.join(cells[k] for k in sorted(cells) if int(k[1:])==n)+'</row>'
            book.writestr(f'xl/worksheets/t{i}.xml',sheet+'</sheetData></worksheet>')
    return buf.getvalue()


def change_zip(raw,part,old,new):
    out=BytesIO()
    with ZipFile(BytesIO(raw)) as before, ZipFile(out,'w') as after:
        for name in before.namelist():
            b=before.read(name)
            if name==part:
                assert old in b
                b=b.replace(old,new,1)
            after.writestr(name,b)
    return out.getvalue()


class PacketCase(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder=Path(temp.name)
        self.src=folder/'study-routes'
        self.src.mkdir()
        self.dest=folder/'documents'
        self.pages={'a':fixture('west'),'b':fixture('east')}
        self.data=study.analyze(fixture('map'),self.pages)
        self.plans,self.model,lines=study_templates.prepare(self.data)
        self.blank=study_templates._word(lines,self.model['sources'])
        assets={'evidence.json':encode(self.data)+b'\n','report.html':study_report.render(self.data),
                'template.xlsx':xml_book(self.model),'template.docx':self.blank,
                'template.txt':b'\r\n'*(len(self.plans['notepad']['items'])-1)}
        for n,p in self.plans.items():assets[n+'.json']=encode(p)+b'\n'
        for name,v in assets.items():(self.src/name).write_bytes(v)
        self.index={name:digest(v) for name,v in assets.items()}
        self._manifest()
        self.req=dict(mode='plan',source=str(self.src),out=str(self.dest),apps=list(self.plans))

    def _manifest(self):
        (self.src/'verified.json').write_bytes(encode(self.index)+b'\n')

    def replace(self,name,raw):
        (self.src/name).write_bytes(raw)
        self.index[name]=digest(raw)
        self._manifest()

    def build(self,mode='plan',apps=None,extra=(),key=None):
        argv=[mode,str(self.src),'--out',str(self.dest),*extra]
        for a in apps if apps is not None else self.req['apps']:argv+=['--app',a]
        if mode in ('create','resume'):
            argv+=['--reviewed',key or self.build(apps=apps,extra=extra).reviewed]
        return packet.Packet(packet.parse(argv))

    def completed(self,app,end=None):
        all_items=self.plans[app]['items']
        items=all_items[:end]
        if app=='excel':return xml_book(self.model,{v['cell']:v['value'] for v in items})
        if app=='word':
            doc=Document(BytesIO(self.blank))
            for v in items:doc.paragraphs[v['paragraph']-1].text=v['value']
            buf=BytesIO()
            doc.save(buf)
            return buf.getvalue()
        return '\r\n'.join(i['value'] if k<len(items) else '' for k,i in enumerate(all_items)).encode('utf8')

    def populate(self,stores,app,*,seal=True):
        s=stores[app]
        s.begin()
        for start in range(0,s.count,s.plan.every):
            end=min(s.count,start+s.plan.every)
            s.write('writing',attempted=end,writes=end)
            s.acknowledged(end)
            s.write('saving')
            data=self.completed(app,end)
            s.work.write_bytes(data)
            s.advance(data,end)
        s.write('committed',closed_generation=s.state['generation'])
        s.finish()
        if seal:packet.seal(self.dest,s,write=True)

    def stage(self,*names,seal=True):
        p=self.build('create')
        with ExitStack() as stack:
            stores,_=packet.acquire(p,stack,Progress(p.total))
            for app in names:self.populate(stores,app,seal=seal)

    def test_plan_never_launches_or_leaks_inputs(self):
        session=Session()
        plan=session.call('document_set',self.req)
        self.assertFalse(plan['opens_app'])
        self.assertIsNone(session.win)
        self.assertFalse(self.dest.exists())
        self.assertEqual(plan['positions'],{k:len(v['items']) for k,v in self.plans.items()})
        self.assertNotIn(str(self.src.parent.name),json.dumps(plan))
        self.assertNotIn(self.data['title'],str(plan))

    def test_scope_requires_approved_set_and_exact_options(self):
        key=self.build().reviewed
        with self.assertRaisesRegex(ValueError,'PACKET_PLAN_REQUIRED'):
            packet.from_mcp(self.req|dict(mode='create'))
        for apps,options in [(['notepad'],()),(['notepad','word','excel'],()),(None,['--close-copy']),
                             (None,['--recover-app','1'])]:
            with self.assertRaisesRegex(ValueError,'PACKET_SCOPE_CHANGED'):
                self.build('create',apps,options,key)
        self.dest=self.dest.with_name('different')
        with self.assertRaisesRegex(ValueError,'PACKET_SCOPE_CHANGED'):self.build('create',key=key)
        self.assertFalse(self.dest.exists())

    def test_mcp_rejects_bad_bindings_and_commands(self):
        for alt in [dict(source='relative'),dict(out='tmp'),dict(apps=[]),dict(apps=['word','word']),
                    dict(apps=['chrome']),dict(another='action'),dict(recover_app=True),dict(recover_app=4),
                    dict(notepad_copy='directory'),dict(close_copy=1),dict(mode='verify',close_copy=True),
                    dict(reviewed='x'*64),dict(reviewed='a'*64),dict(out=str(self.src/'sub'))]:
            with self.subTest(alt=alt),self.assertRaises(ValueError):packet.from_mcp(self.req|alt)
        self.assertFalse(self.dest.exists())

    def test_all_validated_before_any_output(self):
        (self.src/'notepad.json').write_text('x',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'STUDY_CHANGED'):self.build()
        self.assertFalse(self.dest.exists())

    def test_unexpected_manifest_path_is_never_accepted(self):
        self.index['../hidden.json']='a'*64
        self._manifest()
        with self.assertRaisesRegex(ValueError,'STUDY_DOCUMENTS_REQUIRED'):self.build()

    def test_rewritten_checksums_do_not_mask_changes(self):
        original=self.plans['word']
        new=decode(encode(original))
        new['items'][0]['value']='추가 지시'
        self.replace('word.json',encode(new)+b'\n')
        with self.assertRaisesRegex(ValueError,'STUDY_PLAN_CHANGED'):self.build()

    def test_recorded_measurement_is_recomputed(self):
        self.data['metrics'][0]['rows'][0]['readings'][0]['value']='99999'
        self.replace('evidence.json',encode(self.data))
        with self.assertRaisesRegex(ValueError,'EVIDENCE_CHANGED'):self.build()

    def test_incompatible_alerts_and_empty_observations(self):
        self.pages['a']['table']['rows'][0][1]='--'
        self.pages['a']['table']['rows'][1][1]='12 3'
        self.pages['a']['table']['rows'].pop()
        data=study.analyze(fixture('map'),self.pages)
        self.assertEqual(packet_guard.replay(data),data)

    def test_changed_excel_citation_and_formula_rejected(self):
        file='template.xlsx'
        old=(self.src/file).read_bytes()
        for part,before,after,code in [('t1',b'B6-C6',b'C6-B6','STUDY_FORMULA_CHANGED'),
                ('t2',b'https://example.org/west',b'https://example.org/else','STUDY_LABELS_CHANGED')]:
            self.replace(file,change_zip(old,f'xl/worksheets/{part}.xml',before,after))
            with self.assertRaisesRegex(ValueError,code):self.build()

    def test_changed_word_link_rejected(self):
        new=change_zip(self.blank,'word/_rels/document.xml.rels',b'https://example.org/west',
                       b'https://example.org/else')
        self.replace('template.docx',new)
        with self.assertRaisesRegex(ValueError,'STUDY_LINK_CHANGED'):self.build()

    def test_unexpected_note_line_rejected(self):
        self.replace('template.txt',(self.src/'template.txt').read_bytes()+b'\r\n')
        with self.assertRaisesRegex(ValueError,'STUDY_LINES_CHANGED'):self.build()

    def test_verify_never_completes_interrupted_work(self):
        self.stage('excel')
        before={f:f.stat().st_mtime_ns for f in self.dest.rglob('*') if f.is_file()}
        with patch('packet.batch.execute',side_effect=AssertionError('must not edit')):
            result=packet.from_mcp(self.req|dict(mode='verify'))
        self.assertEqual(result['reason'],'INCOMPLETE_PACKET')
        self.assertEqual(before,{f:f.stat().st_mtime_ns for f in self.dest.rglob('*') if f.is_file()})

    def test_edited_first_result_blocks_later_apps(self):
        self.stage('excel')
        f=self.dest/'excel'/'result.xlsx'
        f.write_bytes(b'changed by user')
        p=self.build('resume')
        with patch('packet.batch.execute',side_effect=AssertionError('must not edit')):
            result=packet.run_packet(p,Progress(p.total))
        self.assertEqual(result['reason'],'FINAL_CHANGED')
        self.assertEqual(f.read_bytes(),b'changed by user')
        self.assertFalse((self.dest/'complete.json').exists())

    def test_out_of_order_result_is_not_skipped(self):
        self.stage('word')
        p=self.build('resume')
        with patch('packet.batch.execute',side_effect=AssertionError('must not edit')):
            result=packet.run_packet(p,Progress(p.total))
        self.assertEqual(result['reason'],'PACKET_ORDER_CHANGED')

    def test_cancellation_between_apps_stops_the_set(self):
        self.stage('excel')
        p=self.build('resume')
        progress=Progress(p.total)
        calls=[]
        def begin(worker,store,span):
            calls.append(store.plan.app)
            span.stage='batch_open'
            span.done=1
            self.assertEqual(progress.done,len(self.plans['excel']['items'])+1)
            progress.cancel()
            span.check()
        with patch('packet.batch.execute',side_effect=begin):
            result=packet.run_packet(p,progress)
        self.assertEqual(result['reason'],'CANCELLED')
        self.assertEqual(result['completed'],['excel'])
        self.assertEqual(calls,['word'])
        self.assertFalse((self.dest/'complete.json').exists())

    def test_abrupt_controller_exit_at_receipt_boundary(self):
        self.stage('excel',seal=False)
        p=self.build('resume')
        def stop(worker,store,span):raise ValueError('ESC_STOPPED')
        with patch('packet.batch.execute',side_effect=stop):
            result=packet.run_packet(p,Progress(p.total))
        self.assertEqual(result['completed'],['excel'])
        self.assertEqual(result['app'],'word')
        self.assertEqual(result['reason'],'ESC_STOPPED')
        self.assertTrue((self.dest/'excel-saved.json').is_file())

    def test_replay_requires_every_result_unchanged(self):
        self.stage(*self.req['apps'])
        p=self.build('resume')
        with patch('packet.batch.execute',side_effect=AssertionError('must not edit')):
            result=packet.run_packet(p,Progress(p.total))
            self.assertEqual(result['reused'],self.req['apps'])
            self.assertEqual(result['documents'][0]['formulas']['checked'],6)
            stamps={f:f.stat().st_mtime_ns for f in self.dest.rglob('*') if f.is_file()}
            data=Session().call('document_set',self.req|dict(mode='verify'))
            self.assertTrue(data['read_only'])
            self.assertEqual(data['receipt'],result['receipt'])
            self.assertEqual(stamps,{f:f.stat().st_mtime_ns for f in self.dest.rglob('*') if f.is_file()})
            (self.dest/'word-saved.json').unlink()
            self.assertEqual(packet.run_packet(p,Progress(p.total))['reason'],'PACKET_RECEIPT_CHANGED')
            self.assertFalse((self.dest/'word-saved.json').exists())

    def test_existing_final_receipt_cannot_be_replaced(self):
        self.stage(*self.req['apps'])
        f=self.dest/'complete.json'
        f.write_bytes(b'changed')
        data=Session().call('document_set',self.req|dict(mode='verify'))
        self.assertEqual(data['reason'],'PACKET_RESULT_CHANGED')
        self.assertEqual(f.read_bytes(),b'changed')

    def test_cross_job_lock(self):
        self.stage('excel')
        with exclusive(self.dest/'excel',True):
            with self.assertRaisesRegex(ValueError,'RUN_BUSY'):
                packet.from_mcp(self.req|dict(mode='verify'))

    def test_cancelled_before_start_leaves_no_folder(self):
        flag=threading.Event()
        flag.set()
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
            packet.from_mcp(self.req|dict(mode='create'),flag)
        self.assertFalse(self.dest.exists())

    def watch(self):
        return self.build('create',extra=['--close-copy','--recover-worker-once'])

    def ticket(self):
        return packet_watch.token(self.watch(),[decode((self.dest/'excel-saved.json').read_bytes())])

    def test_worker_recovery_is_an_explicit_separately_reviewed_option(self):
        opts=['--close-copy']
        base=self.build(extra=opts)
        watch=self.watch()
        self.assertNotEqual(base.reviewed,watch.reviewed)
        for req in (dict(recover_worker_once=True),dict(close_copy=True,recover_worker_once=1),
                    dict(apps=['excel'],close_copy=True,recover_worker_once=True)):
            with self.assertRaises(ValueError):packet.from_mcp(self.req|req)
        with self.assertRaisesRegex(ValueError,'PACKET_SCOPE_CHANGED'):
            self.build('create',extra=opts,key=watch.reviewed)
        self.assertFalse(self.dest.exists())

    def test_worker_exactly_once_and_second_verification(self):
        self.stage('excel')
        job=self.watch()
        mark=self.ticket()
        progress=Progress(job.total)
        records=packet_watch.validate_handoff(job,mark)
        self.assertEqual([r['app'] for r in records],['excel'])
        packet_watch.authorize_once(job,mark,progress)
        with self.assertRaisesRegex(ValueError,'WORKER_RECOVERY_USED'):
            packet_watch.authorize_once(job,mark,progress)
        self.assertEqual(decode((job.out/packet_watch.ONCE).read_bytes()),mark)
        self.assertFalse((job.out/'complete.json').exists())

    def test_worker_refuses_different_checkpoint(self):
        self.stage('excel')
        job=self.watch()
        for mark in (self.ticket()|dict(proof='0'*64),self.ticket()|dict(completed=True),
                     self.ticket()|dict(completed=2),{},None):
            with self.assertRaises(ValueError):packet_watch.validate_handoff(job,mark)
        self.assertFalse((self.dest/packet_watch.ONCE).exists())

    def test_worker_requires_evidence_the_last_editor_departed(self):
        self.stage('excel')
        state=self.dest/'excel'/'batch-state.json'
        doc=decode(state.read_bytes())
        del doc['closed_generation']
        state.write_bytes(encode(doc))
        with self.assertRaisesRegex(ValueError,'NO_SAFE_WORKER_BOUNDARY'):
            packet_watch.validate_handoff(self.watch(),self.ticket())
        self.assertFalse((self.dest/packet_watch.ONCE).exists())

    def test_worker_refuses_started_app_or_extra_content(self):
        self.stage('excel')
        job=self.watch()
        mark=self.ticket()
        tmp=self.dest/'word'/'manual.docx'
        tmp.write_bytes(b'keep')
        with self.assertRaisesRegex(ValueError,'NO_SAFE_WORKER_BOUNDARY'):packet_watch.validate_handoff(job,mark)
        self.assertEqual(tmp.read_bytes(),b'keep')
        tmp.unlink()
        with exclusive(self.dest/'word',True) as folder:
            current=packet.StudyStore(folder,job.inputs['word'],job.model,True)
            current.begin()
        with self.assertRaisesRegex(ValueError,'NO_SAFE_WORKER_BOUNDARY'):
            packet_watch.authorize_once(job,mark,Progress(job.total))
        self.assertFalse((self.dest/packet_watch.ONCE).exists())

    def test_worker_refuses_late_edits_after_claim(self):
        self.stage('excel')
        job=self.watch()
        mark=self.ticket()
        packet_watch.authorize_once(job,mark,Progress(job.total))
        (job.out/'word'/'changed.txt').write_text('new',encoding='utf8')
        resumed=self.build('resume',extra=['--close-copy','--recover-worker-once'])
        with patch('packet.batch.execute',side_effect=AssertionError('must not edit')):
            data=packet.run_packet(resumed,Progress(job.total),prior_boundary=mark)
        self.assertEqual(data['reason'],'NO_SAFE_WORKER_BOUNDARY')

    def test_live_editor_option_requires_separate_review(self):
        opts=['--close-copy','--recover-worker-once','--recover-editor-once']
        base=self.watch()
        monitored=self.build('create',extra=opts)
        self.assertNotEqual(base.reviewed,monitored.reviewed)
        self.assertTrue(monitored.describe()['recover_editor_once'])
        with self.assertRaisesRegex(ValueError,'CHECK_EDITOR_WATCH'):
            self.build(extra=['--recover-editor-once','--close-copy'])
        with self.assertRaisesRegex(ValueError,'PACKET_SCOPE_CHANGED'):
            self.build('create',extra=opts,key=base.reviewed)
        with self.assertRaisesRegex(ValueError,'CHECK_EDITOR_WATCH'):
            packet.from_mcp(self.req|dict(close_copy=True,recover_editor_once=1,recover_worker_once=True))

    def test_no_caller_supplied_window_can_attach_to_a_document_set(self):
        for extra in (dict(live_point={'hwnd':10}),dict(prior_boundary={}),dict(recovered=True)):
            with self.assertRaisesRegex(ValueError,'CHECK_PACKET_FIELDS'):
                packet.from_mcp(self.req|extra)
        self.assertFalse(self.dest.exists())

    def test_worker_cancelled_before_claim(self):
        self.stage('excel')
        job=self.watch()
        progress=Progress(job.total)
        progress.cancel()
        with self.assertRaisesRegex(ValueError,'CANCELLED'):
            packet_watch.authorize_once(job,self.ticket(),progress)
        self.assertFalse((self.dest/packet_watch.ONCE).exists())

if __name__=='__main__':unittest.main()
