import copy,hashlib,tempfile,unittest
from pathlib import Path
from audit_semantic_receipts import audit

class EvidenceGateTest(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();p=Path(self.temp.name)/'frame';p.write_bytes(b'fixture pixels');self.image=p
  self.row={'segment_id':'A001','source_sha256':'a'*64,'source_in':1.,'source_out':3.,'start_frame':0,'end_frame':120,'semantic_unit_sha256':'b'*64,'review_status':'pass'}
  self.rec={**self.row,'reviewer_kind':'agent_visual_inspection','reviewer':'fixture','reviewed_at':'2026-10-18','relation':'direct','visible_facts':['visible object'],'editorial_reason':'object matches specific claim','claim_type':'concrete_event','observation_scope':'dense_temporal_sequence','evidence':[{'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'source_seconds':2.,'timestamp_basis':'decoder_pts','decoder_pts':2000}]}
 def tearDown(self):self.temp.cleanup()
 def result(self):return audit([self.row],[self.rec])['status']
 def test_complete_receipt(self):self.assertEqual(self.result(),'PASS')
 def test_pending_cannot_pass(self):self.row['review_status']='allocated_pending_exact_range_review';self.assertEqual(self.result(),'INCOMPLETE')
 def test_changed_claim_needs_review(self):self.row['semantic_unit_sha256']='newclaim';self.assertEqual(self.result(),'INCOMPLETE')
 def test_changed_range_needs_review(self):self.row['source_out']=2.5;self.assertEqual(self.result(),'INCOMPLETE')
 def test_bad_proof_hash(self):self.image.write_bytes(b'different pixels');self.assertEqual(self.result(),'INCOMPLETE')
 def test_single_image_not_event(self):self.rec['observation_scope']='center_frame';self.assertEqual(self.result(),'INCOMPLETE')
 def test_model_yes_is_not_review(self):self.rec['reviewer_kind']='local_vlm';self.assertEqual(self.result(),'INCOMPLETE')
 def test_proof_outside_range(self):self.rec['evidence'][0]['source_seconds']=3.;self.assertEqual(self.result(),'INCOMPLETE')
 def test_duplicate_receipt(self):self.assertEqual(audit([self.row],[self.rec,self.rec])['status'],'INCOMPLETE')
 def test_empty_cannot_pass(self):self.assertEqual(audit([],[])['status'],'INCOMPLETE')
 def test_source_changed(self):self.row['source_path']=str(self.image);self.assertEqual(audit([self.row],[self.rec],True)['status'],'INCOMPLETE')

 def test_requested_time_rejected(self):self.rec['evidence'][0].pop('timestamp_basis');self.assertEqual(self.result(),'INCOMPLETE')
 def test_invalid_claim_hash(self):self.row['semantic_unit_sha256']='x';self.rec['semantic_unit_sha256']='x';self.assertEqual(self.result(),'INCOMPLETE')

if __name__=='__main__':unittest.main()
