"""Tests for file-mapped int8 quantized style vector index and retrieval."""
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import api
from project import dump
from style import save
from style_vectors import build_from_archive, calibrate_scale, quantize_int8, search_store, write_index


class StyleVectorStoreTests(unittest.TestCase):
    def test_calibrate_scale_uses_99_9_percentile_over_first_1000_vectors(self):
        vecs = [[0.5, -0.5] for _ in range(999)] + [[2.0, 2.0]] + [[999.0, 999.0]]
        # First 1000 vectors contain 1998 entries of 0.5 and 2 entries of 2.0; 1001st outlier (999.0) ignored.
        scale = calibrate_scale(vecs)
        self.assertLessEqual(scale, 2.0)
        self.assertGreaterEqual(scale, 0.5)
        qbytes, norm = quantize_int8([scale, -scale], scale)
        self.assertEqual(list(qbytes), [127, 129])  # 127 and -127 in unsigned byte view
        self.assertAlmostEqual(norm, math.sqrt(127 * 127 * 2), places=3)

    def test_mmap_int8_512d_write_and_search_without_audio_stack(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            idx_path = root / 'emb512.mrv1'
            # Build 512-dim orthogonal basis vectors
            v0 = [1.0 if i == 0 else 0.0 for i in range(512)]
            v1 = [1.0 if i == 1 else 0.0 for i in range(512)]
            v2 = [0.8 if i == 0 else (0.6 if i == 1 else 0.0) for i in range(512)]
            entries = [
                dict(id='a', work='w0', artist='A', role='lead'),
                dict(id='b', work='w1', artist='B', role='lead'),
                dict(id='c', work='w2', artist='A', role='lead'),
            ]
            info = write_index(idx_path, [v0, v1, v2], entries, partition='embed-512')
            self.assertEqual(info['dim'], 512)
            self.assertEqual(info['count'], 3)
            res = search_store(idx_path, v0, top_k=2, exclude_work='w0')
            self.assertEqual(res['hits'][0]['work'], 'w2')
            self.assertAlmostEqual(res['hits'][0]['cosine'], 0.8, delta=0.02)
            self.assertIn('不代表听感优胜', res['note'])

            # Verify style-search works via API with zero audio stack imported
            req = root / 'q.json'
            dump(req, dict(index=str(idx_path), vector=v0, top_k=2, exclude_work='w0'))
            code = f"import api,sys;r=api.call('style-search',{{'request':{str(req)!r}}});assert r['hits'][0]['work']=='w2';assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)

    def test_index_and_search_from_sqlite_style_archive(self):
        if not Path(__file__).with_name('mr_style.exe' if os.name == 'nt' else 'mr_style').exists():
            self.skipTest('build mr_style')
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with patch.dict(os.environ, MUSERELAY_KB=str(root / 'kb.sqlite')):
                for i in range(3):
                    sp = root / f'{i}.json'
                    dump(sp, dict(format=1, bpm=120, lead=[[0, 60 + i * 2, 0.25, 0.8 + i * 0.1], [0.5, 64 + i * 2, 0.3, 1.0]]))
                    save(dict(work=f'song_{i}', score=str(sp), artist='AB'[i % 2], role='lead'))
                idx_req = root / 'idx.json'
                dump(idx_req, dict(role='lead'))
                idx_file = root / 'lead.mrv1'
                built = api.call('style-index', dict(request=str(idx_req), out=str(idx_file)))
                self.assertEqual(built['count'], 3)
                self.assertTrue(built['dims_schema'])
                q_req = root / 'search.json'
                dump(q_req, dict(index=str(idx_file), score=str(root / '0.json'), top_k=2))
                res = api.call('style-search', dict(request=str(q_req)))
                # song_0 fingerprint is excluded automatically
                self.assertEqual(len(res['hits']), 2)
                self.assertNotIn('song_0', [h['work'] for h in res['hits']])
                with self.assertRaises(FileExistsError):
                    build_from_archive(dict(role='lead'), idx_file)


if __name__ == '__main__':
    unittest.main()
