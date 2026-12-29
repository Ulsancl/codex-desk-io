"""No live desktop, clipboard, hooks, files outside temp or network in this suite."""
from contextlib import contextmanager
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageFont, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'/'windows'/'scripts'))
import native
import native_api
import local_ocr
import numerals
from window_frame import Target

T=Target(21,24,'notepad',hashlib.sha256(b'fixture').hexdigest(),'Notepad',(-100,-5,150,95))
B=native_api.Binding(T,918,88,'edit',(-97,3,147,91),144)
CLICK={'op':'click','point':[10,23]}


class Stub:
    def __init__(self):
        self.clock=8000
        self.bound=B
        self.intervention=(31,4,9)
        self.frame=Image.new('RGB',(250,100))
        self.calls=0
        self.locked=False
        self.before=None

    def active(self):return self.bound.target.hwnd
    def activity(self):return self.intervention
    def tick64(self):return self.clock
    def binding(self,*_args):return self.bound
    def pixels(self,b):
        if self.before:self.before()
        return self.frame
    @contextmanager
    def exclusive(self):
        native.require(not self.locked,'OTHER_OPERATOR')
        self.locked=True
        try:yield
        finally:self.locked=False
    def dispatch(self,b,action,activity):
        self.calls+=1
        self.frame=Image.new('RGB',(250,100),'white')
        return 3


class TestFlow(unittest.TestCase):
    def setUp(self):
        self.w=Stub()
        self.proof,_=native.observe(self.w,'notepad',T.title_digest,21)

    def attempt(self,proof=None,verify=None):
        return native.apply_once(self.w,proof or self.proof,CLICK,timeout=0,verify=verify)[0]

    def test_ready_requires_foreground(self):
        with self.assertRaises(ValueError):
            native.observe(self.w,'notepad',T.title_digest,76)
    def test_changed_identity_or_bounds(self):
        for which in (B._replace(process_start=919),B._replace(focus=89),B._replace(dpi=120),
                      B._replace(client=(-97,2,147,91)),B._replace(target=T._replace(pid=100))):
            self.w.bound=which
            with self.assertRaises(ValueError):
                self.attempt(dict(self.proof))
        self.assertEqual(self.w.calls,0)
    def test_interrupted_or_expired(self):
        for tick,activity in [(7999,(31,4,9)),(53001,(31,4,9)),(8001,(32,4,9)),(8010,(31,5,9))]:
            self.w.clock=tick
            self.w.intervention=activity
            with self.assertRaises(ValueError):
                self.attempt(dict(self.proof))
        self.assertEqual(self.w.calls,0)
    def test_occurred_during_screen(self):
        self.w.before=lambda:setattr(self.w,'intervention',(60,30,50))
        with self.assertRaises(ValueError):self.attempt()
        self.assertEqual(self.w.calls,0)
    def test_stale_pixel(self):
        self.w.frame.putpixel((50,50),(21,30,255))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.attempt()
        self.assertEqual(self.w.calls,0)
    def test_no_desired_state_replay(self):
        for status in (True,None):
            with self.assertRaises(ValueError):self.attempt(dict(self.proof),lambda _:status)
        self.assertEqual(self.w.calls,0)
    def test_one_shot(self):
        r=self.attempt()
        self.assertTrue(r['changed'])
        self.assertFalse(r['verified'])
        with self.assertRaises(ValueError):self.attempt()
        self.assertEqual(self.w.calls,1)
    def test_explicit_semantic_check(self):
        self.assertTrue(self.attempt(verify=lambda im:im.getpixel((0,0))[0]==255)['verified'])
    def test_no_false_positive(self):
        r=self.attempt(verify=lambda im:False)
        self.assertTrue(r['changed'])
        self.assertFalse(r['verified'])
        self.assertEqual(self.w.calls,1)
    def test_lost_target_after_input(self):
        real=self.w.dispatch
        def lost(*args):
            count=real(*args)
            self.w.bound=B._replace(target=T._replace(hwnd=777))
            return count
        self.w.dispatch=lost
        result,frame=native.apply_once(self.w,self.proof,CLICK)
        self.assertEqual(result['status'],'CHECK_TARGET_AGAIN')
        self.assertIsNone(frame)
        self.assertEqual(self.w.calls,1)
    def test_lock(self):
        self.w.locked=True
        with self.assertRaisesRegex(ValueError,'OTHER_OPERATOR'):self.attempt()
        self.assertEqual(self.w.calls,0)
    def test_ticket_store_atomic_and_no_plaintext(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'LOCALAPPDATA':d}):
            k=native.save_proof(self.proof)
            def read(_i):
                try:return native.consume(k)
                except ValueError:return None
            with ThreadPoolExecutor(6) as ex: out=list(ex.map(read,range(6)))
            self.assertEqual(out.count(self.proof),1)
            self.assertEqual(len(list(native.store_dir().iterdir())),0)
            for bad in ('..','../ticket','f'*33,''):
                with self.assertRaises(ValueError):native.consume(bad)

    def test_cli_view_then_only_one_click(self):
        def invoke(body,*args):
            payload=io.TextIOWrapper(io.BytesIO(json.dumps(body).encode()))
            with patch.object(native,'Desktop',return_value=self.w), \
                    patch.object(sys,'stdin',payload),patch.object(sys,'stdout',new_callable=io.StringIO) as out,\
                    patch.object(sys,'argv',['native.py',*args]):
                native.main()
                return json.loads(out.getvalue())
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'LOCALAPPDATA':d}):
            before=Path(d)/'before.png'
            after=Path(d)/'after.png'
            request={'op':'view','app':'notepad','title_sha256':T.title_digest,
                     'preview':True,'prepare':True}
            with self.assertRaisesRegex(ValueError,'SELECT_PREVIEW'):
                invoke(request)
            response=invoke(request,'--image-out',str(before))
            self.assertNotIn('png',response)
            self.assertTrue(response['image_written'])
            action={'op':'act','ticket':response['ticket'],'action':CLICK,'preview':True}
            with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):
                invoke(action,'--execute','--image-out',str(before))
            self.assertEqual(self.w.calls,0)
            got=invoke(action,'--execute','--image-out',str(after))
            self.assertTrue(got['dispatched'] and got['changed'] and not got['verified'])
            self.assertNotEqual(before.read_bytes(),after.read_bytes())
            with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
                invoke(action,'--execute','--inline')
            self.assertEqual(self.w.calls,1)

    def test_after_dispatch_read_retry_never_repeats_input(self):
        def delayed(im):
            if im.getpixel((0,0))[0]==0:return False
            delayed.seen+=1
            return delayed.seen==2
        delayed.seen=0
        result,_=native.apply_once(self.w,self.proof,CLICK,timeout=600,verify=delayed)
        self.assertTrue(result['verified'])
        self.assertEqual(self.w.calls,1)


class Inputs(unittest.TestCase):
    def test_negative_desktop(self):
        for span in (3,1920,3840,65536):
            for point in (0,1,span//2,span-1):
                absolute=native_api.normalized(point-1920,-1920,span)
                self.assertEqual(absolute*span//65536,point)
        for bad in (10,-1):
            with self.assertRaises(ValueError):native_api.normalized(bad,0,10)
    def test_unicode_down_up_pairs(self):
        for value in ('Codex','김밥 583','가','안녕🌙'):
            pairs=list(native_api.unicode_pairs(value))
            self.assertEqual(len(pairs),len(value.encode('utf-16-le')))
            raw=bytearray()
            for press,release in zip(pairs[::2],pairs[1::2]):
                first,second=press.payload.key,release.payload.key
                self.assertEqual((first.vk,first.flags,second.flags),(0,4,6))
                self.assertEqual(first.scan,second.scan)
                raw.extend(first.scan.to_bytes(2,'little'))
            self.assertEqual(value,raw.decode('utf-16-le'))
    def test_text_boundaries(self):
        for value in ('','a\n','\t','\r','\x00','\u202eabc','\u2067','x'*161):
            with self.assertRaises(ValueError):native.validate({'op':'type','text':value})
        for focus in ('button','password','other',''):
            with self.assertRaises(ValueError):
                native.check_action(B._replace(focus_class=focus),{'op':'type','text':'ok'})
        for val in (' =4','+40','@tag','-2'):
            with self.assertRaises(ValueError):
                native.check_action(B._replace(target=T._replace(app='excel'),focus_class='excel7'),
                                    {'op':'type','text':val})
    def test_invalid_ops(self):
        for action in ({'op':'raw'},{'op':'type','text':'x','extra':True},{'op':'key','key':'Enter'},
                       {'op':'click','point':[10,0]},{'op':'scroll','steps':7,'point':[10,20]},
                       {'op':'digit','digit':'2'}, {'op':'click','point':[True,5]}):
            with self.assertRaises(ValueError):native.check_action(B,action)
    def test_no_partial_resend(self):
        for sent in (0,1):
            w=Stub()
            calls=[]
            w.send=lambda *args: calls.append(args[0]) or sent
            with self.assertRaisesRegex(RuntimeError,'DELIVERY_UNKNOWN'):
                native_api.Desktop.dispatch(w,B,{'op':'type','text':'x'},w.activity())
            self.assertEqual(calls,[2])
    def test_reject_wrong_hit(self):
        class MouseWin:
            clip=staticmethod(lambda ptr:(setattr(ptr._obj,'left',-200) or setattr(ptr._obj,'right',400)
                                         or setattr(ptr._obj,'bottom',200) or True))
            hit=staticmethod(lambda p:92)
            root=staticmethod(lambda *args:910)
        with self.assertRaisesRegex(ValueError,'OCCLUDED'):
            native_api.Desktop.point_events(MouseWin(),B,CLICK)
    def test_no_accidental_execution(self):
        with self.assertRaises(ValueError):native.parse({'op':'act','action':CLICK,'preview':True},False)
        with self.assertRaises(ValueError):native.parse({'op':'view','app':'notepad','ocr':True},False)
        with self.assertRaises(ValueError):native.parse({'op':'view','app':'calculator','prepare':True,
                                                        'preview':True,'crop':[1,1,8,9]},False)
        with self.assertRaises(ValueError):json.loads('{"op":1,"op":2}',object_pairs_hook=native.no_duplicates)
    def test_destination(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/'결과.png'
            self.assertEqual(native.output_path(str(file)),file.absolute())
            file.write_bytes(b'old')
            for item in (file,'//unsafe/frame.png','https://a/shot.png','file.png:alt','other.txt'):
                with self.assertRaises(ValueError):native.output_path(str(item))
            self.assertEqual(file.read_bytes(),b'old')
    def test_roi(self):
        for crop in ([0,0,0,1],[True,0,1,1],[0,0,15,15],[-2,0,1,1]):
            with self.assertRaises(ValueError):local_ocr.region((12,12),crop)
        hit={'text':'항목 12','box':[0,0,2,3]}
        self.assertEqual(local_ocr.unique([hit],'항목 12'),hit['box'])
        with self.assertRaises(ValueError):local_ocr.unique([hit],'항목 2')
        with self.assertRaises(ValueError):local_ocr.unique([hit,hit],'항목 12')
    def test_digits(self):
        if not numerals.templates():
            self.skipTest('No reference font')
        for name in ('segoeui.ttf','DejaVuSans.ttf'):
            try:font=ImageFont.truetype(name,54)
            except OSError:continue
            for char in "0123456789":
                sample=Image.new('RGB',(110,100),'black')
                ImageDraw.Draw(sample).text((10,4),char,fill='white',font=font)
                self.assertEqual(numerals.digit(sample,[0,0,110,100]),char)
            break
        self.assertIsNone(numerals.digit(Image.new('RGB',(20,30),'black'),[0,0,20,30]))


if __name__=='__main__':
    unittest.main()
