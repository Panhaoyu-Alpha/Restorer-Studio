import json, unittest,threading
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,HTTPServer
from restorer import design
from restorer.service import AppState
from restorer.world_copy import VERSIONS

class Design(unittest.TestCase):
    def setUp(self):
        self.spec=dict(size=[17,13,15],version='26.4.1',face='south',style='wood',model='test',brief='山谷书屋')
    def test_roundtrip(self):
        app=AppState()
        for v in VERSIONS:
            req=dict(self.spec,op='example',version=v)
            res=design.request(app,req)
            self.assertGreater(res['walk'],5)
            self.assertFalse(res['checks'])
            info=design.request(app,dict(req,op='adopt',design=res['design']))
            self.assertEqual(info['declared_blocks'],res['count'])
            app.make_plan({})
            self.assertEqual(len(app.plan.blocks),res['count'])
    def test_guards(self):
        for row in (['box','command_block',0,0,0,1,1,1],['roof','stone',-1,0,0,3,3,3],['box','stone',0,0,0,17,0,0],['command','stone',0,0,0,1,1,1],['box','stone',False,0,0,1,1,1]):
            with self.assertRaises(ValueError):design.compile_design({'ops':[row]},self.spec)
        for url in ('http://example.com','http://127.0.0.1','https://u:p@example.com','https://example.com?key=abc','file:///etc/hosts'):
            with self.assertRaises(ValueError):design.generate(dict(self.spec,endpoint=url,key='dummy'))
    def test_http(self):
        results=[]
        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                obj=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                results.append((self.path,json.loads(obj['messages'][1]['content'])))
                self.send_response(200);self.end_headers()
                self.wfile.write(json.dumps({'choices':[{'message':{'content':json.dumps({'ops':[['disc','stone',0,0,0,6,0,7],['ring','stone',0,1,0,6,3,7]]})}}]}).encode())
        with HTTPServer(('127.0.0.1',0),Endpoint) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            try:
                spec=dict(self.spec,endpoint='http://127.0.0.1:%s/v1'%srv.server_port)
                preview=design.generate(spec)
                self.assertIn('checks',preview)
                design.generate(dict(spec,previous=preview['design']))
                self.assertEqual(results[0][0],'/v1/chat/completions')
                self.assertIn('previous',results[1][1])
            finally:srv.shutdown()
    def test_key(self):
        class Fake:
            def open(self,request,**kw):
                self.auth=request.headers['Authorization']
                self.body=request.data
                raise OSError('fake-secret')
        f=Fake()
        with patch('urllib.request.build_opener',return_value=f),self.assertRaises(ValueError) as e:
            design.generate(dict(self.spec,endpoint='https://example.org/v1',key='fake-secret'))
        self.assertNotIn('fake-secret',str(e.exception))
        self.assertNotIn(b'fake-secret',f.body)
        self.assertEqual(f.auth,'Bearer fake-secret')
