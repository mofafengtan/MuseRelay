"""Synthetic evidence tests. No external I/O or listening claims."""

import tempfile
import unittest
from unittest.mock import patch

from study import Library, execute, score

CARD = {
    "hypothesis": "h",
    "condition": "condition",
    "counterexample": "counterexample",
    "intervention": "action",
    "experiment": "test",
}
SRC = {"origin": "lab1", "note": "one"}


class Study(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(tmp.name)
        self.uid = self.lib.add("test", [SRC, SRC])
        self.key = self.lib.propose(self.uid, CARD)

    def test_resume(self):
        with patch("study.ask", side_effect=[{"finding": "ok"}, CARD]) as m:
            execute(self.lib, self.uid, [], stop_after="research")
            self.lib.control(self.uid, "resume")
            self.assertEqual(execute(self.lib, self.uid, []), "awaiting_experiment")
            self.assertEqual(m.call_count, 2)
        self.assertEqual(len(self.lib.read()["sources"]), 1)

    def test_fail_closed(self):
        with (
            patch("study.ask", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            execute(self.lib, self.uid, [])
        job = self.lib.read()["jobs"][self.uid]
        self.assertEqual(job["state"], "uncertain")
        with self.assertRaises(ValueError):
            self.lib.control(self.uid, "resume")
        self.lib.control(
            self.uid, "resolve", receipt=job["pending"]["id"], confirmed="not_sent"
        )
        self.lib.control(self.uid, "resume")
        self.assertEqual(self.lib.read()["jobs"][self.uid]["calls"], 5)

    def test_budget(self):
        uid = self.lib.add("test", [SRC], calls=1)
        with patch("study.ask", return_value={"result": 1}):
            self.assertEqual(execute(self.lib, uid, []), "budget")
        self.assertEqual(self.lib.read()["jobs"][uid]["calls"], 0)

    def trial(self, f, level, purpose="blind", scene="sparse", dispute=False):
        self.lib.register(f, purpose, f)
        tid = self.lib.begin_trial(
            self.key, scene, level, f, "criterion", [f + "a", f + "b"]
        )
        for r in ("analysis", "listening", "production"):
            record = {
                "reviewer": r,
                "evidence": "simulated",
                "observation": "fixture",
                "heard": True,
                "improved": True,
                "coverage": {f + "a": [0, 12], f + "b": [0, 12]},
            }
            record["pass"] = not (dispute and r == "analysis")
            self.lib.review(tid, r, record)
        if dispute:
            with self.assertRaises(ValueError):
                self.lib.decide(tid, True, "reason")
            self.lib.decide(
                tid,
                True,
                "ok",
                {
                    "variable": "x",
                    "result": "yes",
                    "control": "a",
                    "evidence": "b",
                    "resolved": True,
                },
            )
        else:
            self.lib.decide(tid, True, "fixture")
        return tid

    def test_scope_and_regression(self):
        for scene in ("sparse", "dense"):
            self.trial("practice", "exercise", "training", scene)
            self.trial("one" + scene, "passage", "blind", scene)
            self.trial("two" + scene, "song", "blind", scene, True)
            with self.assertRaises(ValueError):
                self.lib.change(self.key, scene, "enable", "missing fixed")
            self.trial("base", "song", "fixed", scene)
            self.lib.change(self.key, scene, "enable", "verified")
        self.lib.change(self.key, "dense", "suspend", "counterexample")
        self.assertFalse(self.lib.recall("dense"))
        self.assertIn(self.key, self.lib.recall("sparse"))
        with self.assertRaises(ValueError):
            self.lib.change(self.key, "dense", "enable", "stale")
        self.assertFalse(self.lib.recall("unknown"))

    def test_blind(self):
        self.trial("a", "exercise")
        with self.assertRaises(ValueError):
            self.trial("a", "exercise")
        self.lib.register("a", "training", "remix")
        with self.assertRaises(ValueError):
            self.lib.register("a", "blind", "a")
        with self.assertRaises(ValueError):
            self.lib.register("other", "blind", "remix")
        self.assertEqual(self.lib.feedback("a", "quiet", True), "project")
        self.assertEqual(self.lib.feedback("a", "quiet", True), "project")
        self.lib.register("other", "training", "other")
        self.assertEqual(self.lib.feedback("other", "quiet", True), "personal")

    def test_missing_hearing(self):
        self.lib.register("a", "training", "a")
        tid = self.lib.begin_trial(
            self.key, "dense", "exercise", "a", "conditions", ["a", "b"]
        )
        with self.assertRaises(ValueError):
            self.lib.review(
                tid,
                "listening",
                {
                    "pass": True,
                    "reviewer": "X",
                    "observation": "?",
                    "evidence": "score",
                },
            )
        with self.assertRaises(ValueError):
            self.lib.decide(tid, True, "no reviews")

    def test_model_cannot_set_paths(self):
        raw = {
            "lead": [[1, 62, 0.2, 0.4], [0, 60, 0.5, 1]],
            "reply": [[1, 40, 0.5, 0.4]],
            "backing": "unsafe",
        }
        cfg = score(raw)
        self.assertNotIn("backing", cfg)
        self.assertEqual(cfg["lead"][0][0], 0)
        raw["lead"][0][2] = float("nan")
        with self.assertRaises(ValueError):
            score(raw)

    def test_lease(self):
        from study_resources import resources

        with (
            patch("study_resources.remote_client") as client,
            patch("study_resources.health", return_value="200"),
            patch("study_resources.remote") as remote,
        ):
            with resources({"node4": "dummy"}, 0):
                pass
            remote.assert_not_called()
            client.return_value.close.assert_called_once()

    def test_duplicate_exposure(self):
        self.trial("one", "exercise")
        self.lib.register("two", "blind", "two")
        with self.assertRaises(ValueError):
            self.lib.begin_trial(
                self.key, "sparse", "exercise", "two", "test", ["onea", "duplicate"]
            )

    def test_recover(self):
        with self.lib.edit("mock") as s:
            s["jobs"][self.uid].update(state="running", owner="test", until=0)
        self.lib.control(self.uid, "recover")
        self.assertEqual(self.lib.report()["jobs"][self.uid]["seconds"], 0)

    def test_run_and_host_review(self):
        from pathlib import Path

        import numpy as np
        from scipy.io import wavfile

        self.lib.configure(self.uid, "backing_db", -3)
        raw = {
            "lead": [[0, 60, 0.5, 0.6], [0.5, 64, 0.4, 0.5]],
            "reply": [[0.5, 47, 0.5, 0.4]],
        }
        with patch(
            "study.ask",
            side_effect=[{"observation": "test"}, CARD, raw, {"evidence": "score"}],
        ):
            self.assertEqual(execute(self.lib, self.uid, []), "awaiting_listening")
        path = Path(self.lib.read()["jobs"][self.uid]["mix_path"])
        rms = []
        for label in "AB":
            _, y = wavfile.read(path / (label + ".wav"))
            rms.append(np.mean(y.astype(float) ** 2) ** 0.5)
        self.assertAlmostEqual(rms[0], rms[1], delta=1)
        heard = {
            label: {
                "start": 0,
                "end": 1,
                "reviewer": "fixture",
                "observation": "synthetic",
            }
            for label in "AB"
        }
        self.lib.finish(self.uid, heard, "neither", "test")
        self.assertFalse(self.lib.recall("sparse"))
        with self.assertRaises(ValueError):
            self.lib.control(self.uid, "resume")

    def test_multi_job(self):
        from study import session

        other = self.lib.add("next", [SRC], mode="explore")
        with patch("study.ask", side_effect=[{"fact": "x"}, CARD, {"fact": "y"}]):
            r = session(self.lib, [other, self.uid], [], seconds=40, calls=3)
            self.assertEqual(r, {self.uid: "awaiting_experiment", other: "budget"})
        self.assertEqual(self.lib.read()["jobs"][other]["calls"], 5)
        self.assertGreater(self.lib.read()["jobs"][other]["seconds"], 800)

    def test_sources_do_not_leak(self):
        self.lib.add("private", [{"origin": "lab1", "note": "private"}])
        with patch("study.ask", return_value={"a": "b"}) as model:
            execute(self.lib, self.uid, [], stop_after="research")
            self.assertNotIn("private", model.call_args.args[1])

    def test_active_cannot_be_stolen(self):
        import time

        with self.lib.edit("fixture") as s:
            s["jobs"][self.uid].update(
                owner="owner", state="running", until=time.time() + 30
            )
        with self.assertRaises(ValueError):
            execute(self.lib, self.uid, [])
        with self.assertRaises(ValueError):
            self.lib.control(self.uid, "recover")
        self.lib.control(self.uid, "pause")
        self.assertTrue(self.lib.read()["jobs"][self.uid]["stop"])

    def test_experiment_replay(self):
        from study import render

        raw = {
            "lead": [[0, 60, 0.3, 0.5], [0.5, 64, 0.4, 0.5]],
            "reply": [[1.4, 59, 0.6, 0.3]],
        }
        with self.lib.edit("fixture") as s:
            s["jobs"][self.uid]["answers"]["score"] = raw
        target = self.lib.add("retest", [SRC])
        with self.lib.edit("fixture") as s:
            s["jobs"][target]["state"] = "awaiting_experiment"
        self.lib.configure(target, "reply_shift", -0.5)
        self.lib.reuse_score(target, self.uid)
        j = self.lib.read()["jobs"][target]
        results = render(self.lib.root, j["answers"]["score"], "new", j["experiment"])
        shifted, control = sorted(results.values(), key=lambda x: not x["candidate"])
        self.assertEqual(
            shifted["timing"]["lead_onsets"], control["timing"]["lead_onsets"]
        )
        self.assertLess(len(shifted["timing"]["gaps"]), len(control["timing"]["gaps"]))


class GatewayRouting(unittest.TestCase):
    def test_browser_separation(self):
        import json
        import subprocess
        import wave
        from pathlib import Path

        from study_provider import gateway

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.wav"
            with wave.open(str(src), "wb") as clip:
                clip.setparams((1, 2, 8000, 0, "NONE", ""))
                clip.writeframes(bytes(16000))
            calls = []

            def run(cmd, **kw):
                calls.append(cmd[1])
                if cmd[1] == "task":
                    data = {"active_task_ids": []}
                elif cmd[1] == "doctor":
                    data = {
                        "checks": [
                            {"name": k, "status": "pass"}
                            for k in (
                                "gateway",
                                "delegate_mode",
                                "cdp_connection",
                                "gemini_login",
                                "gemini_input",
                            )
                        ]
                    }
                elif cmd[1] == "workspace":
                    data = {"root": tmp, "fs_mode": "sandbox"}
                else:
                    payload = json.loads(kw["env"]["MR_REQUEST"])
                    self.assertEqual(len(payload["files"]), int("doctor" in calls))
                    data = {
                        "status": "completed",
                        "report": {"summary": '{"finding":"ok"}'},
                    }
                return subprocess.CompletedProcess(
                    cmd, 0, json.dumps(data).encode(), b""
                )

            with patch("study_provider.subprocess.run", side_effect=run):
                self.assertEqual(gateway(__file__, "test"), {"finding": "ok"})
                self.assertNotIn("doctor", calls)
                self.assertEqual(gateway(__file__, "test", [src]), {"finding": "ok"})
                self.assertIn("doctor", calls)


class FirefoxNeonListening(unittest.TestCase):
    def test_parse_json_reply(self):
        from study_provider import _parse_json_reply

        self.assertEqual(
            _parse_json_reply(['```json\n{"heard": true, "verdict": "A"}\n```']),
            {"heard": True, "verdict": "A"},
        )
        self.assertEqual(
            _parse_json_reply([], 'prefix {"heard": false} suffix'),
            {"heard": False},
        )
        with self.assertRaises(ValueError):
            _parse_json_reply(["not json"], "still not json")

    def test_firefox_neon_ab_and_agree_gate(self):
        import json
        from contextlib import contextmanager
        from pathlib import Path
        from types import SimpleNamespace

        from study_provider import firefox_neon

        with self.assertRaises(ValueError):
            firefox_neon(__file__, "listen", [])

        uploaded = []

        class FakeBiDi:
            def __init__(self, ws):
                self.context = None
                self.agree = ws.agree
                self.polls = 0

            def call(self, method, **params):
                if method == "browsingContext.getTree":
                    return {
                        "contexts": [
                            {
                                "context": "tab1",
                                "url": "https://gemini.google.com/app/testtab?hl=en",
                            }
                        ]
                    }
                if method == "browsingContext.locateNodes":
                    return {"nodes": [{"sharedId": "file-input"}]}
                if method == "input.setFiles":
                    uploaded.extend(params["files"])
                return {}

            def page(self, code):
                if "currently Neon" in code:
                    return True
                if "model-response').length" in code:
                    return 2
                if "input[type=file]" in code:
                    return True
                if "execCommand('insertText'" in code:
                    return True
                if "cw.includes" in code:
                    self.polls += 1
                    if self.agree:
                        return json.dumps(
                            {"btns": ["Agree"], "count": 2, "sent": True, "code": [], "txt": ""}
                        )
                    return json.dumps(
                        {
                            "btns": [],
                            "count": 3,
                            "sent": True,
                            "code": ['{"heard": true, "verdict": "A", "observations": {}}'],
                            "txt": "",
                        }
                    )
                return True

        def make_ff(agree=False):
            @contextmanager
            def fake_connect(*_a, **_kw):
                yield SimpleNamespace(agree=agree)

            return SimpleNamespace(
                connect=fake_connect,
                BiDi=FakeBiDi,
                wait_page=lambda *_a, **_kw: None,
            )

        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "secret_a.wav"
            b = Path(tmp) / "secret_b.wav"
            a.write_bytes(b"a")
            b.write_bytes(b"b")

            with (
                patch("study_provider._load_firefox_delegate", return_value=make_ff(False)),
                patch("study_provider._wrap_wav_to_mp4", return_value=12.0),
                patch("study_provider.time.sleep"),
            ):
                res = firefox_neon(__file__, "compare", [a, b], tab_url="testtab")
                self.assertEqual(res["heard"], True)
                self.assertEqual(res["verdict"], "A")
                self.assertEqual([Path(p).name for p in uploaded], ["clipA.mp4", "clipB.mp4"])

            with (
                patch("study_provider._load_firefox_delegate", return_value=make_ff(True)),
                patch("study_provider._wrap_wav_to_mp4", return_value=12.0),
                patch("study_provider.time.sleep"),
                self.assertRaisesRegex(RuntimeError, "human_action_required"),
            ):
                firefox_neon(__file__, "compare", [a], tab_url="testtab")
