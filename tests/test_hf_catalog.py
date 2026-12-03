import pathlib
import tempfile
import unittest
from unittest.mock import patch
from arclab import models as m
from arclab import hf_catalog as hf

class CatalogTests(unittest.TestCase):
 def test_sources(self):
  expected=('owner/repo','main','folder/model.Q4_K_M.gguf')
  for source in ['https://huggingface.co/owner/repo/blob/main/folder/model.Q4_K_M.gguf?download=true','hf://owner/repo/folder/model.Q4_K_M.gguf','hf download hf://owner/repo/folder/model.Q4_K_M.gguf']:
   self.assertEqual(hf.parse_source(source),expected)
  self.assertEqual(hf.parse_source('owner/repo'),('owner/repo','main',None))
  self.assertEqual(hf.parse_source('https://huggingface.co/owner/repo/blob/dev/file.gguf'),('owner/repo','dev','file.gguf'))
 def test_invalid_sources_and_files(self):
  for source in ['https://evil.test/owner/repo','hf://owner/repo/../../a.gguf','https://huggingface.co/owner/repo/resolve/main/%2Ftmp/a.gguf']:
   with self.assertRaises(ValueError):hf.parse_source(source)
  for file in ['model-00001-of-00003.gguf','mmproj-F16.gguf','../x.gguf','/tmp/x.gguf','weights.safetensors']:
   self.assertFalse(hf.supported_file(file))
 def test_persistence_worker_lookup_metadata_and_duplicate(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(m,'DATA',pathlib.Path(tmp)):
   file={'rfilename':'sub/model.Q4_K_M.gguf','size':12345,'lfs':{'sha256':'a'*64}}
   item,created=hf.register(m,'owner/repo',{'sha':'b'*40},file)
   self.assertTrue(created);self.assertEqual(m.entry(item['id']),item)
   self.assertEqual(m.metadata(item)['size'],12345)
   self.assertIn('/resolve/'+'b'*40+'/sub/',m.metadata(item)['url'])
   self.assertEqual(hf.register(m,'owner/repo',{'sha':'b'*40},file),(item,False))
   self.assertEqual(len(hf.custom(m)),1)
 def test_bad_metadata_does_not_save(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(m,'DATA',pathlib.Path(tmp)):
   with self.assertRaises(ValueError):hf.register(m,'owner/repo',{'sha':'b'*40},{'rfilename':'file.gguf','size':123})
   self.assertFalse((m.DATA/'custom-models.json').exists())
 def test_corrupt_catalog_not_overwritten(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(m,'DATA',pathlib.Path(tmp)):
   (m.DATA/'custom-models.json').write_text('bad json')
   with self.assertRaises(ValueError):hf.custom(m)
   self.assertEqual((m.DATA/'custom-models.json').read_text(),'bad json')

if __name__=='__main__':unittest.main()
