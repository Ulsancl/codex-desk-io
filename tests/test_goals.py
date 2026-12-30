"""No real desktop or Chrome access. Local test inputs and one-use loopback only."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
import json
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]
SCRIPTS=BASE/'skills/jarvis-io/scripts'
WINDOWS=SCRIPTS.parent/'windows/scripts'
sys.path[:0]=[str(SCRIPTS),str(WINDOWS)]
import engine,goal_graph,run_state,run_tasks,page_bridge,desktop_goal
from local_files import encode,decode
from jarvis_mcp import Session

URL='https://example.org/registration'
AUDIT={'kind':'compare','id':'audit','plan':'data'}


def graph(*goals):return dict(schema=1,goals=list(goals))


def page():
    data=json.loads((BASE/'examples/evidence.json').read_bytes())
    return dict(schema=1,url=URL,heading='Spring',figures=['A chart'],table=data['sources'][0].pop('table')),data


class Work(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.output=self.home/'run'
        self.source=self.home/'data.json'
        self.source.write_bytes((BASE/'examples/evidence.json').read_bytes())
        self.plan=self.home/'task.json'

    def run_job(self,plan,*extra,inputs=None,events=None):
        self.plan.write_bytes(encode(plan))
        args=[str(self.plan),'--headless','--out',str(self.output),*extra]
        for k,f in (inputs or {'data':self.source}).items():args+=['--input',k,str(f)]
        return engine.run(engine.parser().parse_args(args),events)

    def test_preview_reads_no_bindings(self):
        result=engine.from_mcp('plan_goals',dict(plan=graph(AUDIT)))
        self.assertEqual(result['goals'][0]['inputs'],('data',))
        self.assertFalse(self.output.exists())

    def test_preflight_without_side_effects(self):
        for g in (graph(AUDIT,AUDIT),graph(AUDIT|dict(needs=['audit'])),graph(AUDIT|dict(needs=['missing'])),
                  graph(AUDIT|dict(id='aux')),graph(AUDIT|dict(id='x/y')),graph(AUDIT|dict(plan='../a')),
                  graph(AUDIT|dict(command='anything')),graph(AUDIT|dict(require_agreement=1)),
                  graph(AUDIT|dict(kind='shell')),graph(AUDIT|dict(target='app'))):
            with self.subTest(g=g),self.assertRaises(ValueError):self.run_job(g)
        self.assertFalse(self.output.exists())

    def test_inputs_bound_exactly(self):
        with self.assertRaisesRegex(ValueError,'BIND_EXACT_INPUTS'):
            self.run_job(graph(AUDIT),inputs=dict(data=self.source,extra=self.source))
        self.assertFalse(self.output.exists())

    def test_new_folder_only(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):
            self.run_job(graph(AUDIT))
        self.assertFalse(list(self.output.iterdir()))

    def test_stop_before_write_or_dependent(self):
        data=self.run_job(graph(AUDIT|dict(kind='report',require_agreement=True),
                                AUDIT|dict(id='next',needs=['audit'])))
        self.assertEqual(data['reason'],'REVIEW_REQUIRED')
        self.assertEqual(data['handoff'],'review_evidence')
        self.assertEqual(data['goals']['next']['status'],'not_started')
        self.assertFalse((self.output/'report-audit').exists())
        record=(self.output/'progress.json').read_bytes()
        self.assertNotIn(str(self.source).encode(),record)
        self.assertNotIn('등록'.encode(),record)
        self.assertEqual(decode(record)['status'],'stopped')

    def test_resume_verifies_source_and_journal(self):
        task=graph(AUDIT)
        self.assertEqual(self.run_job(task)['attempt'],1)
        self.assertEqual(self.run_job(task,'--resume')['attempt'],2)
        self.source.write_bytes(self.source.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'RUN_OR_INPUT_CHANGED'):
            self.run_job(task,'--resume')
        self.assertEqual(decode((self.output/'progress.json').read_bytes())['attempt'],2)

    def test_mutation_between_stages_stops_next_job(self):
        def change(event):
            if event['stage']=='extract':self.source.write_bytes(b'{}')
        result=self.run_job(graph(AUDIT,AUDIT|dict(needs=['audit'],id='other')),events=change)
        self.assertEqual(result['reason'],'INPUT_CHANGED')
        self.assertEqual(result['goals']['other']['status'],'not_started')

    def test_parallelism_and_dependencies(self):
        tasks=graph(AUDIT,AUDIT|dict(id='also'),AUDIT|dict(id='last',needs=['audit','also']))
        barrier=threading.Barrier(2,timeout=5)
        seen=[]
        real=run_tasks.execute
        def staged(g,ctx):
            if g.key!='last':barrier.wait()
            else:self.assertEqual(ctx.progress.done,2)
            seen.append(g.key)
            return real(g,ctx)
        original=engine.schedule
        with patch.object(engine,'schedule',side_effect=lambda g,c,j:original(g,c,j,staged)):
            result=self.run_job(tasks)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['peak_scheduled'],2)
        self.assertEqual(result['unique_inputs'],1)
        self.assertEqual(seen[-1],'last')

    def test_cancellation_prevents_work(self):
        event=threading.Event()
        event.set()
        request=dict(plan=graph(AUDIT),inputs=[dict(id='data',path=str(self.source))],out=str(self.output))
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
            engine.from_mcp('run_goals',request,event)
        self.assertFalse(self.output.exists())

    def test_window_scope_is_not_file_authority(self):
        task=graph(dict(id='view',kind='window',target='data'))
        with self.assertRaisesRegex(ValueError,'BIND_DESKTOP_SEPARATELY'):self.run_job(task)
        with self.assertRaisesRegex(ValueError,'USE_DESKTOP_TOOLS'):
            engine.from_mcp('run_goals',dict(plan=task,inputs=[dict(id='data',path=str(self.source))],out=str(self.output)))
        with self.assertRaisesRegex(ValueError,'CHECK_DESKTOP_GRANTS'):self.run_job(graph(AUDIT),'--focus','audit')
        self.assertFalse(self.output.exists())

    def test_session_planning_discards_ticket(self):
        session=Session()
        session.pending=('old',)
        result=session.call('plan_goals',dict(plan=graph(AUDIT),timing=True))
        self.assertIn('plan',result['timing']['stages_ms'])
        self.assertEqual(result['status'],'planned')
        self.assertIsNone(session.pending)
        self.assertIsNone(session.win)

    def test_no_blind_resume_of_existing_artifacts(self):
        task=graph(AUDIT|dict(kind='report'))
        with patch('report.run',side_effect=ValueError('BOOK_TIMEOUT')):
            self.assertEqual(self.run_job(task)['reason'],'BOOK_TIMEOUT')
        folder=self.output/'report-audit'
        folder.mkdir()
        book=folder/'comparison.xlsx'
        book.write_bytes(b'keep')
        result=self.run_job(task,'--resume')
        self.assertEqual(result['status'],'stopped')
        self.assertEqual(book.read_bytes(),b'keep')

    def test_web_to_compare_uses_original_source(self):
        packet,plan=page()
        web=self.home/'capture.json'
        web.write_bytes(encode(packet))
        self.source.write_bytes(encode(plan))
        task=graph(AUDIT|dict(pages={'desk':'browser'}),dict(id='browser',kind='web',page='capture',url=URL))
        result=self.run_job(task,inputs={'data':self.source,'capture':web})
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['goals']['audit']['summary']['counts']['agree'],3)
        self.assertEqual(result['goals']['browser']['captions'],1)

    def test_web_address_and_data_errors(self):
        sample,plan=page()
        for value in (URL+'?token=x',URL+'#x','http://example.org/','https://localhost/','https://127.0.0.1/'):
            with self.assertRaises(ValueError):page_bridge.public_url(value)
        for bad in (dict(url='https://other.example.org/'),dict(command='open'),dict(figures=['\n']),
                    dict(table=dict(headers=['x','x'],rows=[['a','b']])),
                    dict(table=dict(headers=['x'],rows=[['a','b']]))):
            with self.assertRaises(ValueError):page_bridge.page_data(sample|bad,URL)
        plan['sources'][0]['url']='https://other.example.org/'
        with self.assertRaisesRegex(ValueError,'PAGE_SOURCE_MISMATCH'):
            run_tasks.bind_pages(plan,dict(desk='one'),dict(one=sample))

    def test_loopback_rejects_bad_origin_code_and_page_then_accepts_once(self):
        ext='a'*32
        origin='chrome-extension://'+ext
        packet,_=page()
        server,pair=page_bridge.listen(ext,URL,seconds=4)
        _,key=pair.split('-',1)
        with server,ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(server.receive)
            def send(origin,key,packet):
                client=HTTPConnection('127.0.0.1',server.server_port,timeout=2)
                try:
                    client.request('POST','/table',encode(dict(key=key,page=packet)),
                                   {'Origin':origin,'Content-Type':'text/plain;charset=UTF-8'})
                    response=client.getresponse()
                    if response.status==403:
                        self.assertIsNone(response.getheader('Access-Control-Allow-Origin'))
                        self.assertEqual(response.read(),b'')
                    return response.status
                finally:client.close()
            for _ in range(8):self.assertEqual(send('https://example.org',key,packet),403)
            self.assertEqual(send(origin,'wrong',packet),403)
            self.assertEqual(send(origin,key,packet|dict(url='https://other.example.org/')),403)
            self.assertEqual(send(origin,key,packet),204)
            self.assertEqual(pending.result(),packet)

    def test_expired_receiver(self):
        listener,_=page_bridge.listen('b'*32,URL,seconds=.02)
        with listener,self.assertRaisesRegex(ValueError,'PAIR_EXPIRED'):listener.receive()

    def test_find_snapshots_and_locations(self):
        text=self.home/'notes.txt'
        text.write_text(('plain line\n'*2200)+'보고서',encoding='utf-8')
        self.source.write_bytes(encode(dict(terms=[dict(id='report',text='보고서')],
                                            sources=[dict(id='note',lines=[1,2201])])))
        result=self.run_job(graph(AUDIT|dict(kind='find',sources=dict(note='notes'))),'--details',
                            inputs=dict(data=self.source,notes=text))
        self.assertEqual(result['status'],'verified')
        hit=result['details']['audit']['terms'][0]['results'][0]
        self.assertEqual(hit['status'],'unique')
        self.assertEqual(hit['locations'][0]['line'],2201)

    def test_visual_mask_and_exact_last_pixel(self):
        from PIL import Image
        old=Image.new('RGB',(100,80),'white')
        current=old.copy()
        current.putpixel((0,0),(255,254,255))
        options=dict(regions=[dict(id='a',preview=True)],masks=[[0,0,10,10]])
        self.assertEqual(run_tasks.visible_delta(old,current,options,lambda:None),[])
        current.putpixel((99,79),(255,255,254))
        self.assertEqual(run_tasks.visible_delta(old,current,options,lambda:None),[dict(id='a',box=[99,79,1,1])])

    def test_same_scene_never_invokes_ocr(self):
        from PIL import Image
        img=self.home/'screen.png'
        Image.new('RGB',(100,80),'white').save(img)
        self.source.write_bytes(encode(dict(regions=[dict(id='a',ocr=True)])))
        task=graph(AUDIT|dict(kind='scene',image='screen',previous='screen'))
        with patch('visual.analyze',side_effect=AssertionError):
            out=self.run_job(task,inputs=dict(data=self.source,screen=img))
        self.assertEqual(out['goals']['audit']['ocr_calls'],0)
        self.assertEqual(out['goals']['audit']['comparison'],'unchanged')

    def test_rejects_point_only_change_side_channel(self):
        from PIL import Image
        image=Image.new('RGB',(10,10))
        with self.assertRaisesRegex(ValueError,'COMPARE_VISIBLE_REGIONS'):
            run_tasks.visible_delta(image,image,dict(regions=[dict(id='dot',points=[[1,1]])]),lambda:None)

    def test_desktop_grants_limits_and_target_shape(self):
        with self.assertRaises(ValueError):desktop_goal.validate(dict(app='calculator',command='run'))
        with self.assertRaises(ValueError):desktop_goal.validate(dict(app='calculator'),True)
        with self.assertRaises(ValueError):desktop_goal.validate(dict(app='notepad',document='x.bat'))
        with self.assertRaises(ValueError):desktop_goal.local_document(self.source,dict(app='word',document='x.docx'))
        task=graph(dict(id='doc',kind='window',target='doc'))
        with self.assertRaisesRegex(ValueError,'NO_FOCUS_OR_OPEN_ON_RESUME'):
            self.run_job(task,'--desktop','doc',str(self.source),'--focus','doc','--resume')

    def test_open_once_and_recheck(self):
        from unittest.mock import Mock
        win=Mock()
        win.observation_ready.return_value=True
        win.active.return_value=84
        outcome=dict(hwnd=84,foreground=True)
        spec=dict(app='notepad',document='sample.txt')
        launch=Mock()
        not_found=ValueError('TARGET_NOT_FOUND')
        with patch('native.locate',side_effect=[not_found,not_found,outcome,outcome]):
            res=desktop_goal.ensure_window(win,spec,lambda:None,opening='scope',focus=True,launcher=launch)
        self.assertTrue(res['launched'])
        launch.assert_called_once_with(spec,'scope')
        for state in (outcome,ValueError('AMBIGUOUS_TARGET'),ValueError('ACCESS_DENIED')):
            with patch('native.locate',side_effect=[state]),self.assertRaises(ValueError):
                desktop_goal.ensure_window(win,spec,lambda:None,opening='scope',launcher=launch)
        self.assertEqual(launch.call_count,1)

    def test_deleted_verified_report_not_regenerated(self):
        job=graph(AUDIT|dict(kind='report'))
        with patch('report.run',return_value={'verified':True}):
            self.assertEqual(self.run_job(job)['status'],'verified')
        with patch('report.run',side_effect=AssertionError):
            result=self.run_job(job,'--resume')
        self.assertEqual(result['reason'],'MISSING_VERIFIED_OUTPUT')

    def test_must_match_each_search_once(self):
        with patch('run_tasks.search',return_value=({'matches':{'missing':1}},{})):
            with self.assertRaisesRegex(ValueError,'SEARCH_REVIEW_REQUIRED'):
                from types import SimpleNamespace
                task=graph(AUDIT|dict(kind='find',sources={'a':'b'},require_unique=True))
                goal=goal_graph.compile_goals(task)['audit']
                run_tasks.execute(goal,SimpleNamespace(inputs=None,partial={}))

    def test_report_infers_scene_and_web_dependencies(self):
        plan=decode((BASE/'examples/web-goals.json').read_bytes())
        goals=goal_graph.compile_goals(plan)
        self.assertEqual(set(goals['review'].needs),{'page','picture'})
        plan['goals'][-1]['figures'][0]['source']='log'
        with self.assertRaisesRegex(ValueError,'SCENE_SOURCE_MISMATCH'):goal_graph.compile_goals(plan)

    def test_crop_does_not_grant_whole_figure(self):
        folder=BASE/'examples'
        plan=decode((folder/'web-goals.json').read_bytes())
        self.source.write_bytes(encode(dict(regions=[dict(id='crop',crop=[0,0,60,60],preview=True)])))
        with self.assertRaisesRegex(ValueError,'WHOLE_SCENE_PREVIEW_REQUIRED'):
            self.run_job(plan,inputs=dict(browser=folder/'web-table.json',visual=self.source,
                                         review=folder/'web-plan.json',board=folder/'markers.png'))
        self.assertFalse(self.output.exists())

    def test_figure_masks_carry_to_export(self):
        from PIL import Image
        from base64 import b64decode
        from io import BytesIO
        from report_model import SceneFigure,figure
        png=(BASE/'examples/markers.png').read_bytes()
        value=figure('panel',SceneFigure(png,'.png',([10,10,30,30],)),'Caption',{'panel':0})
        masked=Image.open(BytesIO(b64decode(value['png']))).convert('RGB')
        self.assertIsNone(masked.crop((10,10,40,40)).getbbox())
        self.assertNotEqual(masked.getpixel((1,1)),(0,0,0))

    def test_change_wait_requires_a_settled_scoped_change(self):
        with self.assertRaisesRegex(ValueError,'CHANGE_WAIT_SCOPE'):
            desktop_goal.validate(dict(app='calculator',wait_for_change_ms=250))
        with self.assertRaisesRegex(ValueError,'COMPARE_VISIBLE_REGIONS'):
            desktop_goal.validate(dict(app='calculator',regions=[dict(id='x',points=[[1,1]])],
                                       wait_for_change_ms=250))
        desktop_goal.validate(dict(app='calculator',regions=[dict(id='x',preview=True)],
                                   wait_for_change_ms=250))

    def test_editor_accessibility_only(self):
        import native
        from window_frame import validate_owner
        spec=dict(app='vscode',document='demo.md')
        validate_owner('vscode','Code.exe','Chrome_WidgetWin_1')
        with self.assertRaises(ValueError):validate_owner('vscode','chrome.exe','Chrome_WidgetWin_1')
        self.assertTrue(native.document_title('vscode','demo.md','demo.md - Visual Studio Code'))
        self.assertFalse(native.document_title('vscode','demo.md','demo.md - work - Visual Studio Code'))
        desktop_goal.validate(spec|dict(controls=[dict(id='chosen',point=[34,60])]))
        for option in (dict(preview=True),dict(preview=True,prepare=True),dict(ocr=True)):
            with self.assertRaisesRegex(ValueError,'CONTROL_PROBE_ONLY'):
                native.parse(dict(op='view',hwnd=5,**spec,**option),False)

    def test_focus_rebind(self):
        from unittest.mock import Mock
        win=Mock()
        win.active.side_effect=[8,8,8,9]
        win.observation_ready.return_value=True
        one=dict(hwnd=9,foreground=False)
        with patch('native.locate',side_effect=[one,dict(hwnd=10,foreground=True)]),patch('document_focus.focus') as fg:
            with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):
                desktop_goal.ensure_window(win,dict(app='excel',document='x.xlsx'),lambda:None,focus=True)
            fg.assert_called_once()


if __name__=='__main__':unittest.main()
