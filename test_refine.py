import tempfile,unittest,sys
from pathlib import Path
import numpy as np
from scipy.io import wavfile
from project import dump,load
import engine,refine,api

class TestRefine(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)
        self.cfg=dict(bpm=120,timbre='keys',lead=[[.1,60,.2,1.],[.7,64,.2,1.]])
        self.p=self.d/'in.json';dump(self.p,self.cfg)
    def test_lock(self):
        c=dict(self.cfg,voice_gain=.7)
        engine.run(c,self.d/'a',dry=True)
        self.assertEqual(load(self.d/'a/score.json')['voice_gain'],.7)
        from unittest.mock import patch
        with patch('engine.tone',return_value=np.ones(4000)*5):
            c['lead'][0][3]=2
            with self.assertRaisesRegex(ValueError,'固定干声'):
                engine.run(c,self.d/'bad',dry=True)
            self.assertFalse((self.d/'bad').exists())
    def test_lab(self):
        self.assertEqual(refine.lab(dict(op='clusters',vectors=[[1,0],[0,1],[1,0]],k=2))['labels'],[0,1,0])
        self.assertEqual(refine.lab(dict(op='screen',levels=[-40,-40,-10,-8],width=1))['index'],3)
        self.assertEqual(refine.lab(dict(op='eq',gap=[[100,0],[1000,3],[10000,0]]))['hz'],1000)
        self.assertEqual(refine.lab(dict(op='groove',score=self.p,reference=self.p))['lead'],self.cfg['lead'])
    def test_search(self):
        engine.run(self.cfg,self.d/'base',dry=True)
        def audio(f):return wavfile.read(self.d/f/'lead.wav')[1]
        y=audio('base')
        peak=refine.lab(dict(op='peak',audio=str(self.d/'base/lead.wav')))
        self.assertTrue(-90<peak['peak_4x_db']<0)
        target=10*np.log10(np.mean((y[6174:11466,0].astype(float)/2147483648)**2))-1
        for method in ['direct','home','evolve','cma']:
            req=self.d/'r.json'
            dump(req,dict(score=str(self.p),indices=[0],target_dbfs=[target],method=method,
                          rounds=2,response=[[-3,-33],[3,-27]]))
            ans=api.call('refine',dict(request=str(req),out=str(self.d/method)))
            self.assertLess(ans['after'],ans['before'])
            self.assertTrue(np.array_equal(y[15000:],audio(method)[15000:]))
    def test_deoverlap(self):
        sc=dict(bpm=120,root=str(self.d),
                units={'哈':{'file':'ha.wav','hz':440,'vowel_ms':[20,120],'head_ms':25},
                       '基':{'file':'ji.wav','hz':440,'vowel_ms':[25,130],'head_ms':27},
                       '米':{'file':'mi.wav','hz':440,'vowel_ms':[10,300],'head_ms':10}},
                lead=[[0.0,69,0.2,0.9],[0.2,72,0.2,0.9],[0.4,74,0.4,0.9]],
                lyrics=['哈','基','米'])
        sp=self.d/'sample_score.json';dump(sp,sc)
        req=self.d/'deov.json';dump(req,dict(op='deoverlap',score=str(sp)))
        ans=api.call('music-lab',dict(request=str(req)))
        self.assertEqual(ans['status'],'proposal')
        self.assertEqual(ans['adjusted'],2)
        self.assertEqual(ans['remaining_collisions'],0)
        self.assertGreater(ans['max_collision_ms'],15.0)
        self.assertLess(ans['lead'][0][2],0.2)
        self.assertIn('gain_db',ans['expression']['0'])
        # Applying proposal must yield zero collisions on re-check
        sp2=self.d/'sample_score2.json'
        dump(sp2,dict(sc,lead=ans['lead'],expression=ans['expression']))
        ans2=refine.lab(dict(op='deoverlap',score=str(sp2)))
        self.assertEqual(ans2['adjusted'],0)
        self.assertEqual(ans2['remaining_collisions'],0)
    def test_reject(self):
        out=self.d/'window'
        result=refine.optimize(dict(score=self.p,indices=[1],target_dbfs=[-24],pre_ms=10),out)
        self.assertAlmostEqual(result['edit_seconds'][0][0],.69)
        with self.assertRaises(ValueError):refine.lab(dict(op='clusters',vectors=[[0,0]]))
        with self.assertRaises(ValueError):refine.optimize(dict(score=self.p,indices=[-1],target_dbfs=[-10]),self.d/'out')
