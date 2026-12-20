import tempfile,unittest
from pathlib import Path
from zipfile import ZipFile
from scipy.io import wavfile
import numpy as np
from studio import SR,run
from singing import build,transcribe,tokens
from classic import index,select

class Singing(unittest.TestCase):
    def test_lyrics(self):
        self.assertEqual(tokens('哈基米！\nきゃ。'),['哈','基','米','きゃ'])

    def test_zip(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'x.zip'
            with ZipFile(p,'w') as z:
                for bank in ['B3','C5']:
                    z.writestr(bank+'/a.wav',b'')
                    z.writestr(bank+'/oto.ini',('a.wav=- は'+bank+',0,100,-250,10,5\na.wav=a き'+bank+',0,100,-250,10,5').encode('cp932'))
            rows=index(p)
            units,keys=select(rows,['は','き'],[[0,60,.2,1],[.2,72,.2,1]])
            self.assertEqual(keys,['- はB3','a きC5'])
            with self.assertRaises(ValueError):select(rows,['未'],[[0,60,.2,1]])

    def test_reference(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'ref.wav'
            t=np.arange(SR//2)/SR
            x=np.concatenate([np.sin(2*np.pi*f*t)*np.hanning(len(t)) for f in [220,330,440]])
            wavfile.write(p,SR,(.5*x).astype('f'))
            self.assertEqual([e[1] for e in transcribe(p)],[57,64,69])

    def test_reuse(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.wav'
            t=np.arange(SR//2)/SR
            wavfile.write(p,SR,(.5*np.sin(2*np.pi*330*t)*np.hanning(len(t))).astype('f'))
            cfg=build(dict(lyrics='啦，啦！',samples={'啦':p},style='soft'))
            self.assertTrue(cfg['expression']['0']['cents'])
            run(cfg,Path(td)/'take')
            again=build(dict(lyrics='啦',library=Path(td)/'take/score.json'))
            self.assertEqual(again['units'],cfg['units'])
            with self.assertRaises(ValueError):build(dict(lyrics='啦啊',samples={'啦':p}))
