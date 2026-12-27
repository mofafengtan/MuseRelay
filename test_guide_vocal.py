import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

import guide_vocal as gv


class GuideTest(unittest.TestCase):
    def setUp(self):
        self.req=dict(lyrics='雨',phones=[['zh/y','zh/v']],notes=[[.2,69,.5]])

    def test_duration(self):
        rows=gv.timeline(self.req)
        self.assertEqual(rows[0][0],['SP'])
        self.assertEqual(sum(d for _,d,_ in rows[:-1]),round(.7*gv.SR/gv.HOP))

    def test_invalid(self):
        for change in [dict(notes=[]),dict(phones=[]),dict(notes=[[0,61,.01]]),
                       dict(notes=[[0,62,1],[.8,64,.3]],phones=[['zh/a']]*2)]:
            with self.assertRaises(ValueError):
                gv.timeline(self.req|change)

    def test_bind_copy(self):
        base=dict(start=37,end=60,tracks=dict(vocals=[[37,65,.1,60]]))
        s=gv.bind(base,self.req|dict(credit=gv.CREDIT),'guide.wav',38,.6)
        self.assertEqual(s['tracks']['vocals'][0][0],38.2)
        self.assertEqual(base['tracks']['vocals'][0][1],65)
        self.assertIn('绮萱',s['phrases'][0]['credit'])

    def test_dry(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/'take'
            y=np.sin(2*np.pi*440*np.arange(gv.SR)/gv.SR).astype('f')
            with patch('guide_vocal.synth',return_value=(y,[17,5,38,28])):
                gv.execute(self.req,out)
            self.assertEqual(gv.measure(out/'guide.wav',self.req['notes'])['within_50'],1)
            with self.assertRaises(FileExistsError):
                gv.execute(self.req,out)
