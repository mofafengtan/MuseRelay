import os,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import experience as e

class Hybrid(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        env=patch.dict(os.environ,MUSERELAY_KB=str(Path(d.name)/'test.sqlite'))
        env.start()
        self.addCleanup(env.stop)
        self.item=dict(project='A',topic='打击乐音量过大',action='调低鼓组',source='test')

    def test_fallback(self):
        with patch.dict(os.environ,MUSERELAY_SEMANTIC='0'):
            uid=e.learn(self.item)['id']
        with patch('experience.enabled',return_value=True),patch('semantic.scores',side_effect=RuntimeError),self.assertLogs('experience'):
            self.assertEqual(e.recall('鼓组','A')['pending'][0]['id'],uid)

    @unittest.skipUnless(e.enabled(),'optional BGE index')
    def test_zero_overlap(self):
        q='鼓声太响了'
        self.assertFalse(set(e.terms(q)) & set(e.terms(e.case_text(self.item))))
        uid=e.learn(self.item)['id']
        e.learn(dict(self.item,project='B',verdict='avoid',feedback='过响'))
        found=e.recall(q,'A')
        self.assertEqual([x['id'] for x in found['pending']],[uid])
        self.assertFalse(found['project'])
        self.assertFalse(e.recall(q,'A',False)['pending'])
        e.forget(uid)
        with e.connect() as db:
            self.assertFalse(db.execute('SELECT 1 FROM case_embeddings WHERE id=?',(uid,)).fetchone())
        self.assertFalse(e.recall(q,'A')['pending'])

    @unittest.skipUnless(e.enabled(),'optional BGE index')
    def test_theory(self):
        found=e.recall('怎样从一个调换到另一个调',private=False)
        self.assertTrue(found['theory'][0]['id'].endswith('/modulation'))
        self.assertIn('semantic_score',found['theory'][0])
