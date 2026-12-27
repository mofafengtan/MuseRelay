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
