"""Quality and failure-closed cache regression tests using temporary data."""
import json,os,sys,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from types import SimpleNamespace
import numpy as np
from scipy.io import wavfile
from cache04 import NoteCache
from studio import SR,main,run
from classic import index

class Performance(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,MUSERELAY_CACHE=str(self.root/'cache'))
        env.start()
        self.addCleanup(env.stop)
        self.sample=self.root/'s.wav'
        self.sample.write_bytes(b'source1')
        self.cfg=dict(units={'x':dict(file='s.wav',hz=330)},root=self.root,sha256={})
        self.calls=0
        def synth(e):
            self.calls+=1
            return np.arange(128,dtype='d')/111,3
        self.bank=SimpleNamespace(root=self.root,units=self.cfg['units'],hashes={},sing=synth)

    def read(self,**opts):
        c=NoteCache(self.bank,self.cfg)
        try:return c.sing(dict(key='x',ms=210,note=64,**opts))[0]
        finally:c.close()

    def test_independent_copy(self):
        q=self.read(s=.3)
        expected=q.copy()
        q[:]=0
        np.testing.assert_array_equal(self.read(s=.7,gain=.5),expected)
        self.assertEqual(self.calls,1)

    def test_dependencies(self):
        self.read()
        self.read(cents=[[0,2]])
        self.read(previous_note=63)
        self.read(turns=[[100,67]])
        self.cfg['units']['x']['hz']=331
        self.read()
        self.sample.write_bytes(b'source2')
        self.read()
        self.assertEqual(self.calls,6)

    def test_checksum(self):
        self.read()
        con=sqlite3.connect(self.root/'cache/audio.sqlite')
        con.execute("update items set data=X'01'")
        con.commit()
        con.close()
        self.read()
        self.assertEqual(self.calls,2)

    def test_off(self):
        with patch.dict(os.environ,MUSERELAY_CACHE='off'):
            self.read()
            self.read()
        self.assertEqual(self.calls,2)
        self.assertFalse((self.root/'cache').exists())

    def test_index(self):
        p=self.root/'bank.zip'
        for symbol in ['a','b']:
            with ZipFile(p,'w') as z:
                z.writestr('a.wav',b'')
                z.writestr('oto.ini','a.wav='+symbol+',0,10,-200,5,2')
            self.assertIn(symbol,index(p))
            with patch('classic.read_index',side_effect=AssertionError):
                self.assertIn(symbol,index(p))

    def test_batch_transaction(self):
        p=self.root/'test.json'
        p.write_text(json.dumps(dict(lead=[[0,62,.2,1]],bpm=120,timbre='bell')))
        out=self.root/'batch'
        with patch('sys.argv',['studio.py','batch',str(p),str(self.root/'absent.json'),'--dry-only','--out',str(out)]):
            with self.assertRaises(FileNotFoundError):main()
        self.assertFalse(out.exists())

    def test_dry_equivalence(self):
        cfg=dict(lead=[[0,62,.2,1],[.3,64,.2,1]],bpm=120,timbre='bell',
                 room=.12,lead_db=0,backing_db=0,arrangement=[['keys',0,65,.6,1,0]])
        a,b=self.root/'a',self.root/'b'
        run(cfg,a)
        run(cfg,b,dry=True)
        for f in ['lead.wav','lead.mid']:self.assertEqual((a/f).read_bytes(),(b/f).read_bytes())
        self.assertFalse((b/'mix.wav').exists())
