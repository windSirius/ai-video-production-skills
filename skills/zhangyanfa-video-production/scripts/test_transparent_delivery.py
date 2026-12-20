"""A tiny in-memory alpha pattern exercises the opt-in MOV delivery contract."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from production_contracts import check_split_delivery, digest


@unittest.skipUnless(shutil.which('ffprobe') and shutil.which('ffmpeg'), 'MOV tests need FFmpeg')
class TransparentDeliveryTest(unittest.TestCase):
    def ref(self, path):
        return {'path':path.name, 'sha256':digest(path)}

    def make(self, name, value):
        path = self.root/name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return self.ref(path)

    def movie(self, opaque=False, sound=False, frames=4):
        # QTRLE supports ARGB on both Linux and macOS without platform codecs.
        clear = bytes((255 if opaque else 0, 0, 0, 0))
        frame = clear * 496 + bytes((255, 255, 255, 255)) * 16 + clear * 512
        path = self.root/'captions.mov'
        audio = ['-f','lavfi','-i','anullsrc=sample_rate=8000:channel_layout=mono:d=1','-c:a','pcm_s16le'] if sound else []
        subprocess.run(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','argb','-s','32x32',
                        '-r','4','-i','pipe:0',*audio,'-c:v','qtrle','-pix_fmt','argb',str(path)],
                       input=frame*frames, check=True)
        return self.ref(path)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = {'active_tracks':['A','B','BGM'], 'width':32,'height':32,'fps':4,
                     'target_frame_count':4,'deliver_transparent_subtitles':True}
        self.assets = {role:self.make(role+'.dat', role)
                       for role in ('a_master','b_master','narration','render_qa','bgm_master')}
        self.assets['subtitle'] = self.make('final.srt',
            '1\n00:00:00,000 --> 00:00:00,250\n甲\n\n2\n00:00:00,250 --> 00:00:01,000\n乙\n')
        self.assets['timing_contract'] = self.make('timing.json',{
            'final_srt_sha256':self.assets['subtitle']['sha256'], 'frame_rounding_policy':'nearest',
            'total_frames':4, 'cue_count':2})
        self.style = {'srt_sha256':self.assets['subtitle']['sha256'],
                      'timing_contract_sha256':self.assets['timing_contract']['sha256'],
                      'cues':[{'text':'甲','start_frame':0,'end_frame':1,'layout':'center_single_line'},
                              {'text':'乙','start_frame':1,'end_frame':4,'layout':'bottom'}]}
        self.items = dict(self.assets)
        self.items['subtitle'] = {**self.items['subtitle'], 'meta':{'cue_count':2}}
        self.assets['subtitle_video'] = self.movie()
        self.assets['subtitle_style'] = self.make('emphasis.json',self.style)
        self.review = {'checked_cues':2,'no_audio_pass':True,'alpha_pass':True,'outline_pass':True}

    def check(self):
        bundle = self.make('delivery.json', {'schema':'independent_delivery_v2','status':'ready',
            **self.spec, 'assets':self.assets, 'a_subtitle_baked':False, 'a_audio_baked':False,
            'a_auxiliary_overlays_baked':False})
        self.items['split_delivery'] = bundle
        bindings = {k:self.assets[k] for k in ('subtitle_video','subtitle_style','subtitle','timing_contract')
                    if k in self.assets}
        self.items['split_delivery_qa'] = self.make('qa.json',{'status':'PASS','delivery':bundle,
            'audio_tail_pass':True,'asset_clock_pass':True,
            'transparent_subtitles':{'bindings':bindings,**self.review}})
        return check_split_delivery(self.root, {'delivery_spec':self.spec}, self.items)

    def test_optional_without_c_and_compatible_with_separate_legacy_c(self):
        self.assertEqual(self.check(), [])
        self.spec['active_tracks'].append('C')
        self.assertTrue(self.check())
        self.items['c_master'] = self.assets['c_master'] = self.make('legacy-c.dat','legacy C')
        self.assertEqual(self.check(), [])
        self.items['c_master'] = self.assets['c_master'] = self.assets['subtitle_video']
        self.assertIn('substitute',str(self.check()))
        del self.assets['subtitle_video']
        self.assertIn('subtitle_video',str(self.check()))
        del self.spec['deliver_transparent_subtitles']
        del self.assets['subtitle_style']
        self.assertEqual(self.check(), [])

    def test_stale_asset_hashes_and_wrong_caption_clock(self):
        for key, bad in (('srt_sha256','mismatch'),('timing_contract_sha256','mismatch'),
                         ('cues',self.style['cues'][:1])):
            self.assets['subtitle_style'] = self.make('emphasis.json',{**self.style,key:bad})
            self.assertTrue(self.check())
        self.style['cues'][0]['end_frame'] = 2
        self.assets['subtitle_style'] = self.make('emphasis.json',self.style)
        self.assertIn('cue 1',str(self.check()))
        self.style['cues'][0].update(end_frame=1, text='丙')
        self.assets['subtitle_style'] = self.make('emphasis.json',self.style)
        self.assertIn('cue 1',str(self.check()))
        (self.root/'emphasis.json').write_text('{}')
        self.assertIn('changed bound file',str(self.check()))
        (self.root/'captions.mov').write_bytes(b'replaced')
        self.assertIn('captions.mov',str(self.check()))

    def test_qa_binds_all_assets_and_all_cues(self):
        for key in ('alpha_pass','no_audio_pass','outline_pass','checked_cues'):
            with self.subTest(key=key):
                old = self.review[key]
                self.review[key] = False
                self.assertTrue(self.check())
                self.review[key] = old
        self.review['bindings'] = dict(self.assets,subtitle_video=self.assets['a_master'])
        self.assertIn('subtitle_video',str(self.check()))

    def test_rejects_opaque_audio_and_truncated_movie_despite_positive_qa(self):
        for options, message in (({'opaque':True},'transparent and visible'),
                                 ({'sound':True},'no audio stream'),({'frames':3},'frame count')):
            with self.subTest(options=options):
                self.assets['subtitle_video'] = self.movie(**options)
                self.assertIn(message,str(self.check()))


if __name__ == '__main__':
    unittest.main()
