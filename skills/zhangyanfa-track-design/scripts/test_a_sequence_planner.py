import unittest,copy,tempfile,hashlib
from pathlib import Path
from a_sequence_planner import plan,validate,eligible

def shot(tag='person',a=0,b=10,family='f',sha='a'):
 return dict(source_sha256=sha,physical_family=family,safe_in=a,safe_out=b,source_status='verified',rights='cleared',boundary_reviewed=True,watermark_status='reviewed_clear',facts=[dict(tag=tag,status='verified',basis='visual_inspection',visible_in=a,visible_out=b,observation_scope='continuous_clip')])
def unit(id='u',start=0,end=60,cs=None):
 return dict(id=id,start_frame=start,end_frame=end,candidate_ids=cs or ['s'],requirements=[dict(tag='person',coverage='throughout')],claim_kind='visible_state',relation='direct')
def req():return dict(schema='a_sequence_request_v1',fps=60,candidate_budget=3,units=[unit()],shots={'s':shot()})
class PlannerTests(unittest.TestCase):
 def test_empty_requirement_rejected(self):
  r=req();r['units'][0]['requirements']=[]
  with self.assertRaises(ValueError):plan(r)
 def test_invalid_beam_rejected(self):
  r=req();r['beam_width']=0
  with self.assertRaises(ValueError):plan(r)
 def test_short_source(self):
  r=req();r['shots']['s']['safe_out']=.5;r['shots']['s']['facts'][0]['visible_out']=.5
  self.assertEqual(plan(r)['resolved_units'],0)
 def test_missing_object(self):
  r=req();r['units'][0]['requirements'].append(dict(tag='weapon'));self.assertEqual(plan(r)['resolved_units'],0)
 def test_unknown_not_no(self):
  r=req();r['shots']['s']['facts'][0]['status']='unknown';self.assertEqual(plan(r)['resolved_units'],0)
 def test_ocr_not_identity(self):
  r=req();r['shots']['s']['facts'][0]['basis']='ocr';self.assertEqual(plan(r)['resolved_units'],0)
 def test_range_invalid(self):
  r=req();r['shots']['s']['facts'][0]['visible_out']=11
  with self.assertRaises(ValueError):plan(r)
 def test_temporal_anchor(self):
  r=req();u=r['units'][0];u['end_frame']=180;u['anchor']={'offset_seconds':1,'tolerance_seconds':0};u['requirements'][0]['coverage']='anchor'
  f=r['shots']['s']['facts'][0];f['visible_in']=5;f['visible_out']=5.1
  x=plan(r)['selection'][0];self.assertAlmostEqual(x['source_in'],4);self.assertAlmostEqual(x['source_out'],7)
 def test_anchor_impossible(self):
  r=req();u=r['units'][0];u['anchor']={'offset_seconds':.9};u['requirements'][0]['coverage']='anchor';r['shots']['s']['facts'][0]['visible_out']=.1
  self.assertEqual(plan(r)['resolved_units'],0)
 def test_motion_center_frame(self):
  r=req();r['units'][0]['requirements'][0]['coverage']='event_complete';r['shots']['s']['facts'][0]['observation_scope']='center_frame'
  self.assertEqual(plan(r)['resolved_units'],0)
 def test_clock_no_silent_retime(self):
  r=req();r['units'][0].update(playback_rate=.5,literal_clock=True,retime_authorization='test')
  self.assertIn('literal_clock_must_not_retime',plan(r)['rejections']['u']['s'])
 def test_no_retime_permission(self):
  r=req();r['units'][0]['playback_rate']=.75;self.assertEqual(plan(r)['resolved_units'],0)
 def test_hypothesis(self):
  r=req();r['units'][0]['claim_kind']='hypothesis';self.assertEqual(plan(r)['resolved_units'],0)
 def test_unknown_boundary(self):
  r=req();r['shots']['s']['boundary_reviewed']=False;self.assertEqual(plan(r)['resolved_units'],0)
 def test_watermark_unknown(self):
  r=req();r['shots']['s']['watermark_status']='unknown';self.assertEqual(plan(r)['resolved_units'],0)
 def test_sequence_reserves_unique(self):
  r=req();r['shots']['alternative']=shot(family='g',sha='b');r['units']=[unit('flex',0,60,['s','alternative']),unit('hard',60,120,['s'])]
  local=plan(r,'local');joint=plan(r)
  self.assertTrue(local['sequence_violations']);self.assertEqual([x['candidate_id'] for x in joint['selection']],['alternative','s']);self.assertFalse(joint['sequence_violations'])
 def test_relabel_not_new_shot(self):
  r=req();r['shots']['copy']=shot(family='fake_new');r['units']=[unit('one',0,60),unit('two',60,120,['copy'])]
  self.assertEqual(plan(r)['resolved_units'],1)
 def test_disjoint_same_family(self):
  r=req();r['shots']['copy']=shot(a=5,b=10);r['units']=[unit('one',0,60),unit('two',60,120,['copy'])];self.assertEqual(plan(r)['resolved_units'],1)
 def test_callback_requires_budget(self):
  r=req();r['units']=[unit('one',0,60),unit('two',60,120)];r['units'][1]['callback_authorization']='user';self.assertEqual(plan(r)['resolved_units'],1)
  r['max_callbacks']=1;self.assertEqual(plan(r)['resolved_units'],2)
 def test_contiguous_window_choice(self):
  r=req();r['units']=[unit('one',0,60),unit('two',60,120)];r['units'][1]['continuity_authorization']='experiment'
  x=plan(r);self.assertEqual(x['resolved_units'],2);self.assertAlmostEqual(x['selection'][1]['source_in'],1)
 def test_forward_event_no_reverse(self):
  r=req();r['shots']['late']=shot(a=5,b=8,family='later');r['shots']['s']['event_id']='e';r['shots']['late']['event_id']='e';r['units']=[unit('one',0,60,['late']),unit('two',60,120)];r['units'][1]['chronology']='forward'
  self.assertEqual(plan(r)['resolved_units'],1)
 def test_modified_proof(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'proof';p.write_text('old');r=req();r['shots']['s']['evidence']=[dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest())];p.write_text('new')
   self.assertEqual(plan(r,verify_evidence=True)['resolved_units'],0)
 def test_bad_output_clock(self):
  r=req();r['units'][0]['end_frame']=float('nan')
  with self.assertRaises(ValueError):plan(r)
 def test_fixed_budget(self):
  r=req();r['units'][0]['candidate_ids']=['s']*4
  with self.assertRaises(ValueError):plan(r)
 def test_unknown_routes_to_review(self):
  r=req();r['shots']['s']['facts']=[];x=plan(r);self.assertEqual(x['review_queue'][0]['candidate_id'],'s')
 def test_absence_is_not_unknown(self):
  r=req();r['shots']['s']['facts'][0]['present']=False;x=plan(r);self.assertEqual(x['resolved_units'],0);self.assertFalse(x['review_queue'])
 def test_short_candidate_skips_proof_io(self):
  r=req();r['units'][0]['end_frame']=1200;r['shots']['s']['evidence']=[{'path':'/nonexistent/proof','sha256':'wrong'}];x=plan(r,verify_evidence=True);self.assertEqual(x['evidence_files_hashed'],0)
 def test_never_approval(self):
  x=plan(req());self.assertFalse(x['production_approval']);self.assertFalse(x['user_approval'])
if __name__=='__main__':unittest.main(verbosity=2)
