import asyncio
import json
import pathlib
import struct
import tempfile
import unittest
import urllib.error
from unittest.mock import patch, AsyncMock
from arclab import models as manager
from arclab import model_metadata as meta
from arclab import terminal_data as views
from arclab import hf_catalog as hf
from arclab.models_tui import ModelTerminal, Actions, Document
from textual.widgets import DataTable, Input


def gguf(path, metadata=None, tensors=True):
    def string(value):
        raw=value.encode(); return struct.pack('<Q',len(raw))+raw
    pairs=[]
    for key,value in (metadata or {}).items():
        kind=8 if isinstance(value,str) else 4
        pairs.append(string(key)+struct.pack('<I',kind)+(string(value) if kind==8 else struct.pack('<I',value)))
    data=b'GGUF'+struct.pack('<IQQ',3,int(tensors),len(pairs))+b''.join(pairs)
    if tensors: data+=string('weight')+struct.pack('<IQQIQ',2,8,16,12,0)
    path.write_bytes(data+b'\0'*2048)
    return len(data)


class MetadataTests(unittest.TestCase):
    def test_header_metadata_and_no_tensor_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/'model.gguf'
            length=gguf(p,{'general.architecture':'qwen','general.name':'Example','qwen.context_length':65536,'qwen.expert_count':8,'qwen.expert_used_count':2})
            result=meta.read_gguf(p)
            self.assertEqual(result['header_bytes'],length)
            self.assertEqual(result['tensor_parameters'],128)
            self.assertEqual(result['tensor_types'],{'12':1})
            self.assertEqual(result['metadata']['qwen.context_length'],65536)
    def test_missing_metadata_and_bad_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/'model.gguf';gguf(p,{},False)
            self.assertEqual(meta.read_gguf(p)['metadata'],{})
            p.write_bytes(b'GGUF'+struct.pack('<IQQ',3,0,1))
            with self.assertRaises(ValueError):meta.read_gguf(p)
    def test_shards(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/'model-00001-of-00002.gguf';gguf(p)
            result=meta.local_metadata(p)
            self.assertEqual(len(result['missing_shards']),1);self.assertIsNone(result['tensor_parameters'])
            gguf(p.with_name('model-00002-of-00002.gguf'))
            self.assertEqual(meta.local_metadata(p)['tensor_parameters'],256)
    def test_quantization(self):
        for quant in ('UD-Q4_K_S','UD-Q5_K_M','IQ4_XS','IQ2_XXS','Q4_K_M','MXFP4','BF16'):
            self.assertEqual(meta.quantization('Qwen-27B-'+quant+'.gguf'),quant)
            self.assertEqual(meta.quantization('Qwen-'+quant+'-00001-of-00002.gguf'),quant)
        self.assertEqual(meta.quantization('unknown.gguf'),'UNKNOWN')
    def test_revision_identity(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(manager,'DATA',pathlib.Path(tmp)):
            file={'rfilename':'model-UD-Q4_K_S.gguf','size':123,'lfs':{'sha256':'a'*64}}
            a,_=hf.register(manager,'owner/repo',{'sha':'a'*40},file)
            b,created=hf.register(manager,'owner/repo',{'sha':'b'*40},file)
            self.assertTrue(created);self.assertNotEqual(a['id'],b['id']);self.assertEqual(a['quant'],'UD-Q4_K_S')
    def test_migrate_cache_preserve_settings_network_error(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(manager,'DATA',pathlib.Path(tmp)):
            model=manager.CATALOG[0];p=pathlib.Path(tmp)/'local.gguf';gguf(p,{'general.basename':'Family'})
            active=pathlib.Path(tmp)/'active.json';active.write_text('{"context": 12345, "cache": "q4_0"}')
            old=active.read_bytes()
            with patch.object(manager,'local',return_value=p),patch.object(hf,'fetch',side_effect=RuntimeError('offline')) as fetch:
                first=meta.refresh(manager,model)
                with patch.object(meta,'read_gguf',side_effect=AssertionError('cache miss')):second=meta.refresh(manager,model)
                fetch.assert_not_called();self.assertEqual(first['local'],second['local'])
                third=meta.refresh(manager,model,remote=True)
                self.assertEqual(third['remote_error'],'offline');self.assertEqual(third['local'],first['local'])
            self.assertEqual(active.read_bytes(),old);self.assertEqual(first['legacy'],model)
            self.assertEqual(meta.family(model,first),'Family')
    def test_hf_errors(self):
        for status in (401,403,404):
            with patch('urllib.request.urlopen',side_effect=urllib.error.HTTPError('url',status,'error',{},None)):
                with self.assertRaises(ValueError):hf.fetch('owner/repo','main')
    def test_group_filter_sort(self):
        rows=[dict(id=str(i),name='n',family=f,quantizer='owner',quantization='Q4',status='LOCAL' if i else 'REMOTE',path='p' if i else None,size=i) for i,f in enumerate(['B','A','B'])]
        self.assertEqual([r['id'] for r in views.ordered(rows)],['1','0','2'])
        self.assertEqual(len(views.ordered(rows,mode='LOCAL')),2)
        self.assertEqual(views.ordered(rows,sort='size')[0]['id'],'2')


class UITests(unittest.IsolatedAsyncioTestCase):
    async def test_resize_search_details_and_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(manager,'DATA',pathlib.Path(tmp)),patch.object(manager,'local',return_value=None),patch.object(manager,'inspect',side_effect=AssertionError('no service calls')):
            app=ModelTerminal(manager,poll=False)
            async with app.run_test(size=(180,45)) as pilot:
                await pilot.pause()
                self.assertEqual(app.query_one(DataTable).row_count,len(manager.CATALOG))
                self.assertTrue(app.query_one('#detail-scroll').display)
                await pilot.resize_terminal(80,24);await pilot.pause()
                self.assertFalse(app.query_one('#detail-scroll').display)
                self.assertLessEqual(app.query_one(DataTable).virtual_size.width,80)
                await pilot.press('/');await pilot.press('c','o','d','e','r');await pilot.pause()
                self.assertEqual(app.query_one(DataTable).row_count,2)
                await pilot.press('escape','i');await pilot.pause();self.assertIsInstance(app.screen,Document)
                await pilot.press('escape')
                with patch.object(app,'execute',new_callable=AsyncMock) as execute:
                    await pilot.press('s');await pilot.pause();self.assertIsInstance(app.screen,Actions)
                    await pilot.press('escape');await pilot.pause();execute.assert_not_called()
                    await pilot.press('s');await pilot.pause()
                    await pilot.click('#accept');await pilot.pause()
                    execute.assert_awaited_once_with(['stop'])
                await pilot.resize_terminal(50,18);await pilot.pause()
                self.assertLessEqual(app.query_one(DataTable).virtual_size.width,50)

if __name__=='__main__':unittest.main()
