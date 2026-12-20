"""Portable regression fixtures. No network, private recordings or model needed."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
import mido
from scipy.io import wavfile
from craft import lookup,fit_words,assess
from studio import plan,run,main,dump,read_json,SR

class Score(unittest.TestCase):
    def test_shuffle(self):
        a,b=plan('120 bpm'),plan('摇摆 120 bpm')
        self.assertEqual(a['lead'],b['lead'])
        times=[e[1] for e in b['arrangement'] if e[0]=='keys']
        self.assertAlmostEqual(times[0],.12)
        self.assertAlmostEqual(times[1],.12+1/3,places=5)
        self.assertAlmostEqual(times[2],.62)

    def test_related_is_not_direct(self):
        r=lookup('留白')
        self.assertEqual([x['id'] for x in r if x['direct']],['space'])
        self.assertIn('arc',[x['id'] for x in r])
        self.assertEqual(lookup('未知'),[])

    def test_arc(self):
        cfg=plan('先静后燃 120 bpm')
        drums=[t for k,t,*_ in cfg['arrangement'] if k in ('kick','snare','hat')]
        self.assertGreater(min(drums),4)
        self.assertTrue(any(t>8 for t in drums))
        self.assertEqual(cfg['bpm'],120)

    def test_sparse(self):
        cfg=plan('空灵')
        self.assertFalse(any(x[0] in ('hat','kick','snare') for x in cfg['arrangement']))
        self.assertLess(len(cfg['arrangement']),len(plan('明亮')['arrangement']))

    def test_motif(self):
        notes=plan('夜里 主题回归 120 bpm')['lead']
        a=[e for e in notes if e[0]<2]
        b=[e for e in notes if 8<=e[0]<10]
        self.assertEqual([e[1] for e in a[:3]],[e[1] for e in b[:3]])
        self.assertNotEqual([e[1] for e in a],[e[1] for e in b])
        self.assertNotEqual(a[1][0]-a[0][0],b[1][0]-b[0][0])

    def test_midi_protected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.mid'
            mid=mido.MidiFile()
            track=mid.add_track()
            for n in (62,63,65):
                track.append(mido.Message('note_on',note=n,time=0))
                track.append(mido.Message('note_off',note=n,time=480))
            mid.save(path)
            self.assertEqual(plan('先静后燃',path)['lead'],plan('',path)['lead'])
            track.insert(1,mido.Message('note_on',note=73,time=0))
            track.insert(2,mido.Message('note_off',note=73,time=120))
            mid.save(path)
            with self.assertRaises(ValueError):plan('',path)

class Words(unittest.TestCase):
    def setUp(self):
        self.cfg=dict(lead=[[0,60,.2,1],[.2,62,.2,1]],units={'甲':{},'乙':{}})

    def test_exact(self):
        fit_words(self.cfg,['乙','甲'])
        self.assertEqual(self.cfg['lyrics'],['乙','甲'])

    def test_split(self):
        fit_words(self.cfg,['甲','乙','甲'])
        self.assertEqual(len(self.cfg['lead']),3)
        self.assertAlmostEqual(sum(e[2] for e in self.cfg['lead']),.4)

    def test_turn(self):
        fit_words(self.cfg,['甲'])
        self.assertEqual(self.cfg['expression']['0']['turns'],[[200,62]])
        self.assertEqual(len(self.cfg['lead']),1)

    def test_rest(self):
        self.cfg['lead'][1][0]=1
        with self.assertRaises(ValueError):fit_words(self.cfg,['甲'])

    def test_phrase_boundary(self):
        self.cfg['lead'].extend([[1,64,.2,1],[1.2,65,.2,1]])
        fit_words(self.cfg,['甲','乙'])
        self.assertEqual([e[0] for e in self.cfg['lead']],[0,1])
        self.assertEqual(len(self.cfg['expression']),2)

    def test_density(self):
        with self.assertRaises(ValueError):fit_words(self.cfg,['乙']*5)

    def test_bad_key(self):
        with self.assertRaises(ValueError):fit_words(self.cfg,['丙'])

    def test_existing_expression(self):
        self.cfg['expression']={'0':{'scale':1}}
        with self.assertRaises(ValueError):fit_words(self.cfg,['乙'])

class Evidence(unittest.TestCase):
    def test_route(self):
        result=assess({},dict(review=[[0,'stretch'],[0,'mp3_peak_overload']],encoded={'full_scale_samples':1}))
        self.assertEqual({r['stage'] for r in result['findings']},{'voice','export'})
        self.assertEqual(result['status'],'review')

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            def cli(*args):
                with patch('sys.argv',['studio.py',*map(str,args)]): main()
            t=np.arange(SR//2)/SR
            src=folder/'甲.wav'
            wavfile.write(src,SR,(.4*np.sin(2*np.pi*330*t)*np.hanning(len(t))).astype('f'))
            mid=mido.MidiFile()
            track=mid.add_track()
            for n in (64,67,69):
                track.append(mido.Message('note_on',note=n))
                track.append(mido.Message('note_off',note=n,time=240))
            mid.save(folder/'x.mid')
            dump(folder/'words.json',['甲'])
            a,b=folder/'a',folder/'b'
            cli('create','测试','--sample',src,'--midi',folder/'x.mid','--words',folder/'words.json','--out',a)
            report=read_json(a/'qc.json')
            self.assertEqual(report['notes'],3)
            self.assertEqual(len(report['syllables']),1)
            self.assertTrue(report['assessment']['unchecked'])
            self.assertEqual(report['encoded']['full_scale_samples'],0)
            p=folder/'patch.json'
            args=['revise',a/'score.json',p,'--feedback','只减主唱','--lock','lead','--out',b]
            for change in ({'lead':[]},{'bpm':90}):
                dump(p,change)
                with self.assertRaises(ValueError):cli(*args)
                self.assertFalse(b.exists())
            dump(p,{'lead_db':-4})
            cli(*args)
            self.assertEqual(read_json(b/'score.json')['history'][-1]['verified_locks'],['lead'])
            self.assertEqual((a/'lead.wav').read_bytes(),(b/'lead.wav').read_bytes())
            self.assertNotEqual((a/'mix.wav').read_bytes(),(b/'mix.wav').read_bytes())
