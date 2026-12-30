"""Native and GPU interoperability tests. No model download or network calls."""
import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch
import numpy as np
from scipy.io import wavfile
from voice import SR,Bank
from native_core import backend
from compile_song import compile_song
from project import dump
from engine import run
from gpu_backend import split

ROOT=Path(__file__).resolve().parent
EXE=ROOT/('muserelay.exe' if os.name=='nt' else 'muserelay')

class Backends(unittest.TestCase):
    def test_manual_python(self):
        with patch.dict(os.environ,MUSERELAY_ENGINE='python'):
            self.assertEqual(backend(),(None,'python'))

    def test_missing_binary(self):
        with patch('native_core._load',side_effect=OSError),patch.dict(os.environ,MUSERELAY_ENGINE='auto'):
            self.assertEqual(backend(),(None,'python'))
            os.environ['MUSERELAY_ENGINE']='native'
            with self.assertRaises(RuntimeError):backend()

    def test_gpu_fallback(self):
        x=np.zeros((20,2),'f')
        with patch('gpu_backend.preferred',return_value=None),patch('inference.separate',return_value=(x,x)) as cpu:
            self.assertIsNotNone(split(x)[2]['fallback'])
            with self.assertRaises(RuntimeError):split(x,'gpu')
            self.assertEqual(cpu.call_count,1)

    def test_forced_cpu(self):
        x=np.zeros((20,2),'f')
        with patch('gpu_backend.preferred',side_effect=AssertionError),patch('inference.separate',return_value=(x,x)):
            self.assertEqual(split(x,'cpu')[2]['provider'],'CPUExecutionProvider')

    def test_failed_child(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,MUSERELAY_DML=d):
            (Path(d)/'onnxruntime').mkdir()
            x=np.zeros((20,2),'f')
            with patch('gpu_backend.preferred',return_value={'index':1}),patch('inference.separate',return_value=(x,x)),patch('gpu_backend.subprocess.run',side_effect=OSError):
                self.assertEqual(split(x)[2]['provider'],'CPUExecutionProvider')

class AudioFixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        t=np.arange(SR//2)/SR
        self.clip=self.root/"汉 字's.wav"
        wavfile.write(self.clip,SR,(np.sin(2*np.pi*330*t)*.25).astype('f'))
        self.cfg=dict(format=1,bpm=120,root=str(self.root),
            units={'a':dict(file=self.clip.name,hz=330,vowel_ms=[60,400],head_ms=20,front_boost=True,sustain=True)},
            lead=[[.1,62,.2,1],[.4,66,.4,.8]],lyrics=['a','a'],
            expression={'1':dict(turns=[[140,67]],gain_db=[[0,-3],[310,0]],band_db=[700,2200,-1])})
        self.score=self.root/'test.json'
        dump(self.score,self.cfg)
        self.plan=self.root/'test.mrp'

    def test_parallel_bounce_matches_serial(self):
        cfg=dict(self.cfg,lead_db=-3,backing_db=-6,lead=[[.1,62,.2,1],[1.7,66,.4,.8]])
        results=[]
        for threads in ('1','2'):
            folder=self.root/threads
            with patch.dict(os.environ,MUSERELAY_THREADS=threads,MUSERELAY_CACHE='off'):
                run(cfg,folder)
            results.append([(folder/name).read_bytes() for name in
                            ('lead.wav','mix.wav','mix.mp3','qc.json')])
        self.assertEqual(*results)

    def test_native_edges_and_tails(self):
        from native_core import grains
        dll,_=backend()
        if not dll:self.skipTest('native backend unavailable')
        q=np.array([.5,-.25,.875,-.125])
        for length in range(4,17):
            rows=np.array([[2.,32.,-1.,4.,.5,-.75,.25]])
            off=np.arange(length)-2.
            win=.5+.5*np.cos(np.pi*(off/32))
            ref=win*(.75*np.interp(-1+off*.5,np.arange(4),q)+
                     .25*np.interp(4-off*.75,np.arange(4),q))/np.maximum(.45,win)
            np.testing.assert_array_equal(grains(dll,q,rows,length),ref)

    def test_compiler(self):
        meta=compile_song(self.score,self.plan)
        self.assertEqual(meta['sources'],1)
        self.assertEqual(self.plan.read_bytes()[:4],b'MRP1')
        with self.assertRaises(FileExistsError):compile_song(self.score,self.plan)

    def test_dll(self):
        with patch.dict(os.environ,MUSERELAY_ENGINE='auto'):
            bank=Bank(self.cfg,self.root)
            if not bank.dll:self.skipTest('native library not built')
            event=dict(ms=450,key='a',note=68,turns=[[170,65]])
            native=bank.sing(event)[0]
            bank.dll=None
            np.testing.assert_allclose(native,bank.sing(event)[0],atol=1e-10,rtol=0)

    @unittest.skipUnless(EXE.exists(),'CLI not built')
    def test_portable(self):
        target=self.root/'试唱.wav'
        compile_song(self.score,self.plan)
        subprocess.run([EXE,self.plan,target],check=True,stdout=subprocess.PIPE)
        with patch.dict(os.environ,MUSERELAY_ENGINE='python',MUSERELAY_CACHE='off'):
            run(self.cfg,self.root/'ref',dry=True)
        x=wavfile.read(target)[1]
        y=wavfile.read(self.root/'ref/lead.wav')[1]
        np.testing.assert_array_equal(x,y)
        self.assertNotEqual(subprocess.run([EXE,self.plan,target],capture_output=True).returncode,0)

    @unittest.skipUnless(EXE.exists(),'CLI not built')
    def test_invalid(self):
        self.plan.write_bytes(b'MRP1')
        target=self.root/'bad.wav'
        self.assertNotEqual(subprocess.run([EXE,self.plan,target],capture_output=True).returncode,0)
        self.assertFalse(target.exists())

    @unittest.skipUnless(EXE.exists(),'CLI not built')
    def test_without_runtime(self):
        target=self.root/'歌.wav'
        text=self.root/'notes.tsv'
        text.write_text('0 240 62 1 0.1\n250 220 65 1 0.1 330 60 400\n')
        env={k:os.environ[k] for k in ('SystemRoot','WINDIR') if k in os.environ}
        subprocess.run([EXE,'--sing',text,target,self.clip],check=True,stdout=subprocess.PIPE,env=env)
        self.assertEqual(len(wavfile.read(target)[1]),round(.47*SR))
