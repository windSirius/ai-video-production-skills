import copy,json,tempfile,unittest
from pathlib import Path
from verified_fact_cache import put,get,digest_file
class CacheTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name);self.img=self.base/'proof.jpg';self.img.write_bytes(b'fixture')
  self.row={'source_sha256':'a'*64,'source_in':1.,'source_out':2.,'observation_scope':'sampled_frames','view_config':{'width':448},'review_status':'verified','reviewer_kind':'agent_visual_inspection','reviewer':'test','reviewed_at':'2026-10-18','facts':['one visible person'],'evidence':[{'path':str(self.img),'source_seconds':1.5,'timestamp_basis':'decoder_pts','decoder_pts':1500,'sha256':digest_file(self.img)}]};self.folder=self.base/'cache';self.key=put(self.folder,self.row)
 def tearDown(self):self.tmp.cleanup()
 def lookup(self,**kwargs):
  r={**self.row,**kwargs};return get(self.folder,*(r[k] for k in ['source_sha256','source_in','source_out','observation_scope','view_config']))
 def test_hit_does_not_approve_new_use(self):self.assertTrue(self.lookup()['current_use_requires_semantic_review'])
 def test_changed_source(self):self.assertEqual(self.lookup(source_sha256='other')['status'],'MISS')
 def test_changed_range(self):self.assertEqual(self.lookup(source_out=3.)['status'],'MISS')
 def test_changed_crop(self):self.assertEqual(self.lookup(view_config={'width':448,'crop':'face'})['status'],'MISS')
 def test_upgrading_scope_forbidden(self):self.assertEqual(self.lookup(observation_scope='continuous_clip')['status'],'MISS')
 def test_missing_proof(self):self.img.unlink();self.assertEqual(self.lookup()['status'],'INVALID')
 def test_changed_proof(self):self.img.write_bytes(b'changed');self.assertEqual(self.lookup()['status'],'INVALID')
 def test_model_proposal_rejected(self):
  with self.assertRaises(ValueError):put(self.folder,{**self.row,'reviewer_kind':'vlm'})
 def test_tampered_record(self):
  p=self.folder/(self.key+'.json');r=json.loads(p.read_text());r['source_sha256']='forged';p.write_text(json.dumps(r));self.assertEqual(self.lookup()['status'],'INVALID')
 def test_requested_time_not_proof(self):
  row=copy.deepcopy(self.row);row['evidence'][0].pop('timestamp_basis')
  with self.assertRaises(ValueError):put(self.folder,row)
 def test_invalid_source_hash(self):
  with self.assertRaises(ValueError):put(self.folder,{**self.row,'source_sha256':'not-a-hash'})
 def test_invalid_interval(self):
  with self.assertRaises(ValueError):put(self.folder,{**self.row,'source_out':0})
 def test_nan_interval(self):
  with self.assertRaises(ValueError):put(self.folder,{**self.row,'source_out':float('nan')})
if __name__=='__main__':unittest.main()
