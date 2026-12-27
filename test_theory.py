import unittest
import json
import tempfile
from pathlib import Path
from copy import deepcopy
from theory import evaluate, search, cards, BIND, TERMS, execute


def line(*keys):
    return [[i,k,.9,80] for i,k in enumerate(keys)]


class Theory(unittest.TestCase):
    def test_index(self):
        self.assertEqual(len(cards()),4315)
        self.assertFalse((set(BIND.values()) | set(TERMS.values()))-cards().keys())
        self.assertGreaterEqual(len(search('和声功能 属七和弦 声部进行 终止式 转调')),6)
        self.assertEqual(search('harmonic function')[0]['title'].lower(),'harmonic function')

    def test_every_tonic(self):
        for n in range(60,72):
            for mode,d in [('major',4),('minor',3)]:
                score=dict(tracks=dict(lead=line(n-1,n+1),alto=line(n+5,n+5)),
                           theory=dict(tonic_pc=n%12,mode=mode,v7=[['lead',0],['alto',0]],
                                       editable=['lead','alto']))
                before=deepcopy(score)
                report,out=evaluate(score,True)
                self.assertEqual(before,score)
                self.assertEqual(out['tracks']['alto'][1][1],n+d)
                self.assertEqual(out['tracks']['lead'][1][1],n)
                self.assertFalse(report['after'])
                self.assertFalse(evaluate(out,True)[0]['changes'])

    def test_lock(self):
        s=dict(lead=line(71,71),theory=dict(tonic_pc=0,mode='major',v7=[['lead',0]],
                                            editable=['lead'],locks=['lead.1']))
        self.assertEqual(evaluate(s,True)[1],s)

    def test_style(self):
        score=dict(tracks=dict(lead=line(67,69),bass=line(48,50)),theory=dict(voices=['bass','lead']))
        self.assertFalse(evaluate(score)[0]['before'])
        try:
            import music21
        except ImportError:
            self.skipTest('music21 extra')
        score['theory']['strict']=True
        self.assertEqual(evaluate(score)[0]['before'][0]['rule'],'parallel')

    def test_plan_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            execute(dict(intent='转调'),p/'plan')
            (p/'draft.json').write_text(json.dumps(dict(lead=line(60),idea='voice leading')))
            with self.assertRaises(ValueError):
                execute(dict(action='repair',score=p/'draft.json',plan=p/'plan/plan.json'),p/'out')
            self.assertFalse((p/'out').exists())

    def test_parameter_validation(self):
        base=dict(tracks=dict(lead=line(60,64,67,64,60,64,67,64),bass=line(48,55,48)))
        bad_specs=[
            dict(editable='lead'),
            dict(locks=['lead_1']),
            dict(locks=['lead.abc']),
            dict(motif_notes=True),
            dict(motif_notes=1),
            dict(sequence=[0,4,4]),
            dict(sequence=[0,4,4,1],scale=[0,2,4,5,7,9]),
            dict(fragment=[4,2]),
            dict(fragment=[-1,2]),
            dict(voices=['lead']),
            dict(voices=['lead','lead']),
            dict(voices=['missing','lead']),
            dict(strict='yes'),
            dict(v7=[['lead',0]]),
            dict(v7=[['missing',0]],tonic_pc=0,mode='major'),
            dict(pac=True,tonic_pc=0,mode='major'),
            dict(pac=True,tonic_pc=0,mode='major',bass='missing'),
        ]
        for spec in bad_specs:
            s=deepcopy(base)
            s['theory']=spec
            with self.assertRaises(ValueError,msg=f'expected ValueError for {spec}'):
                evaluate(s,True)
        with self.assertRaises(ValueError):
            execute(dict(action='audit'),Path(tempfile.gettempdir())/'unused')

    def test_multi_key_and_locked_voices(self):
        # G major (tonic_pc=7): sequence + V7->I + PAC, with locked alto voice & protected vocals
        g_scale=[7,9,11,0,2,4,6]
        score=dict(
            tracks=dict(
                lead=line(67,71,74,71, 67,71,74,71, 66,66),
                alto=line(60,60),
                bass=line(43,45,50,43),
                vocals=line(66,66),
            ),
            theory=dict(
                tonic_pc=7,mode='major',scale=g_scale,sequence=[0,4,4,1],
                bass='bass',pac=True,
                v7=[['lead',8],['alto',0],['vocals',0]],
                editable=['lead','vocals'],
                locks=['lead.5'],
            ),
        )
        report,out=evaluate(score,True)
        # lead.4->69, lead.5 locked(71), lead.6->76, lead.7->72, lead.9->67
        self.assertEqual(out['tracks']['lead'][4][1],69)
        self.assertEqual(out['tracks']['lead'][5][1],71)
        self.assertEqual(out['tracks']['lead'][6][1],76)
        self.assertEqual(out['tracks']['lead'][7][1],72)
        self.assertEqual(out['tracks']['lead'][9][1],67)
        # alto not in editable -> untouched; vocals protected -> untouched
        self.assertEqual(out['tracks']['alto'][1][1],60)
        self.assertEqual(out['tracks']['vocals'][1][1],66)
        remaining={(x['rule'],x['track'],x['index']) for x in report['after']}
        self.assertIn(('sequence','lead',5),remaining)
        self.assertIn(('resolution','alto',1),remaining)
        self.assertIn(('resolution','vocals',1),remaining)

        # F minor (tonic_pc=5): V7 seventh (Bb=70 -> Ab=68, -2 semitones) & leading tone (E=64 -> F=65, +1)
        fm=dict(
            tracks=dict(
                lead=line(64,64),
                alto=line(70,70),
                bass=line(48,41),
            ),
            theory=dict(
                tonic_pc=5,mode='minor',bass='bass',pac=True,
                v7=[['lead',0],['alto',0]],
                editable=['lead','alto'],
            ),
        )
        rep_fm,out_fm=evaluate(fm,True)
        self.assertEqual(out_fm['tracks']['lead'][1][1],65)
        self.assertEqual(out_fm['tracks']['alto'][1][1],68)
        self.assertFalse(rep_fm['after'])
