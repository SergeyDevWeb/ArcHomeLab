import io
import pathlib
import tempfile
import unittest
from unittest.mock import patch
from arclab import models as m
from arclab.benchmark import benchmark

class BenchmarkTests(unittest.TestCase):
 def test_repeats_lengths_cache_and_report(self):
  calls=[]
  def api(path,body=None,**kw):
   if path=='/props':return {'default_generation_settings':{'n_ctx':4096}}
   if path=='/tokenize':return {'tokens':[10,11,12]}
   calls.append(body)
   return {'timings':{'prompt_n':len(body['prompt']),'predicted_n':body['n_predict'],'prompt_per_second':100,'predicted_per_second':20}}
  with tempfile.TemporaryDirectory() as tmp,patch.object(m,'DATA',pathlib.Path(tmp)),patch.object(m,'inspect',return_value={}),patch.object(m,'status',return_value=('running','test','4096',True)),patch.object(m,'live_base',return_value='test'),patch.object(m,'api',side_effect=api),patch('sys.stdout',new_callable=io.StringIO):
   benchmark(m,[64,128],2,32)
   report=m.read(next((pathlib.Path(tmp)/'benchmarks').glob('*.json')))
  self.assertEqual([len(c['prompt']) for c in calls],[32,64,64,128,128])
  self.assertTrue(all(not c['cache_prompt'] and c['ignore_eos'] for c in calls))
  self.assertTrue(report['complete']);self.assertEqual(len(report['runs']),4)
 def test_reject_overflow_before_generation(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(m,'DATA',pathlib.Path(tmp)),patch.object(m,'inspect',return_value={}),patch.object(m,'status',return_value=('running','test','4096',True)),patch.object(m,'live_base',return_value='test'),patch.object(m,'api',return_value={'default_generation_settings':{'n_ctx':512}}) as api:
   with self.assertRaises(ValueError):benchmark(m,[512],1,32)
   self.assertEqual(api.call_count,1)
 def test_progress_fits_and_clears_narrow_terminal(self):
  stream=io.StringIO();stream.isatty=lambda:True
  with patch('sys.stdout',stream),patch.object(m.shutil,'get_terminal_size',return_value=__import__('os').terminal_size((40,24))):m.progress_line('x'*100)
  self.assertEqual(stream.getvalue(),'\r\x1b[2K'+'x'*39)

if __name__=='__main__':unittest.main()
