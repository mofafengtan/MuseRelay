"""Local service supervision. Only trusted user settings select executables."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request


def comfy_install(env, cfg):
    setting = env.get('MUSERELAY_COMFYUI_DIR') or cfg.get('comfyui_dir')
    if not setting:
        return None
    root = Path(setting).expanduser()
    if not root.is_absolute() or str(root).startswith('\\\\'):
        return None
    python = root / ('venv/Scripts/python.exe' if os.name == 'nt' else 'venv/bin/python')
    if python.is_file() and (root / 'main.py').is_file():
        return root, python


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _get(url, timeout):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(url, timeout=timeout) as r:
        data = json.loads(r.read(4 * 1024 * 1024))
        if not isinstance(data, dict):
            raise ValueError('bad response')
        return data


def probe(endpoint, graph=None, timeout=2):
    """Distinguish a listening port, the right API and the requested model."""
    result = dict(online=False, ready=False)
    try:
        if graph is None:
            h = _get(endpoint + '/health', timeout)
            if type(h.get('ok')) is not bool:
                raise ValueError('unrecognized health response')
            ready = h['ok'] and h.get('model_ready') is True and h.get('loaded') is not False
            return dict(online=True, ready=ready, reason='ready' if ready else 'model_not_ready')
        stats = _get(endpoint + '/system_stats', timeout)
        if not isinstance(stats.get('system'), dict) or not isinstance(stats.get('devices'), list):
            raise ValueError('not ComfyUI')
        result['online'] = True
        for node in graph.values():
            name = node['class_type']
            info = _get(endpoint + '/object_info/' + urllib.parse.quote(name, safe=''), timeout)
            if name not in info:
                return dict(result, reason='missing_node', node=name)
            if name == 'CheckpointLoaderSimple':
                names = info[name]['input']['required']['ckpt_name'][0]
                if not isinstance(names, list) or node['inputs']['ckpt_name'] not in names:
                    return dict(result, reason='missing_checkpoint')
        return dict(online=True, ready=True, reason='ready')
    except urllib.error.HTTPError as e:
        return dict(result, reason='http_' + str(e.code))
    except urllib.error.URLError as e:
        return dict(result, reason='refused' if isinstance(e.reason, ConnectionRefusedError) else 'unreachable')
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return dict(result, reason='invalid_or_unavailable')


@contextmanager
def exclusive(path):
    """OS lock is released even if the client dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as f:
        try:
            if os.name == 'nt':
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('另一个 MuseRelay 任务正在启动服务或使用该浏览器，请稍后重试') from exc
        yield


def ensure_ace(url, graph, config_dir, install, start=True, timeout=120):
    state = probe(url, graph)
    if not start or state['reason'] != 'refused' or state['online']:
        return state
    endpoint = urllib.parse.urlsplit(url)
    if (endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', 'localhost')
            or endpoint.username is not None or endpoint.path or endpoint.query or endpoint.fragment
            or not endpoint.port or endpoint.port < 1024):
        return dict(state, reason='no_local_autostart')
    if not install:
        return dict(state, reason='comfyui_dir_required')
    root, python = install
    with exclusive(config_dir / 'ace-start.lock'):
        state = probe(url, graph)
        if state['online'] or state['reason'] != 'refused':
            return state
        log = config_dir / 'comfyui-start.log'
        with log.open('ab') as output:
            proc = subprocess.Popen(
                [str(python), 'main.py', '--listen', '127.0.0.1', '--port', str(endpoint.port),
                 '--disable-auto-launch', '--disable-all-custom-nodes'],
                cwd=root, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), start_new_session=os.name != 'nt')
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return dict(state, reason='startup_failed', log=str(log))
            state = probe(url, graph)
            if state['online']:
                return dict(state, started=True, pid=proc.pid)
            time.sleep(0.6)
        return dict(state, reason='startup_timeout', pid=proc.pid, log=str(log))
