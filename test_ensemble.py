from pathlib import Path
import tempfile
import unittest
import numpy as np
import mido
from ensemble import midi, audit, outline, sing_clip, hits, SR, profile


class Ensemble(unittest.TestCase):
    def test_midi_and_lyrics(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'all.mid'
            midi(path,dict(drums=[[.5,36,.1,80]],lead=[[1.,60,.5,77]]),120,[dict(time=1,text='歌')])
            m = mido.MidiFile(path,charset='utf8')
            self.assertEqual([t.name for t in m.tracks],['tempo','drums','lead','lyrics'])
            self.assertEqual([msg.channel for msg in m if msg.type=='note_on'],[9,1])
            self.assertEqual(next(msg.text for msg in m if msg.type=='lyrics'),'歌')

    def test_outline(self):
        notes = [[0,64,.6,80],[0,72,.3,30],[.5,62,.4,60]]
        self.assertEqual(outline(notes),[[0,64,.5,80],[.5,62,.4,60]])
        self.assertEqual(notes[0][2],.6)
        self.assertEqual(profile({'lead':notes})['lead']['register'],[62,72])

    def test_reject_editing_prefix(self):
        with self.assertRaises(ValueError):
            audit(dict(start=5,end=6,tracks=dict(lead=[[4,60,.2,50]])),{})

    def test_drums(self):
        self.assertEqual(hits(np.zeros(SR)),[])
        a = np.zeros(SR)
        a[SR//2]=1
        self.assertTrue(hits(a))

    def test_resing(self):
        y = np.sin(np.arange(SR)*220*2*np.pi/SR)
        out = sing_clip(np.column_stack((y,y)),2)
        self.assertAlmostEqual(int(np.argmax(abs(np.fft.rfft(out[:,0])))),247,delta=2)
    def test_shared_gain(self):
        import json,hashlib
        from ensemble import perform,save,decode
        from scipy.io import wavfile
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            x=np.zeros((SR,2),'f')
            x[-100:]=.06
            wavfile.write(p/'a.wav',SR,x)
            wavfile.write(p/'drums.wav',SR,np.full_like(x,.3))
            save(p/'analysis.json',dict(pcm_sha256=hashlib.sha256(x.tobytes()).hexdigest(),profile={}))
            save(p/'s.json',dict(start=1,end=2,bpm=120,tracks=dict(drums=[[1,36,.3,90]]),
                gain=dict(drums=.8),kit={'36':[0,.3]},return_db=6))
            perform(dict(prepared=p,audio=p/'a.wav',score=p/'s.json'),p/'take')
            z=decode(p/'take/mix.wav',2)
            np.testing.assert_array_equal(z[:SR],x)
            parts=sum(decode(p/'take'/(n+'.wav'),2) for n in ['drums','release'])
            np.testing.assert_allclose(z[SR:],parts[SR:],atol=1e-6)
            self.assertLessEqual(abs(z).max(),.971)
