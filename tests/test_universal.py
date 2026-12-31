"""Universal regression coverage. All endpoints and account prompts are synthetic."""
import contextlib
import io
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from restorer import design,via_helper
from restorer.build_versions import BUNDLED
from restorer.catalog import Catalog
from restorer.deploy import Site
from restorer.packet_ids import CUBES,TABLE,HAS_SESSION
from restorer.service import AppState
from tests.test_player import single

class Universal(unittest.TestCase):
    def test_models(self):
        endpoint='https://models.example/v1/chat/completions/'
        class Fixture:
            def open(self,request,timeout):
                self.request=request
                return io.BytesIO(json.dumps({'data':[{'id':'B'},{'id':'a'},{'id':'a'},None,{'id':'bad\nname'}]}).encode())
        f=Fixture()
        with patch('urllib.request.build_opener',return_value=f):
            data=design.request(None,dict(op='models',endpoint=endpoint,key='dummy'))
        self.assertEqual(data['models'],['a','B'])
        self.assertEqual(f.request.get_method(),'GET')
        self.assertEqual(f.request.full_url,'https://models.example/v1/models')
        self.assertEqual(f.request.headers['Authorization'],'Bearer dummy')
        self.assertIsNone(f.request.data)

    def test_models_guards(self):
        for url in ('https://user@host/','https://host/?key=X','http://localhost:1/v1','http://host/v1','file:///tmp'):
            with self.subTest(url=url),self.assertRaises(ValueError):
                design.models(dict(endpoint=url,key='dummy'))
        with patch('urllib.request.build_opener') as builder:
            builder.return_value.open.side_effect=OSError('dummy-secret')
            with self.assertRaises(ValueError) as ex:
                design.models(dict(endpoint='https://models.example/v1',key='dummy-secret'))
            self.assertNotIn('dummy-secret',str(ex.exception))

    def test_companion_routes(self):
        def watch(url,code):
            prompt='[Console-Handler/INFO] '
            raw=(prompt+'Please open your browser and visit '+url+' and login with your Microsoft account.\n'
                 +prompt+'If the code is not inserted automatically, please enter the code: '+code+'.\n').encode()
            events={}
            via_helper.watch(SimpleNamespace(stdout=io.BytesIO(raw)),events)
            return events
        self.assertEqual(watch('https://www.microsoft.com/link?otc=EXAMPLE1','EXAMPLE1'),dict(code='EXAMPLE1',route='link'))
        self.assertEqual(watch('https://microsoft.com/devicelogin?otc=EXAMPLE1','EXAMPLE1')['route'],'device')
        for link in ('https://www.microsoft.com/link?otc=EXAMPLE2','https://microsoft.com.evil.invalid/link',
                     'https://login.live.com/oauth20_remoteconnect.srf?next=x','https://microsoft.com@host/link'):
            result=watch(link,'EXAMPLE1')
            self.assertTrue(result['failed'])
            self.assertNotIn('code',result)

    def test_renew_only_while_waiting(self):
        app=AppState()
        app.load_bytes(single(),'a.litematic')
        app.make_plan({})
        site=Site(app)
        self.addCleanup(site.tmp.cleanup)
        calls=[]
        @contextlib.contextmanager
        def session(host,game,version,name,report,profile):
            self.assertEqual(profile, bytearray())
            code='EXAMPLE'+str(len(calls)+1)
            calls.append(code)
            for i in range(500):
                report('waiting',code,'link')
                time.sleep(.005)
            raise AssertionError('test login timed out')
            yield
        def wait(condition):
            for _ in range(300):
                data=site.request({'op':'status'})
                if condition(data):return data
                time.sleep(.005)
            self.fail('timeout')
        with patch.object(via_helper,'session',session):
            preview=site.request(dict(op='preview',mode='player',identity='via',name='Builder',host='localhost',game=25565,
                plan=app.plan_id,dim='overworld',method='commands',center=[0,64,0],turn=0,version='26.4.1'))
            job=preview['key']
            site.request(dict(op='start',confirm=True,key=job))
            first=wait(lambda x:x.get('device')=='EXAMPLE1')
            self.assertTrue(first['renewable'] and first['remaining']>0)
            with self.assertRaises(ValueError):site.request(dict(op='renew',job='wrong',device='EXAMPLE1'))
            site.request(dict(op='renew',job=job,device='EXAMPLE1'))
            wait(lambda x:x.get('device')=='EXAMPLE2')
            with self.assertRaises(ValueError):site.request(dict(op='renew',job=job,device='EXAMPLE1'))
            site.request(dict(op='cancel',job=job))
            end=wait(lambda x:x.get('state')=='cancelled')
            self.assertFalse(end.get('device'))
            self.assertEqual(calls,['EXAMPLE1','EXAMPLE2'])

    def test_snapshot_sets(self):
        self.assertEqual(set(BUNDLED),set(TABLE))
        self.assertEqual(set(BUNDLED),set(CUBES))
        self.assertNotIn('26.2-snapshot-8',HAS_SESSION)
        self.assertIn('26.2-pre-1',HAS_SESSION)
        self.assertNotIn('apply_options',TABLE['26.4-snapshot-4']['LC'])
        self.assertIn('apply_options',TABLE['26.4-snapshot-5']['LC'])
        self.assertTrue(all(x['player'] for x in Catalog().view()['versions']))

    def test_palette_and_version(self):
        app=AppState()
        req=dict(size=[3,3,3],style='wood',face='south',version='26.4-snapshot-7',op='adopt',
                 design={'ops':[['box','polished_calcite_bricks',0,0,0,0,0,0]]})
        self.assertEqual(design.request(app,req)['data_version'],5127)
        with self.assertRaises(ValueError):design.request(app,dict(req,version='26.1'))
        app.catalog=Catalog()
        app.catalog.rows['27.1-snapshot-1']=('2027-01-01T00:00:00+00:00','snapshot',5300,1073742200)
        with patch('restorer.catalog.fetch',return_value=['stone','glass','oak_planks','example_bricks','command_block','infested_stone_bricks']):
            app.catalog.sync_materials('27.1-snapshot-1')
        req['version']='27.1-snapshot-1'
        req['design']['ops'][0][1]='example_bricks'
        self.assertEqual(design.request(app,req)['data_version'],5300)
        self.assertNotIn('command_block',design.palette(req['version'],app.catalog))
        self.assertNotIn('infested_stone_bricks',design.palette(req['version'],app.catalog))
        self.assertFalse(app.catalog.view()['versions'][0]['player'])

    def test_player_snapshot_login_paths(self):
        app=AppState()
        app.load_bytes(single(),'sample.litematic')
        app.make_plan({})
        site=Site(app)
        self.addCleanup(site.tmp.cleanup)
        req=dict(op='preview',mode='player',name='Builder',host='127.0.0.1',game=25565,
                 plan=app.plan_id,dim='overworld',method='commands',center=[0,64,0],turn=0,
                 authorized=True)
        for version in ('26.4-snapshot-10','26w14a','26.3-pre-1','26.4.1-rc-4'):
            with self.subTest(version=version):
                req['version']=version
                for who in ('via','mcc'):
                    with self.assertRaisesRegex(ValueError,'快照版'):
                        site.request(dict(req,identity=who))
                with patch.object(site.account,'require',return_value=SimpleNamespace(name='Builder',session='mock')):
                    for who in ('microsoft','local'):
                        self.assertTrue(site.request(dict(req,identity=who))['key'])
