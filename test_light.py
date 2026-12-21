"""Exact DSP comparisons and native feature interface regression tests."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase,skipUnless
from unittest.mock import patch
import json,os,subprocess
import numpy as np
import native_core

ROOT=Path(__file__).resolve().parent
STYLE=ROOT/('mr_style.exe' if os.name=='nt' else 'mr_style')

class Light(TestCase):
    def test_phase_compat(self):
        with patch.dict(os.environ,MUSERELAY_ENGINE='auto'):
            dll,_=native_core.backend()
        if not dll or not hasattr(dll,'mr_phases'):
            self.skipTest('optional phase extension not built')
        legacy=SimpleNamespace(mr_grains=dll.mr_grains)
        rng=np.random.default_rng(92)
        q=rng.normal(size=1600)
        rows=rng.uniform(size=(40,7))
        rows[:,0]=rows[:,0]*5200-600
        rows[:,1]*=500
        rows[:,2:4]*=1550
        rows[0,:2]=[0.,100.]
        rows[1,:2]=[4095.,99.5]
        for r in (rows,rows[:2],rows[::2],[[9999,1,0,0,1,1,.5]]):
            ref=native_core.grains(legacy,q,r,4096)
            got=native_core.grains(dll,q,r,4096)
            self.assertEqual(ref.tobytes(),got.tobytes())

    def test_budget(self):
        with patch.dict(os.environ,MUSERELAY_ENGINE='auto'):
            dll,_=native_core.backend()
        if not dll:self.skipTest('native kernel not built')
        for rows in (np.ones((1,6)),[[0,-1,0,0,1,1,.5]],[[0,np.nan,0,0,1,1,.5]],
                     [[0,10000,0,0,1,1,.5]]*100):
            with self.assertRaises(ValueError):
                native_core.grains(dll,[0.,1.],rows,4096)

    @skipUnless(STYLE.exists(),'native style not built')
    def test_ensemble_edges(self):
        cmd=[STYLE,'--ensemble']
        data=b'4 32\n31 127 99 100\n0 0 0 2\n0 0 99 100\n1 60 0 1\n'
        features=json.loads(subprocess.check_output(cmd,input=data))
        self.assertEqual(len(features['texture']),14)
        self.assertAlmostEqual(sum(features['harmony']),1)
        for bad in (b'1 33\n',b'1 2\n0 60 0 100001\n',b'1 2\n1 128 0 1\n'):
            self.assertEqual(subprocess.run(cmd,input=bad,capture_output=True).returncode,2)
