"""Browser-independent checks for the signed web interaction boundary."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import sys,base64,io
from PIL import Image
HOME=Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'
sys.path[:0]=[str(HOME/'scripts'),str(HOME/'windows'/'scripts')]
import web_session as web
import chrome_link as link
import jarvis_mcp as rpc
from local_files import encode

URL='https://public.example.org/info'
TASK={'url':URL}
CONFIG=dict(id='c'*32,key='f'*64,sites=['https://example.org'],optional_https=True,interactive_web=True)
LOGIN=dict(op='login',url=URL,return_url='https://public.example.org/ready',marker='Continue')


def explore(*tasks):return dict(op='explore',tasks=list(tasks))


def scene(**extra):
    return dict(dict(url=URL,sent=False,effect='observed',title='Report',heading='Facts',
            controls=[],searches=[],blocks=[],images=[],tables=[],pixels=[],data=[]),**extra)


class Requests(TestCase):
    def test_array_limits_and_sites(self):
        web.validate(explore(TASK|{'images':[1,2],'tables':[1]},dict(url='https://other.example.org/')))
        for bad in [explore(),explore(TASK,TASK),explore(TASK|{'images':[0]}),explore(TASK|{'tables':[1,1]}),
                    explore(TASK|{'tables':[True]}),explore(TASK|{'images':[32,1,2,3]}),
                    explore(TASK|{'images':[1,2]},dict(url='https://others.org/',images=[3,4]))]:
            with self.assertRaises(ValueError):web.validate(bad)

    def test_scope_rejects_disallowed_urls_before_any_browser(self):
        for url in ['http://public.org/','https://a.test/','https://example.org/?query=x','https://127.0.0.1/',
                    'https://example.org/#hash','https://user@example.org/','chrome://extensions/']:
            with self.subTest(url=url),self.assertRaises(ValueError):web.validate(explore(dict(url=url)))

    def test_arbitrary_code_tabs_keys_and_signins_are_not_tasks(self):
        for field in ('selector','script','submit','password','tabId','key','cookie','url_override'):
            with self.assertRaises(ValueError):web.validate(explore(TASK|{field:'arbitrary'}))
        for k in ('submit','delete','pay','allow','signin','click','type','navigate'):
            with self.assertRaises(ValueError):web.validate(explore(TASK|dict(action=dict(kind=k,label='a'))))

    def test_one_effect_per_batch(self):
        a=dict(kind='expand',label='Examples')
        b=dict(kind='search',query='Climate data')
        with self.assertRaises(ValueError):
            web.validate(explore(TASK|dict(action=a),dict(url='https://example.org/',action=b)))

    def test_search_query_restrictions(self):
        for q in ['바다 온도','bar chart','Green and blue','2025 data']:
            web.validate(explore(TASK|dict(action=dict(kind='filter',query=q))))
        for q in ['line\nbreak','t@x.org','?q=','/a','  text','file:hello','https://secret.org/','x'*101]:
            with self.assertRaises(ValueError):web.validate(explore(TASK|dict(action=dict(kind='search',query=q))))

    def test_no_login_secrets_or_cross_domain_return(self):
        web.validate(LOGIN)
        for change in [dict(password='hidden'),dict(username='unapproved'),dict(return_url=URL),
                       dict(return_url='https://other.org/ok'),dict(marker='@secret')]:
            with self.assertRaises(ValueError):web.validate(LOGIN|change)

    def test_auth_accepts_only_exact_nonpersonal_flags(self):
        data=dict(login_seen=True,return_confirmed=True,credential_input=False,user_tab_open=True)
        self.assertEqual(web.check(data,LOGIN),data)
        for change in [dict(login_seen=False),dict(credential_input=True),dict(secret='x'),dict(return_confirmed=1)]:
            with self.assertRaises(ValueError):web.check(data|change,LOGIN)

    def test_old_worker_has_no_action_permission(self):
        with self.assertRaisesRegex(ValueError,'WEB_EXTENSION_23_REQUIRED'):
            link.Exchange(CONFIG|dict(interactive_web=False),explore(TASK))

    def test_bad_status_or_tab_results_never_mark_a_success(self):
        for bad in [dict(sent=True),dict(effect='state_changed'),dict(url=URL+'other'),
                    dict(pixels=[dict(index=1,problem='IMAGE_LIMIT')]),dict(credentials='secret')]:
            with self.assertRaises(ValueError):web.check_scene(scene(**bad),TASK)

    def test_png_dimension_and_corruption_guards(self):
        stream=io.BytesIO()
        Image.new('RGB',(22,10),'green').save(stream,format='PNG')
        item=dict(index=1,png=base64.b64encode(stream.getvalue()).decode(),width=22,height=10)
        web.check_pixels(item)
        for change in [dict(width=2),dict(height=1200),dict(png='bad!')]:
            with self.assertRaises(ValueError):web.check_pixels(item|change)

    def test_only_requested_images_are_emitted_in_order(self):
        stream=io.BytesIO()
        image=Image.new('RGB',(22,10),'blue')
        image.paste('red',(0,1,12,9))
        image.save(stream,format='PNG')
        item=dict(index=2,png=base64.b64encode(stream.getvalue()).decode(),width=22,height=10)
        req=explore(TASK|dict(images=[2,1]))
        def result(exchange,*args):
            exchange.endpoint='dummy'
            exchange.start(dict(challenge='1'*48))
            obj=dict(scenes=[scene(pixels=[item,dict(index=1,problem='CROSS_ORIGIN_IMAGE')])])
            body=encode(obj).decode()
            exchange.finish(dict(body=body,mac=exchange.mac('response',body)))
            return exchange.result
        with patch('chrome_link.home',return_value=None),patch('chrome_link.load_config',return_value=CONFIG), \
             patch('chrome_link._exchange',side_effect=result):
            out=rpc.Session().call('chrome_explore',dict(tasks=req['tasks']))
        self.assertEqual(out['preview_ids'],['page1.image2'])
        self.assertNotIn('png',out['scenes'][0]['pixels'][0])
        self.assertEqual(out['status'],'review')
        self.assertFalse(out['automatic_retry'])

    def test_tool_discovery_advertises_no_credential_field(self):
        byname={t['name']:t for t in rpc.TOOLS}
        self.assertEqual(set(byname['chrome_login']['inputSchema']['properties']),{'url','return_url','marker','timing'})
        self.assertTrue(rpc.capabilities()['chrome_explore']['login']=='user_handoff')
        self.assertFalse(rpc.capabilities()['chrome_explore']['credentials'])
