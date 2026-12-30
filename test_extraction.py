"""Small deterministic tests. No model download required."""
import sys,subprocess,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from scipy.io import wavfile
from alignment import path_ctc,ALPHABET
from extraction import distribute,extract
from project import read_json
from voice import SR
from audio_io import write_wave,write_silence

class ImportAudio(unittest.TestCase):
    def test_optional_modules(self):
        subprocess.run([sys.executable,'-c',
            "import api,engine,sys;assert not set(sys.modules).intersection(['onnxruntime','sentencepiece','kaldi_native_fbank','inference'])"],
            cwd=Path(__file__).parent,check=True)

    def test_byte_mapping(self):
        self.assertEqual(len(set(ALPHABET)),256)
        self.assertEqual(''.join(ALPHABET[i] for i in '的'.encode()),'ƎĽĥ')

    def test_repeated_character(self):
        probs=np.array([[0.,1.],[1.,0.],[0.,1.]])
        np.testing.assert_equal(path_ctc(probs,[1,1]),[1,2,3])
        with self.assertRaises(ValueError):path_ctc(probs[:2],[1,1])

    def test_ctc_skip(self):
        np.testing.assert_equal(path_ctc(np.array([[0,2,0],[0,0,2]]),[1,2]),[1,3])

    def test_rests(self):
        lead=[[0,60,.2,1],[.2,62,.2,1],[1,64,.2,1]]
        notes,labels=distribute(lead,['哈','米'],[])
        self.assertEqual(labels,['哈','','米'])
        self.assertEqual(notes,lead)

    def test_split(self):
        notes,labels=distribute([[0,60,.5,1]],list('哈哈'),[])
        self.assertEqual(labels,list('哈哈'))
        self.assertAlmostEqual(sum(e[2] for e in notes),.5)
        with self.assertRaises(ValueError):distribute([[0,60,.1,1]],list('哈哈'),[])

    def test_anchor(self):
        lead=[[i*.1,65,.1,1] for i in range(6)]
        _,labels=distribute(lead,['甲','乙'],[{},dict(start=.5,weak=False)])
        self.assertEqual(labels[-1],'乙')

    def test_solo(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            wavfile.write(p/'s.wav',SR,np.sin(np.arange(SR)*2*np.pi*330/SR).astype('f')*.1)
            req=dict(audio=str(p/'s.wav'),mode='solo',recognize=False,melody='praat',lyrics='哈基米')
            result=extract(req,p/'out')
            self.assertEqual(result['assigned'],3)
            self.assertEqual(read_json(p/'out/score.json')['text_tokens'],list('哈基米'))
            with self.assertRaises(FileExistsError):extract(req,p/'out')

    def test_low_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            wavfile.write(p/'s.wav',SR,np.ones(SR,'f')*.1)
            with patch('alignment.emissions',return_value=None),patch('alignment.decode_ctc',return_value=''),patch(
                'alignment.align',return_value=[dict(weak=True)]),patch('extraction.transcribe',return_value=[[0,60,.4,1]]):
                r=extract(dict(audio=p/'s.wav',mode='solo',melody='praat',lyrics='哈'),p/'out')
            self.assertEqual(r['weak'],1)
            self.assertIn('rhythm_fallback',r['flags'])

    def test_zero_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            y=np.zeros((44000,2),'f')
            write_wave(p/'x.wav',y+.1)
            write_wave(p/'ref.wav',y)
            self.assertTrue(write_silence(p/'new.wav',p/'x.wav',len(y)))
            self.assertEqual((p/'new.wav').read_bytes(),(p/'ref.wav').read_bytes())

    def test_separator_validation(self):
        from gpu_backend import split
        x=np.zeros((1024,2),'f')
        with self.assertRaises(ValueError):split(x,'auto','unknown')
        with self.assertRaises(ValueError):split(x,'bad','kim')

class CPUInference(unittest.TestCase):
    def test_hybrid_core_selection(self):
        from inference import _fast_cores
        import struct
        def cpu(idx,core,level=1,flags=0,group=0):
            return struct.pack('<IIIH6B12x',32,0,idx,group,idx,core,0,0,level,flags)
        fast=cpu(0,0)+cpu(1,0)+cpu(2,2)+cpu(3,2)
        data=fast+cpu(4,4,0)+cpu(5,5,flags=2)+cpu(6,6,flags=1)
        self.assertEqual(_fast_cores(data,127),(0,2,6))
        self.assertEqual(_fast_cores(cpu(0,0,flags=1)+cpu(1,0)+cpu(2,1,0),7),(1,))
        self.assertEqual(_fast_cores(data,32),())
        self.assertEqual(_fast_cores(data,2),(1,))
        for unsupported in (fast,data[:-1],data+cpu(0,0,group=1),bytes(32)):
            self.assertEqual(_fast_cores(unsupported,127),())

    def test_ort_cpu_options(self):
        import inference,os
        from unittest.mock import MagicMock
        ort=MagicMock()
        with patch.dict(sys.modules,onnxruntime=ort),patch.dict(os.environ,MUSERELAY_CPU_PROFILE='auto'):
            inference.session(Path(__file__),cpus=(0,2,4,6,8,10))
            opt=ort.SessionOptions.return_value
            self.assertTrue(opt.enable_cpu_mem_arena)
            self.assertFalse(opt.enable_mem_pattern)
            self.assertEqual(opt.intra_op_num_threads,6)
            opt.add_session_config_entry.assert_called_once_with(
                'session.intra_op_thread_affinities','3;5;7;9;11')
            self.assertEqual(ort.InferenceSession.call_args.kwargs['providers'],['CPUExecutionProvider'])
            os.environ['MUSERELAY_CPU_PROFILE']='legacy'
            ort.SessionOptions.return_value=MagicMock()
            inference.session(Path(__file__))
            opt=ort.SessionOptions.return_value
            self.assertFalse(opt.enable_cpu_mem_arena)
            self.assertLessEqual(opt.intra_op_num_threads,4)
            opt.add_session_config_entry.assert_not_called()

    def test_external_model_bypasses_tuning(self):
        import inference
        with patch('inference._performance_cpus',side_effect=AssertionError),patch('inference._separate') as call:
            model=object()
            inference.separate(None,model)
            call.assert_called_once_with(None,model)

    def test_small_hybrid_and_legacy_fallback(self):
        import inference,os
        with patch('inference._performance_cpus',return_value=(0,2)) as detect,patch(
                'inference.session') as session,patch('inference._separate'),patch.dict(
                os.environ,MUSERELAY_CPU_PROFILE='auto'):
            inference.separate(None)
            self.assertEqual(session.call_args.kwargs['cpus'],())
            os.environ['MUSERELAY_CPU_PROFILE']='legacy'
            inference.separate(None)
            self.assertEqual(session.call_args.kwargs['cpus'],())
            detect.assert_called_once()

    def test_analysis_budget(self):
        import os,inference
        with patch.dict(os.environ,MUSERELAY_CPU_PROFILE='auto'),patch(
                'os.process_cpu_count',return_value=8,create=True) as count:
            self.assertFalse(inference.parallel_analysis(SR*19))
            self.assertTrue(inference.parallel_analysis(SR*20))
            count.return_value=4
            self.assertFalse(inference.parallel_analysis(SR*30))
            count.return_value=20
            os.environ['MUSERELAY_CPU_PROFILE']='legacy'
            self.assertFalse(inference.parallel_analysis(SR*30))

    def test_concurrent_game_and_asr(self):
        from threading import Barrier
        rendezvous=Barrier(2,timeout=5)
        def game(x,lang):
            rendezvous.wait()
            return [[.1,60,.4,1]]
        def asr(x):
            rendezvous.wait()
        with tempfile.TemporaryDirectory() as tmp,patch(
                'inference.parallel_analysis',return_value=True),patch('inference.game',side_effect=game),patch(
                'alignment.emissions',side_effect=asr),patch('alignment.decode_ctc',return_value=''),patch(
                'extraction.evidence',return_value=1):
            root=Path(tmp)
            wavfile.write(root/'s.wav',SR,np.ones(SR,'f')*.1)
            report=extract(dict(audio=root/'s.wav',mode='solo',melody='game'),root/'out')
            self.assertEqual(report['melody'],'game')
            self.assertEqual(report['notes'],1)

    def test_game_missing_in_parallel(self):
        with tempfile.TemporaryDirectory() as tmp,patch(
                'inference.parallel_analysis',return_value=True),patch(
                'inference.game',side_effect=FileNotFoundError),patch(
                'alignment.emissions',return_value=None),patch('alignment.decode_ctc',return_value=''),patch(
                'extraction.transcribe',return_value=[[0,60,.4,1]]),patch('extraction.evidence',return_value=1):
            root=Path(tmp)
            wavfile.write(root/'s.wav',SR,np.ones(SR,'f')*.1)
            req=dict(audio=root/'s.wav',mode='solo')
            report=extract(req,root/'out')
            self.assertEqual(report['melody'],'praat')
            self.assertIn('game_unavailable',report['flags'])
            with self.assertRaises(FileNotFoundError):
                extract(dict(req,melody='game'),root/'fail')
            self.assertFalse((root/'fail').exists())

    def test_kim_pipeline_exact(self):
        import inference
        from concurrent.futures import ThreadPoolExecutor
        class Model:
            def __init__(self):self.count=0
            def run(self,_,inputs):
                z=inputs['input']
                assert z.shape==(1,4,3072,256) and z.flags.c_contiguous
                assert not z[:,:,:3].any()
                self.count+=1
                return [z*np.float32(self.count*.2)]
        x=np.random.default_rng(42).normal(size=(130007,2)).astype('f')
        serial=Model()
        reference=inference._separate(x,serial)
        parallel=Model()
        with ThreadPoolExecutor(max_workers=1) as pool:
            actual=inference._separate(x,parallel,pool)
        self.assertEqual(serial.count,3)
        self.assertEqual(serial.count,parallel.count)
        for a,b in zip(reference,actual):
            self.assertTrue(a.tobytes()==b.tobytes())

    def test_pipeline_raises_inference_error(self):
        import inference
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import Mock
        model=Mock()
        model.run.side_effect=RuntimeError('model failed')
        with ThreadPoolExecutor(max_workers=1) as pool,self.assertRaisesRegex(RuntimeError,'model failed'):
            inference._separate(np.zeros((128,2),'f'),model,pool)
        model.run.assert_called_once()
