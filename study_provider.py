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


def _load_firefox_delegate(binary):
    p = Path(binary).resolve(strict=True)
    script = p if p.name == "firefox_delegate.py" else p.parent / "scripts" / "firefox_delegate.py"
    spec = importlib.util.spec_from_file_location("mr_firefox", script)
    ff = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ff)
    return ff


def _wrap_wav_to_mp4(src, dest):
    """Strip WAV metadata and wrap audio into a pure-black MP4 for Gemini video upload."""
    import wave

    import imageio_ffmpeg as ffmpeg

    with wave.open(str(src), "rb") as f:
        rate = f.getframerate()
        frames = f.getnframes()
        require(rate > 0 and frames > 0, "empty audio")
        dur = frames / rate
        require(dur <= 600, "clip too long")
        params = f.getparams()
        pcm = f.readframes(frames)
    clean_wav = Path(dest).with_suffix(".wav")
    with wave.open(str(clean_wav), "wb") as w:
        w.setparams(params)
        w.writeframes(pcm)
    try:
        exe = ffmpeg.get_ffmpeg_exe()
        subprocess.run(
            [
                exe,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c=black:s=320x180:r=10:d={dur:.2f}",
                "-i",
                str(clean_wav),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-shortest",
                str(dest),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
    finally:
        clean_wav.unlink(missing_ok=True)
    return dur


def _parse_json_reply(code_blocks, fallback_text=""):
    for raw in code_blocks or ():
        s = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    text = (fallback_text or "").strip()
    start = text.find("{")
    end = text.rfind("}")
    if 0 <= start < end:
        obj = json.loads(text[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("expected structured JSON object from Neon")


def firefox_neon(binary, prompt, attachments=(), tab_url=None, timeout=360):
    """Blind audio listening via Firefox BiDi + Gemini Neon using pure-black MP4 containers.

    Never clicks Agree/Allow/Deny/Login prompts; fails closed if human confirmation is needed.
    """
    import secrets
    import tempfile

    require(1 <= len(attachments) <= 2, "one or two blind clips required")
    ff = _load_firefox_delegate(binary)
    tag = "MR-L-" + secrets.token_hex(4)

    with tempfile.TemporaryDirectory(prefix="mr-neon-") as temp:
        mp4s = []
        names = []
        for i, src in enumerate(attachments):
            name = f"clip{'AB'[i]}.mp4"
            dest = Path(temp) / name
            _wrap_wav_to_mp4(src, dest)
            mp4s.append(str(dest))
            names.append(name)

        full_prompt = (
            f"{tag}. Listen independently to the attached clip(s) ({', '.join(names)}). "
            "Describe only what you actually hear; do not infer from the picture. "
            "Return strict JSON inside a ```json code block. " + prompt
        )

        with ff.connect("ws://127.0.0.1:9383/session", proxy=None, open_timeout=8) as ws:
            c = ff.BiDi(ws)
            c.call("session.new", capabilities={"alwaysMatch": {"browserName": "firefox"}})
            try:
                if tab_url:
                    tree = c.call("browsingContext.getTree", maxDepth=0)["contexts"]
                    target = next(
                        (t["context"] for t in tree if tab_url in t.get("url", "")), None
                    )
                    require(target is not None, "Neon conversation tab not found")
                    c.context = target
                else:
                    c.navigate("https://gemini.google.com/app?hl=en")
                    ff.wait_page(
                        c,
                        "return !!editor() && buttons().some(b=>/open mode picker/i.test(label(b)))",
                        40,
                    )
                    if not c.page("return buttons().some(b=>/currently Neon$/i.test(label(b)))"):
                        c.page("buttons().find(b=>/open mode picker/i.test(label(b))).click()")
                        ff.wait_page(
                            c,
                            "const b=[...document.querySelectorAll('*')].filter(x=>visible(x)&&x.innerText?.trim()==='Neon').at(-1);if(b)b.click();return !!b",
                            15,
                        )
                        ff.wait_page(
                            c, "return buttons().some(b=>/currently Neon$/i.test(label(b)))", 15
                        )
                    time.sleep(1.0)

                require(
                    c.page(
                        "return buttons().some(b=>/currently Neon$/i.test(label(b))) "
                        "&& !buttons().some(b=>label(b)==='Stop response')"
                    ),
                    "Neon tab busy or not in Neon mode",
                )
                prev_count = int(
                    c.page("return document.querySelectorAll('model-response').length") or 0
                )

                if not c.page("return !!document.querySelector('input[type=file]')"):
                    c.page(
                        "const b=buttons().find(x=>/open upload file menu|add files|upload/i.test(label(x)));if(b)b.click();"
                    )
                    time.sleep(0.8)
                    c.page(
                        "const b=buttons().find(x=>/upload files?/i.test(label(x)));if(b)b.click();"
                    )
                    time.sleep(0.8)

                nodes = c.call(
                    "browsingContext.locateNodes",
                    context=c.context,
                    locator={"type": "css", "value": 'input[type="file"][accept*="video"]'},
                )["nodes"]
                if not nodes:
                    nodes = c.call(
                        "browsingContext.locateNodes",
                        context=c.context,
                        locator={"type": "css", "value": "input[type=file]"},
                    )["nodes"]
                require(bool(nodes), "file input not found")
                c.call(
                    "input.setFiles",
                    context=c.context,
                    element={"sharedId": nodes[-1]["sharedId"]},
                    files=mp4s,
                )

                need = len(mp4s)
                ff.wait_page(
                    c,
                    f"return [...document.querySelectorAll('uploader-file-preview')].filter(e=>visible(e)&&/\\d:\\d\\d/.test(e.innerText||'')).length >= {need} "
                    f"|| buttons().filter(b=>/remove|cancel file|delete/i.test(label(b))).length >= {need}",
                    90,
                )
                time.sleep(1.5)

                require(
                    c.page(
                        "const e=editor();e.focus();return document.execCommand('insertText',false,"
                        + json.dumps(full_prompt)
                        + ")"
                    ),
                    "prompt insertion failed",
                )
                ff.wait_page(
                    c,
                    "return editor().innerText.includes("
                    + json.dumps(tag)
                    + ") && buttons().some(b=>/^send( message| prompt)?$/i.test(label(b)) && !b.disabled)",
                    15,
                )
                c.page(
                    "buttons().find(b=>/^send( message| prompt)?$/i.test(label(b)) && !b.disabled).click()"
                )
                time.sleep(2.5)

                deadline = time.monotonic() + max(30, float(timeout))
                settled = 0
                while time.monotonic() < deadline:
                    state = json.loads(
                        c.page(
                            "const btns=buttons().map(label).filter(x=>/agree|allow once|stop response/i.test(x));"
                            "const resps=[...document.querySelectorAll('model-response')];"
                            "const last=resps.at(-1);"
                            "const code=last?[...last.querySelectorAll('code,pre')].map(e=>e.textContent):[];"
                            "const txt=last?last.innerText:'';"
                            "const cw=document.querySelector('chat-window')?.innerText||'';"
                            "return JSON.stringify({btns,count:resps.length,sent:cw.includes("
                            + json.dumps(tag)
                            + "),code,txt});"
                        )
                    )
                    if any(
                        "agree" in b.lower() or "allow once" in b.lower()
                        for b in state["btns"]
                    ):
                        raise RuntimeError(
                            "human_action_required: confirm video upload or permission in Firefox"
                        )
                    generating = any("stop response" in b.lower() for b in state["btns"])
                    if not generating and state["sent"] and state["count"] > prev_count:
                        settled += 1
                        if settled >= 2 or state["code"]:
                            return _parse_json_reply(state["code"], state["txt"])
                    else:
                        settled = 0
                    time.sleep(5)
                raise TimeoutError("Neon listening response timeout")
            finally:
                c.call("session.end")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["node4", "loopback", "gemlatch", "firefox_neon"])
    parser.add_argument("path")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--attach", action="append", default=[])
    parser.add_argument("--tab-url", default=None)
    parser.add_argument("--timeout", type=int, default=360)
    args = parser.parse_args()
    prompt = sys.stdin.buffer.read().decode("utf8")
    if args.provider == "node4":
        result = node4(args.path, prompt, args.launch)
    elif args.provider == "gemlatch":
        result = gateway(args.path, prompt, args.attach)
    elif args.provider == "firefox_neon":
        result = firefox_neon(
            args.path, prompt, args.attach, tab_url=args.tab_url, timeout=args.timeout
        )
    else:
        port = int(args.path)
        result = complete(
            f"http://127.0.0.1:{port}/v1/chat/completions", prompt, "local"
        )
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
