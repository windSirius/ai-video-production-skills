"""Verify pre-model reference and real-file binding gates without generating speech."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from verify_voice_reference import verify, binding


class VoicePreflightTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.audio = self.write('voice.wav', 'reference fixture bytes')
        self.canonical = self.write('canonical.md', '测试正典')
        self.rule = self.write('rule.json', {'sha256':binding(self.audio)['sha256'],'transcript':'reference transcript'})
        self.source_data = {'reference_audio':str(self.audio),'reference_audio_sha256':binding(self.audio)['sha256'],
                            'reference_rule_sha256':binding(self.rule)['sha256'],'reference_transcript':'reference transcript',
                            'canonical_text_sha256':binding(self.canonical)['sha256'],
                            'generation_config':{'prompt_wav_path':str(self.audio),'reference_wav_path':str(self.audio),'prompt_text':'reference transcript'}}
        self.source = self.write('source.json',self.source_data)
        self.smoke_data = {'schema':'voice_opening_smoke_v2','status':'PASS','source_manifest':binding(self.source),'sample_audio':binding(self.audio),
                           'canonical_text':binding(self.canonical),'reviewer':'synthetic test','notes':'binding check only, not real listening',
                           'checks':dict.fromkeys(('opening_prosody','pause_naturalness','pronunciation_hotspots','listened_to_actual_sample'),True)}
        self.smoke = self.write('smoke.json', self.smoke_data)

    def tearDown(self): self.temp.cleanup()

    def write(self,name,value):
        p=self.root/name; p.write_text(json.dumps(value) if isinstance(value,dict) else value); return p

    def test_opening_choice_is_the_original_audio(self):
        from generate_ane import generation_plan, reviewed_opening
        self.source_data['texts'] = ['开场', '背景', '分析']
        self.write('source.json', self.source_data)
        self.smoke_data['source_manifest'] = binding(self.source)
        clip = self.write('001.wav', 'fixture D')
        self.smoke_data['sample_audio'] = binding(clip)
        self.write('smoke.json', self.smoke_data)
        for attempt in range(1, 5):
            self.assertEqual(generation_plan(self.source_data, 'reference', attempt),
                             [('开场', 1, attempt)])
        with self.assertRaises(ValueError):
            generation_plan(self.source_data, 'bulk', 3)
        with self.assertRaises(ValueError):
            generation_plan({'texts':'非法单个字符串'}, 'bulk')
        check = verify(self.source, self.rule, 'bulk', self.smoke)
        self.assertTrue(check['passed'])
        runtime = self.write('runtime.json', {})
        report = self.write('generation.json', {
            'preflight': verify(self.source, self.rule), 'runtime': binding(runtime),
            'status':'generated_awaiting_qa', 'samples':[
                {'block_index':1,'attempt_index':4,'text':'开场','audio':binding(clip)}]})
        plan = generation_plan(self.source_data, 'bulk')
        row = reviewed_opening(report, check, plan, runtime)
        self.assertEqual(row['audio'], binding(clip))
        self.assertEqual(row['attempt_index'], 4)
        clip.write_text('fixture B')
        with self.assertRaises(ValueError):
            reviewed_opening(report, check, plan, runtime)

    def test_independent_rule_is_verified_before_model_import(self):
        import generate_ane
        self.write('rule.json', {'schema':'creator_fixed_voice_reference_v1',
                               'sha256':binding(self.audio)['sha256'],'transcript':'reference transcript'})
        with patch('sys.argv', ['generate_ane', '--rule', str(self.rule), '--runtime', 'unused',
                                '--output-dir','unused', '--source-manifest',str(self.source)]):
            with self.assertRaisesRegex(ValueError, 'reference_rule_sha256'):
                generate_ane.main()

    def test_reference_only_remains_compatible_but_bulk_needs_sample(self):
        self.assertTrue(verify(self.source,self.rule)['passed'])
        self.assertFalse(verify(self.source,self.rule,'bulk')['passed'])
        self.assertTrue(verify(self.source,self.rule,'bulk',self.smoke)['passed'])

    def test_wrong_audio_or_reference_text_is_blocked(self):
        wrong=self.write('wrong.wav','different speaker')
        self.source_data['generation_config']['reference_wav_path']=str(wrong)
        self.write('source.json',self.source_data)
        self.assertFalse(verify(self.source,self.rule)['passed'])
        self.source_data['generation_config']['reference_wav_path']=str(self.audio)
        self.source_data['reference_transcript']='paraphrased reference'
        self.write('source.json',self.source_data)
        self.assertFalse(verify(self.source,self.rule)['passed'])

    def test_config_changes_or_unreviewed_pauses_block_bulk(self):
        self.smoke_data['checks']['pause_naturalness']=False
        self.write('smoke.json',self.smoke_data)
        self.assertFalse(verify(self.source,self.rule,'bulk',self.smoke)['passed'])
        self.smoke_data['checks']['pause_naturalness']=True
        self.write('smoke.json',self.smoke_data)
        self.source_data['generation_config']['temperature']=0.9
        self.write('source.json',self.source_data)
        self.assertFalse(verify(self.source,self.rule,'bulk',self.smoke)['passed'])

    def test_modified_sample_invalidates_pass(self):
        self.audio.write_text('changed bytes')
        self.assertFalse(verify(self.source,self.rule,'bulk',self.smoke)['passed'])

    def test_bound_profile_rejects_parameter_seed_or_profile_drift(self):
        seed = {'base': 700001, 'block_stride': 100}
        profile = self.write('profile.json', {
            'schema': 'foxjiu_generation_profile_v1',
            'fixed_voice_reference_sha256': binding(self.audio)['sha256'],
            'generation_config': {'inference_timesteps': 10, 'cfg_value': 2.0},
            'seed_policy': seed,
        })
        self.source_data.update(generation_profile=binding(profile), seed_policy=seed)
        self.source_data['generation_config'].update(inference_timesteps=10, cfg_value=2.0)
        self.write('source.json', self.source_data)
        self.assertTrue(verify(self.source, self.rule)['passed'])
        self.source_data['generation_config']['inference_timesteps'] = 16
        self.write('source.json', self.source_data)
        self.assertFalse(verify(self.source, self.rule)['passed'])
        self.source_data['generation_config']['inference_timesteps'] = 10
        self.source_data['seed_policy'] = {'base': 1}
        self.write('source.json', self.source_data)
        self.assertFalse(verify(self.source, self.rule)['passed'])
        self.source_data['seed_policy'] = seed
        self.write('source.json', self.source_data)
        profile.write_text('{}')
        self.assertFalse(verify(self.source, self.rule)['passed'])

    def test_tuning_input_cannot_start_bulk_even_with_matching_smoke(self):
        for fields in ({'purpose': 'quality_tuning'}, {'purpose': 'quality_tuning_only'}, {'bulk_authorized': False}):
            with self.subTest(fields=fields):
                self.write('source.json', {**self.source_data, **fields})
                self.smoke_data['source_manifest'] = binding(self.source)
                self.write('smoke.json', self.smoke_data)
                self.assertTrue(verify(self.source, self.rule)['passed'])
                self.assertFalse(verify(self.source, self.rule, 'bulk', self.smoke)['passed'])

    def test_portable_home_paths_bind_to_real_files_and_still_check_sha(self):
        self.source_data['reference_audio'] = '~/voice.wav'
        for key in ('prompt_wav_path', 'reference_wav_path'):
            self.source_data['generation_config'][key] = '~/voice.wav'
        self.write('source.json', self.source_data)
        self.smoke_data['source_manifest'] = binding(self.source)
        self.smoke_data['source_manifest']['path'] = '~/source.json'
        self.write('smoke.json', self.smoke_data)
        expand_fixture_home = lambda path: self.root / str(path)[2:] if str(path).startswith('~/') else path
        with patch.object(Path, 'expanduser', expand_fixture_home):
            result = verify('~/source.json', '~/rule.json', 'bulk', '~/smoke.json')
            self.assertTrue(result['passed'], result)
            self.assertEqual(result['rule_path'], str(self.rule.resolve()))
            self.audio.write_text('changed portable reference')
            self.assertFalse(verify('~/source.json', '~/rule.json')['passed'])


if __name__=='__main__': unittest.main()
