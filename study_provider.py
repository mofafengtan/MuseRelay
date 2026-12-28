"""Trusted local connectors. No credential storage, shell commands from models, or auto approval."""

import argparse
import importlib.util
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from study import encode, require


def complete(endpoint, prompt, model):
    data = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": 2400,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        endpoint, encode(data).encode(), {"Content-Type": "application/json"}
    )
    net = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with net.open(req, timeout=180) as r:
        return json.loads(json.load(r)["choices"][0]["message"]["content"])


def remote_client(path):
    spec = importlib.util.spec_from_file_location("mr_transport", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.conn(4)


def remote(c, cmd):
    _, out, _err = c.exec_command(cmd, timeout=12)
    data = out.read().decode("utf8", "replace").strip()
    require(out.channel.recv_exit_status() == 0, "remote unavailable, busy or unowned")
    return data


# Fixed loopback endpoint. Only launch an explicitly selected, bounded instance.
START = """set -eu
cd "$HOME/llama-s70"
test -x ./llama-server
model=/mnt/sata/cold-nvme/models/Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf
test -r "$model"
! ss -ltn | grep -q ':18642 ' || exit 1
test "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | awk '{s+=$1}END{print s}')" = 0
umask 077
d=$(mktemp -d /tmp/mr-study.XXXXXXXX)
nohup timeout 900 ./llama-server -m "$model" -ngl 99 -c 8192 -np 1 -t 6 --host 127.0.0.1 --port 18642 >"$d/server.log" 2>&1 </dev/null 9>&- &
pid=$!
echo "$pid $(awk '{print $22}' /proc/$pid/stat)"
"""


def health(c):
    return remote(
        c,
        "curl -s --max-time 2 -o /dev/null -w '%{http_code}' http://127.0.0.1:18642/health || true",
    )


def node4(bridge, prompt, launch=False):
    if launch:
        from study_resources import engine

        with engine(bridge, time.time() + 300):
            return node4(bridge, prompt)
    c = remote_client(bridge)
    try:
        require(health(c) == "200", "node4 engine not ready")
        body = {
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "max_tokens": 2400,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_object"},
        }
        a, b, _ = c.exec_command(
            "curl --max-time 180 -fsS -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:18642/v1/chat/completions",
            timeout=190,
        )
        a.write(json.dumps(body) + "\n")
        a.channel.shutdown_write()
        return json.loads(json.loads(b.read())["choices"][0]["message"]["content"])
    finally:
        c.close()


def firefox_result(binary, task_id):
    """Recover a read-only response. Never submit another message or approve UI."""
    import re

    require(
        re.fullmatch(r"task_[0-9]{8}_[0-9]{6}_[a-zA-Z0-9]+", task_id), "bad task ID"
    )
    script = Path(binary).parent / "scripts" / "firefox_delegate.py"
    spec = importlib.util.spec_from_file_location("mr_firefox", script)
    ff = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ff)
    matched = []
    with ff.connect("ws://127.0.0.1:9383/session", proxy=None, open_timeout=6) as ws:
        c = ff.BiDi(ws)
        c.call("session.new", capabilities={"alwaysMatch": {"browserName": "firefox"}})
        try:
            for tab in c.call("browsingContext.getTree", maxDepth=0)["contexts"]:
                if not tab["url"].startswith("https://gemini.google.com/"):
                    continue
                c.context = tab["context"]
                text = c.page(
                    "const t=document.querySelector('chat-window')?.innerText||'';return t.includes("
                    + json.dumps(task_id)
                    + ")?t.slice(t.lastIndexOf("
                    + json.dumps(task_id)
                    + "),t.length):''"
                )
                for _, body in re.findall(
                    r"\[\[\[GL_RESULT_(\w+)\]\]\]\s*(.*?)\s*\[\[\[END_GL_RESULT_\1\]\]\]",
                    text or "",
                    re.DOTALL,
                ):
                    matched.append(json.loads(body))
        finally:
            c.call("session.end")
    require(len(matched) == 1 and isinstance(matched[0], dict), "ambiguous response")
    return {**matched[0], "_receipt": {"task_id": task_id, "status": "web_only"}}


def gateway(binary, prompt, attachments=()):
    """Only send caller-approved blind exports. Never attach a project directory."""
    binary = Path(binary).resolve(strict=True)

    def info(*args):
        r = subprocess.run(
            [str(binary), *args], capture_output=True, check=False, timeout=25
        )
        return json.loads(r.stdout.decode("utf-8-sig"))

    st = info("task", "status")
    require(
        not st.get("active_task_ids") and not st.get("active_task_id"), "gateway busy"
    )
    # Firefox BiDi bootstraps its own session. Only attachments need Chrome CDP.
    if attachments:
        checks = {
            r["name"]: r["status"] for r in info("doctor", "--format", "json")["checks"]
        }
        require(
            all(
                checks.get(k) == "pass"
                for k in [
                    "gateway",
                    "delegate_mode",
                    "cdp_connection",
                    "gemini_login",
                    "gemini_input",
                ]
            ),
            "browser or human action required",
        )
    ws = info("workspace", "get")
    require(ws["fs_mode"] == "sandbox", "restricted workspace required")
    root = Path(ws["root"]).resolve()
    import tempfile
    import wave

    with tempfile.TemporaryDirectory(dir=root, prefix="mr-listen-") as temp:
        args = []
        for i, src in enumerate(attachments):
            require(i < 2, "two blind files maximum")
            dest = Path(temp) / ("AB"[i] + ".wav")
            # Re-encode PCM only, discarding metadata and private file names.
            with wave.open(str(src), "rb") as f, wave.open(str(dest), "wb") as w:
                require(f.getnframes() <= f.getframerate() * 600, "clip too long")
                w.setparams(f.getparams())
                w.writeframes(f.readframes(f.getnframes()))
            args += ["--attach", str(dest)]
        # Use the installed dispatcher. Pass paths through a JSON payload, never through shell interpolation.
        script = binary.parent / "examples" / "dispatch-delegate.ps1"
        task = Path(temp) / "prompt.md"
        task.write_text(
            "No workspace access or changes. Use only this prompt and attached clips. "
            "Return strict JSON in report_task_done summary. " + prompt,
            encoding="utf8",
        )
        payload = {
            "script": str(script),
            "root": str(root),
            "task": str(task),
            "files": args[1::2],
        }
        import os

        command = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            (
                "$p=$env:MR_REQUEST | ConvertFrom-Json; $a=@($p.files); "
                "$env:PYTHONUTF8='1'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                "$extra=@{}; if($a.Count){$extra.Attach=$a; $extra.UseCdp=$true}; "
                "& $p.script -TargetDir $p.root -Mode new -Template recon @extra "
                "-TaskFile $p.task -TimeoutSec 240 -MaxStdoutBytes 16384; exit $LASTEXITCODE"
            ),
        ]
        run = subprocess.run(
            command,
            capture_output=True,
            check=False,
            timeout=300,
            env={**os.environ, "MR_REQUEST": json.dumps(payload)},
        )
        receipt = json.loads(run.stdout.decode("utf-8-sig"))
        if (
            not receipt.get("ok")
            and receipt.get("status") != "completed"
            and receipt.get("task_id")
        ):
            tid = receipt["task_id"]
            task = info("task", "status", tid)["task"]
            require(task["task_id"] == tid, "task mismatch")
            if task["status"] == "completed":
                receipt = task
            elif not attachments and task["status"] == "claimed":
                recovered = firefox_result(binary, tid)
                # Close only our own terminal, read-only web reply if no MCP call is running.
                current = info("task", "status")
                if (
                    current.get("active_task_ids") == [tid]
                    and current.get("in_flight_calls") == 0
                    and current["latest"]["task"]["status"] == "claimed"
                    and current["latest"]["task"]["task_id"] == tid
                ):
                    info("task", "cancel", tid)
                return recovered

        require(
            receipt.get("status") == "completed" or receipt.get("ok") is True,
            "unconfirmed result",
        )
        report = receipt.get("report") or receipt
        result = report.get("summary")
        if isinstance(result, str):
            result = json.loads(
                result.strip().removeprefix("```json").removesuffix("```").strip()
            )
        require(isinstance(result, dict), "expected structured summary")
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["node4", "loopback", "gemlatch"])
    parser.add_argument("path")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--attach", action="append", default=[])
    args = parser.parse_args()
    prompt = sys.stdin.buffer.read().decode("utf8")
    if args.provider == "node4":
        result = node4(args.path, prompt, args.launch)
    elif args.provider == "gemlatch":
        result = gateway(args.path, prompt, args.attach)
    else:
        port = int(args.path)
        result = complete(
            f"http://127.0.0.1:{port}/v1/chat/completions", prompt, "local"
        )
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
