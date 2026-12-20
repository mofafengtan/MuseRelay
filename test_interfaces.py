"""Public interface and isolation checks with no private fixtures."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import api
from mcp_adapter import list_tools, call_tool
from project import normalize, revise
from worker import respond

CLI=str(Path(__file__).with_name('studio.py'))

class Interfaces(unittest.TestCase):
    def test_contract(self):
        listed=json.loads(subprocess.check_output([sys.executable,CLI,'tools']))
        self.assertEqual(listed,list_tools())
        self.assertEqual({item['name'] for item in listed},set(api.COMMANDS))
        for op in ['worker','tools','missing']:
            with self.assertRaises(ValueError):call_tool(op,{})

    def test_schema_errors(self):
        for args in [{},{'scores':[],'out':'test'},{'scores':['x'],'out':'test','dry_only':'false'},
                     {'scores':['x'],'out':'test','shell':'test'}]:
            with self.assertRaises(ValueError):call_tool('batch',args)

    def test_guide_no_audio(self):
        code="import api,sys;assert api.call('guide',{'request':'摇摆'});assert not {'numpy','scipy','parselmouth','engine'} & set(sys.modules)"
        subprocess.run([sys.executable,'-c',code],cwd=Path(CLI).parent,check=True)

    def test_project(self):
        old=dict(bpm=120,lead=[[0,64,.2,1]],room=.1)
        amended=revise(old,{'room':.2},'小调整',['lead'],'v1')
        self.assertEqual(amended['format'],1)
        self.assertNotIn('history',old)
        self.assertEqual(old['room'],.1)
        with self.assertRaises(ValueError):normalize(dict(old,format=2))

    def test_worker_roundtrip(self):
        obj={'id':3,'name':'guide','arguments':{'request':'摇摆'}}
        answers=subprocess.check_output([sys.executable,CLI,'worker'],input=b'bad json\n'+json.dumps(obj).encode()+b'\n')
        error,answer=map(json.loads,answers.splitlines())
        self.assertFalse(error['ok'])
        self.assertEqual(answer,dict(id=3,ok=True,result=call_tool('guide',obj['arguments'])))
        self.assertFalse(respond(b'null')['ok'])

    def test_worker_live_audio(self):
        import threading
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)/'take'
            score=Path(td)/'input.json'
            score.write_text(json.dumps(dict(lead=[[.1,62,.2,1]],timbre='bell',bpm=120)))
            with subprocess.Popen([sys.executable,CLI,'worker'],stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as proc:
                deadline=threading.Timer(25,proc.stdin.close)
                deadline.start()
                try:
                    for name,args in [('render',dict(score=str(score),out=str(folder),dry_only=True)),
                                      ('review',dict(folder=str(folder)))]:
                        proc.stdin.write(json.dumps(dict(name=name,arguments=args)).encode()+b'\n')
                        proc.stdin.flush()
                        response=json.loads(proc.stdout.readline())
                        self.assertFalse(proc.stdin.closed,'worker only answered after EOF')
                        self.assertTrue(response['ok'],response)
                    self.assertEqual(response['result']['notes'],1)
                finally:
                    deadline.cancel()
                    proc.stdin.close()
                self.assertEqual(proc.wait(timeout=8),0)

    def test_worker_idle(self):
        with subprocess.Popen([sys.executable,CLI,'worker','--idle','1'],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as proc:
            try:self.assertEqual(proc.wait(timeout=8),0)
            finally:
                if proc.poll() is None:proc.kill()

    def test_dry_review(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'take'
            path=Path(td)/'song.json'
            path.write_text(json.dumps(dict(lead=[[.1,62,.2,1]],timbre='bell',bpm=120)))
            call_tool('render',dict(score=str(path),out=str(out),dry_only=True))
            result=api.call('review',dict(folder=str(out)))
            self.assertNotIn('decoded MP3',result['evidence'])
            self.assertEqual(result['notes'],1)
            self.assertTrue(result['unchecked'])
            self.assertFalse((out/'mix.mp3').exists())

    def test_review_guidance(self):
        from evaluation import review
        evidence=dict(mode='measured_only',encoded={'full_scale_samples':0},notes=1,review=[[.1,'stretch']])
        report=review({},evidence)
        self.assertEqual(report['status'],'review')
        self.assertEqual(report['suggestions'][0]['id'],'stretch')
