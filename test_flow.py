import unittest
import tempfile
from pathlib import Path
import numpy as np
from scipy.io import wavfile
from studio import SR, plan, run, read_json

class Workflow(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            a,b=root/'v1',root/'v2'
            t=np.arange(SR//2)/SR
            src=root/'元音.wav'
            wavfile.write(src,SR,(.4*np.sin(2*np.pi*330*t)*np.hanning(len(t))).astype('f'))
            first=run(plan('夜里追车 145 bpm'),a)
            cfg=plan('改成采样',a/'lead.mid',[src],a/'backing.wav')
            cfg['expression']={'0':{'turns':[[90,71]]}}
            second=run(cfg,b)
            self.assertEqual(second['notes'],first['notes']+1)
            self.assertEqual(len(second['syllables']),first['notes'])
            self.assertEqual(second['encoded']['full_scale_samples'],0)
            self.assertEqual(read_json(a/'score.json')['bpm'],145)
            with self.assertRaises(FileExistsError):
                run(cfg,a)

if __name__=='__main__':
    unittest.main()
