import importlib.util, pathlib, tempfile, unittest, json
from unittest.mock import patch
from arclab import models as m
class ManagerTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name);self.patches=[patch.object(m,'HOME',self.root),patch.object(m,'MODELS',self.root/'models'),patch.object(m,'DATA',self.root/'state')]
  for p in self.patches:p.start()
 def tearDown(self):
  for p in self.patches:p.stop()
  self.tmp.cleanup()
 def test_partial_is_not_installed(self):
  item=m.CATALOG[0];p=m.target(item);p.parent.mkdir(parents=True);p.with_suffix('.gguf.part').write_bytes(b'GGUF'+b'x'*2000)
  self.assertIsNone(m.local(item));p.write_bytes(b'HTML'+b'x'*2000);self.assertIsNone(m.local(item));p.write_bytes(b'GGUF'+b'x'*2000);self.assertEqual(m.local(item),p)
 def test_interrupted_download_is_paused(self):
  item=m.CATALOG[0];m.save(m.taskfile(item),{'phase':'download','pid':99999999,'bytes':100});self.assertEqual(m.download_state(item)['phase'],'paused')
 def test_default_compose_uses_loopback(self):
  service=m.initial_compose()['services']['arclab-server']
  self.assertEqual(service['ports'][0]['host_ip'],'127.0.0.1')
  self.assertEqual(service['cap_drop'],['ALL'])

 def test_vulkan_does_not_inspect_sycl_image(self):
  from types import SimpleNamespace
  from arclab.backends import BACKENDS
  from arclab.engine import SYCL_IMAGE, VULKAN_IMAGE
  output=unittest.mock.Mock(return_value=VULKAN_IMAGE)
  manager=SimpleNamespace(DATA=self.root,read=m.read,output=output,api_model_name=m.api_model_name)
  service=m.initial_compose()['services']['arclab-server']
  item=m.CATALOG[0]
  BACKENDS['vulkan'].configure(manager,service,item,m.target(item),131072,'q8_0')
  output.assert_called_once()
  self.assertIn(VULKAN_IMAGE,output.call_args.args[0])
  self.assertEqual(service['image'],VULKAN_IMAGE)
  self.assertEqual(service['labels']['arclab.llama-image'],SYCL_IMAGE)
  self.assertIn('131072',service['command'])

 def test_context_above_128k_fails_before_docker(self):
  with patch.object(m,'inspect') as inspect:
   with self.assertRaisesRegex(ValueError,'131072'):
    m.launch(m.CATALOG[0],131073)
   inspect.assert_not_called()

 def test_switch_rolls_back_without_publishing_failed_model(self):
  item=m.CATALOG[0];p=m.target(item);p.parent.mkdir(parents=True);p.write_bytes(b'GGUF'+b'x'*2000)
  compose=self.root/'compose.json';old=m.initial_compose();m.save(compose,old)
  render_node=self.root/'renderD128';render_node.touch()
  with patch('arclab.gpu_monitor.b60_render_node',return_value=str(render_node)),patch.object(m,'COMPOSE',compose),patch.object(m,'inspect',return_value={}),patch.object(m,'output',return_value='example/image@sha256:test'),patch.object(m,'run'),patch.object(m,'wait_ready',side_effect=RuntimeError('OOM')):
   with self.assertRaisesRegex(RuntimeError,'OOM'):m.launch(item)
   self.assertEqual(m.read(compose),old)
   self.assertFalse((m.DATA/'active.json').exists())

 def test_download_verified_and_bad_checksum_rejected(self):
  import http.server, threading, hashlib
  payload=b'GGUF'+b'model-test'*10000
  class Handler(http.server.BaseHTTPRequestHandler):
   def do_GET(self):
    self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
   def log_message(self,*args):pass
  server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:
   md={'url':'http://127.0.0.1:'+str(server.server_port)+'/model','size':len(payload),'sha256':hashlib.sha256(payload).hexdigest()}
   with patch.object(m,'metadata',return_value=md):m.worker(m.CATALOG[0]['id'])
   self.assertEqual(m.download_state(m.CATALOG[0])['phase'],'complete')
   self.assertEqual(m.local(m.CATALOG[0]).read_bytes(),payload)
   md['sha256']='0'*64
   with patch.object(m,'metadata',return_value=md):m.worker(m.CATALOG[1]['id'])
   self.assertEqual(m.download_state(m.CATALOG[1])['phase'],'error');self.assertIsNone(m.local(m.CATALOG[1]))
  finally:server.shutdown();server.server_close()
class TelemetryTests(unittest.TestCase):
 def test_idle_and_reset(self):
  from arclab import gpu_monitor as g
  self.assertEqual(g.activity({'time':0,'idle':100},{'time':1,'idle':1100}),0)
  self.assertEqual(g.activity({'time':0,'idle':100},{'time':1,'idle':100}),100)
  self.assertIsNone(g.activity({'time':0,'idle':100},{'time':1,'idle':50}))
  self.assertIsNone(g.activity({'time':0,'idle':None},{'time':1,'idle':50}))
if __name__=='__main__':unittest.main()
