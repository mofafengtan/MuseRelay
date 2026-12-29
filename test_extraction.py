"""Small deterministic tests. No model download required."""
import sys,subprocess,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from scipy.io import wavfile
from alignment import path_ctc,ALPHABET
from extraction import distribute,extract
from project import read_json
from voice import SR
from audio_io import write_wave,write_silence

class ImportAudio(unittest.TestCase):
    def test_optional_modules(self):
        subprocess.run([sys.executable,'-c',
            "import api,engine,sys;assert not set(sys.modules).intersection(['onnxruntime','sentencepiece','kaldi_native_fbank','inference'])"],
            cwd=Path(__file__).parent,check=True)

    def test_byte_mapping(self):
        self.assertEqual(len(set(ALPHABET)),256)
        self.assertEqual(''.join(ALPHABET[i] for i in '的'.encode()),'ƎĽĥ')

    def test_repeated_character(self):
        probs=np.array([[0.,1.],[1.,0.],[0.,1.]])
        np.testing.assert_equal(path_ctc(probs,[1,1]),[1,2,3])
        with self.assertRaises(ValueError):path_ctc(probs[:2],[1,1])

    def test_ctc_skip(self):
        np.testing.assert_equal(path_ctc(np.array([[0,2,0],[0,0,2]]),[1,2]),[1,3])

    def test_rests(self):
        lead=[[0,60,.2,1],[.2,62,.2,1],[1,64,.2,1]]
        notes,labels=distribute(lead,['哈','米'],[])
        self.assertEqual(labels,['哈','','米'])
        self.assertEqual(notes,lead)

    def test_split(self):
        notes,labels=distribute([[0,60,.5,1]],list('哈哈'),[])
        self.assertEqual(labels,list('哈哈'))
        self.assertAlmostEqual(sum(e[2] for e in notes),.5)
        with self.assertRaises(ValueError):distribute([[0,60,.1,1]],list('哈哈'),[])

    def test_anchor(self):
        lead=[[i*.1,65,.1,1] for i in range(6)]
        _,labels=distribute(lead,['甲','乙'],[{},dict(start=.5,weak=False)])
        self.assertEqual(labels[-1],'乙')

    def test_solo(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            wavfile.write(p/'s.wav',SR,np.sin(np.arange(SR)*2*np.pi*330/SR).astype('f')*.1)
            req=dict(audio=str(p/'s.wav'),mode='solo',recognize=False,melody='praat',lyrics='哈基米')
            result=extract(req,p/'out')
            self.assertEqual(result['assigned'],3)
            self.assertEqual(read_json(p/'out/score.json')['text_tokens'],list('哈基米'))
            with self.assertRaises(FileExistsError):extract(req,p/'out')

    def test_low_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            wavfile.write(p/'s.wav',SR,np.ones(SR,'f')*.1)
            with patch('alignment.emissions',return_value=None),patch('alignment.decode_ctc',return_value=''),patch(
                'alignment.align',return_value=[dict(weak=True)]),patch('extraction.transcribe',return_value=[[0,60,.4,1]]):
                r=extract(dict(audio=p/'s.wav',mode='solo',melody='praat',lyrics='哈'),p/'out')
            self.assertEqual(r['weak'],1)
            self.assertIn('rhythm_fallback',r['flags'])

    def test_zero_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            y=np.zeros((44000,2),'f')
            write_wave(p/'x.wav',y+.1)
            write_wave(p/'ref.wav',y)
            self.assertTrue(write_silence(p/'new.wav',p/'x.wav',len(y)))
            self.assertEqual((p/'new.wav').read_bytes(),(p/'ref.wav').read_bytes())

    def test_separator_validation(self):
        from gpu_backend import split
        x=np.zeros((1024,2),'f')
        with self.assertRaises(ValueError):split(x,'auto','unknown')
        with self.assertRaises(ValueError):split(x,'bad','kim')
