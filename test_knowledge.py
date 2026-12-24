import json,os,tempfile,unittest,sys,subprocess
from pathlib import Path
from unittest.mock import patch
from experience import learn,recall,forget,delta
from style import save,match,profile,adapt,benchmark,rank_gaps,diagnose
from project import dump,read_json

class Archive(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        ctx=patch.dict(os.environ,MUSERELAY_KB=str(self.root/'local.sqlite'))
        ctx.start()
        self.addCleanup(ctx.stop)
        self.item=dict(project='A',source='take1',topic='连读 生硬',action='试原短句')

    def test_private_scopes(self):
        learn(dict(self.item,feedback='不好',verdict='avoid'))
        learn(dict(self.item,scope='personal',feedback='可以',verdict='prefer'))
        learn(self.item)
        self.assertEqual(len(recall('连读','B')['project']),0)
        self.assertEqual(len(recall('连读','B')['personal']),1)
        self.assertEqual(len(recall('连读','A')['project']),1)
        self.assertEqual(len(recall('连读','A')['pending']),1)
        self.assertFalse(recall('连读','A',False)['personal'])

    def test_unsupported_claims(self):
        for patch_ in [dict(scope='general'),dict(verdict='prefer'),dict(scope='technical',verdict='measured')]:
            with self.assertRaises(ValueError):learn(dict(self.item,**patch_))

    def test_idempotent_delete(self):
        first=learn(self.item)
        self.assertFalse(learn(self.item)['created'])
        self.assertTrue(forget(first['id'])['removed'])
        self.assertFalse(recall('生硬','A')['pending'])

    def test_diff(self):
        self.assertEqual(delta(dict(lead=[1,2]),dict(lead=[1,3,4]))['lead']['changed'],2)

    def test_no_audio_stack(self):
        subprocess.run([sys.executable,'-c',"import api,sys;api.call('recall',{'request':'电流'});assert not {'numpy','scipy','music21','onnxruntime'} & sys.modules.keys()"],check=True,cwd=Path(__file__).parent)

    def prepare(self):
        if not Path(__file__).with_name('mr_style.exe' if os.name=='nt' else 'mr_style').exists():self.skipTest('build mr_style')
        for i in range(4):
            path=self.root/f'{i}.json'
            dump(path,dict(format=1,bpm=120,lead=[[0,60,.25,.7+i*.1],[.5,62+i,.3,1]]))
            save(dict(work=str(i),score=str(path),artist='AB'[i//2],tags=['synth']))

    def test_leave_one_out(self):
        self.prepare()
        self.assertEqual(benchmark(dict(tag='synth'))['total'],4)
        self.assertEqual(len(profile(dict(artist='A'))['works']),2)

    def test_match(self):
        self.prepare()
        hits=match(dict(score=str(self.root/'0.json'),exclude_work='1'))
        self.assertEqual({h['work'] for h in hits},{'2','3'})
        self.assertFalse(match(dict(score=str(self.root/'0.json'),role='mix')))

    def test_candidate(self):
        self.prepare()
        src=self.root/'0.json'
        dest=self.root/'new.json'
        req=dict(artist='B',score=str(src))
        self.assertEqual(adapt(req,dest)['status'],'unconfirmed')
        self.assertEqual([x[:3] for x in read_json(src)['lead']],[x[:3] for x in read_json(dest)['lead']])
        with self.assertRaises(FileExistsError):adapt(req,dest)

    def test_weighted_gap_ranking_and_scopes(self):
        # Same raw diff on phrasing (voice/phrase heavy) vs structure (section heavy)
        base={'phrasing':[0.2,0.2,0.2,0.2,0.2],'structure':[0.2]*8}
        ref={'phrasing':[0.4,0.2,0.2,0.2,0.2],'structure':[0.42]+[0.2]*7}
        voice_diag=rank_gaps(base,ref,scope='voice')
        section_diag=rank_gaps(base,ref,scope='section')
        self.assertEqual(voice_diag['gaps'][0]['dimension'],'phrasing')
        self.assertEqual(section_diag['gaps'][0]['dimension'],'structure')
        self.assertEqual(voice_diag['gaps'][0]['top_bins'][0]['index'],0)
        self.assertLess(voice_diag['gaps'][0]['top_bins'][0]['delta'],0)
        self.assertIn('不代表听感优胜',voice_diag['note'])
        with self.assertRaises(ValueError):rank_gaps(base,ref,scope='unknown')
        with self.assertRaises(ValueError):rank_gaps(base,ref,weights={'phrasing':-1})

    def test_style_diff_and_match_gaps(self):
        self.prepare()
        hits=match(dict(score=str(self.root/'0.json'),exclude_work='1',scope='phrase'))
        self.assertTrue(hits[0]['gaps'])
        self.assertEqual(hits[0]['scope'],'phrase')
        losses=[g['weighted_loss'] for g in hits[0]['gaps']]
        self.assertEqual(losses,sorted(losses,reverse=True))
        diag=diagnose(dict(score=str(self.root/'0.json'),artist='B',scope='section'))
        self.assertEqual(diag['status'],'diagnostic_only')
        self.assertEqual(diag['scope'],'section')
        self.assertEqual(diag['references'],['2','3'])
        inline=diagnose(dict(score=str(self.root/'0.json'),reference=dict(score=str(self.root/'3.json')),scope='voice'))
        self.assertEqual(inline['references'],['inline_reference'])
        self.assertTrue(inline['gaps'])
