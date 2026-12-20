"""Portable voice import and pronunciation fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import json
from unittest.mock import patch
import numpy as np
from scipy.io import wavfile
from voice import SR
from api import call
from singing import build
from voicebank import build as distill,choose
from phonemes import resolve,classic_aliases

class Voices(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)
        t=np.arange(SR//3)/SR
        self.x=(.45*np.sin(t*2*np.pi*330)*np.hanning(len(t))).astype('f')
        self.wav=self.d/'啦.wav'
        wavfile.write(self.wav,SR,self.x)

    def test_single_file_preview(self):
        cfg=build(dict(source=str(self.wav)))
        self.assertTrue(cfg['preview'])
        self.assertEqual(cfg['lyrics'],['啦']*8)
        self.assertAlmostEqual(cfg['units']['啦']['hz'],330,delta=2)

    def test_segment_labels_and_unknown(self):
        x=np.r_[self.x,np.zeros(SR//5,dtype='f'),self.x]
        p=self.d/'clip 001.wav'
        wavfile.write(p,SR,x)
        raw=distill(p)
        self.assertTrue(raw['issues'])
        self.assertEqual(len(raw['units']),2)
        p.with_suffix('.txt').write_text('哈 基',encoding='utf8')
        data=distill(p)
        self.assertEqual(list(data['aliases']),['哈','基'])
        self.assertGreater(data['profiles']['基']['duration_ms'],100)

    def test_reuse_and_change(self):
        dest=self.d/'voice.json'
        args=dict(source=str(self.d),out=str(dest))
        call('voice-build',args)
        with self.assertRaises(FileExistsError):call('voice-build',args)
        req=self.d/'in.json'
        req.write_text(json.dumps(dict(library=str(dest),lyrics='啦啦')))
        wavfile.write(self.wav,SR,self.x*.5)
        with self.assertRaises(ValueError):call('sing',dict(request=str(req),out=str(self.d/'out'),dry_only=True))
        self.assertFalse((self.d/'out').exists())

    def test_source_family(self):
        lib=dict(aliases={'哈':['s','w']},units={'s':dict(sample='test',hz=440,vowel_ms=[5,200]),
                                             'w':dict(hz=300,vowel_ms=[5,160])})
        self.assertEqual(choose(lib,['哈'],[[0,69,.2,1]]),['w'])

    def test_alias_priority(self):
        aliases=classic_aliases(['- は','a き','i み'])
        words,changes=resolve(list('哈基米'),aliases)
        self.assertEqual(words,list('はきみ'))
        self.assertEqual(len(changes),3)
        self.assertEqual(resolve(['哈'],{'哈','は'})[0],['哈'])
        self.assertEqual(resolve(['ハ','ki'],aliases)[0],['は','き'])
        with self.assertRaises(ValueError):resolve(['未'],aliases)

    def test_pinyin(self):
        with patch('phonemes.pinyin',return_value=['ha','ji']):
            self.assertEqual(resolve(['哈','基'],{'ha','ji'})[0],['ha','ji'])

    def test_silence(self):
        wavfile.write(self.wav,SR,np.zeros_like(self.x))
        with self.assertRaises(ValueError):distill(self.wav)

    def test_postjoin_cache(self):
        from cache04 import NoteCache
        import os
        calls=[]
        def measure(*args):
            calls.append(1)
            return 1,2
        with patch.dict(os.environ,MUSERELAY_CACHE=str(self.d/'qc')):
            c=NoteCache(None,{})
            try:
                for x in (self.x,self.x.copy(),self.x*.75):
                    c.check_audio(x,0,300,64,.3,{},measure)
                self.assertEqual(len(calls),2)
            finally:c.close()
