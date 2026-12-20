import copy,json,tempfile,wave,unittest
from pathlib import Path
from approved_patch_validation import validate,digest
class PatchTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  def save(n,d):
   p=self.root/n;p.write_text(json.dumps(d));return self.ref(p)
  self.save=save
  for n,t in [('old.txt','第六段'),('new.txt','第三段')]: (self.root/n).write_text(t)
  self.base=self.wav('base.wav',bytes(200));self.clip=self.wav('clip.wav',b'\x01\x00'*20);self.master=self.wav('master.wav',bytes(80)+b'\x01\x00'*20+bytes(80))
  capture={'messages':[{'message_id':'c','role':'user','text':'第六段改为第三段'},{'message_id':'s','role':'assistant','text':str(self.clip),'timestamp':'2026-01-01T00:00:00Z'},{'message_id':'a','role':'user','text':'局部修订通过','timestamp':'2026-01-01T00:01:00Z'}]}
  self.a={'schema':'approved_local_patch_v1','assembled_master':self.ref(self.master),'canonical':self.ref(self.root/'new.txt'),'base_master':self.ref(self.base),'base_canonical':self.ref(self.root/'old.txt'),'base_audition':save('base.json',{'status':'approved'}),'conversation_capture':save('capture.json',capture),'correction_authorization':{'message_id':'c','quote':'第六段改为第三段'},'text_changes':[{'old':'第六段','new':'第三段'}],'review_clip':self.ref(self.clip),'clip_presentation':{'message_id':'s'},'patch_approval':{'message_id':'a','quote':'局部修订通过'},'review_origin_sample':40}
  self.r={'full_speed_1x_audition':False,'complete_master_audition':False,'approval_basis':'approved_components_pcm_exact'}
 def tearDown(self):self.tmp.cleanup()
 def ref(self,p):return {'path':str(p),'sha256':digest(p)}
 def wav(self,n,b):
  p=self.root/n
  with wave.open(str(p),'wb') as f:f.setparams((1,2,100,0,'NONE',''));f.writeframes(b)
  return p
 def check(self):return validate(self.a,self.r,self.master,digest(self.root/'new.txt'),lambda *args:None)
 def test_valid(self):self.check()
 def test_outside_clip_change(self):
  self.wav('master.wav',b'\x01'+bytes(79)+b'\x01\x00'*20+bytes(80));self.a['assembled_master']=self.ref(self.master)
  with self.assertRaisesRegex(ValueError,'PCM differs'):self.check()
 def test_clip_change(self):
  self.wav('clip.wav',bytes(40));self.a['review_clip']=self.ref(self.clip)
  with self.assertRaisesRegex(ValueError,'PCM differs'):self.check()
 def test_fake_full_audition(self):
  self.r['complete_master_audition']=True
  with self.assertRaisesRegex(ValueError,'new full audition'):self.check()
 def test_extra_text(self):
  p=self.root/'new.txt';p.write_text('第三段多字');self.a['canonical']=self.ref(p)
  with self.assertRaisesRegex(ValueError,'unapproved edit'):self.check()
 def test_partial_quote_does_not_approve_patch(self):
  capture=json.loads((self.root/'capture.json').read_text())
  capture['messages'][-1]['text']='局部修订通过后再来确认'
  self.a['conversation_capture']=self.save('updated.json',capture)
  with self.assertRaisesRegex(ValueError,'explicit patch approval'):self.check()
 def test_no_approval(self):
  self.a['patch_approval']['message_id']='missing'
  with self.assertRaisesRegex(ValueError,'explicit patch approval'):self.check()
if __name__=='__main__':unittest.main()
