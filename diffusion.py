"""Optional diffusion music backends: Lyria 4 (cloud), ACE-Step 1.5 (local ComfyUI), MiniMax-Music3 (LAN HTTP)."""
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from project import digest, dump, load, normalize, read_json

DEFAULT_MODEL = 'lyria-4'
LYRIA_MODELS = ('lyria-4', 'lyria-3.5', 'lyria-3-pro-preview', 'lyria-3-clip-preview')
MINIMAX_CLOUD_MODELS = ('music-3.0', 'music-2.6', 'music-2.5', 'music-cover')
LOCAL_BACKENDS = ('ace-step-1.5', 'minimax-music3')
BACKEND_ALIASES = {
    'acestep': 'ace-step-1.5',
    'ace-step': 'ace-step-1.5',
    'comfyui-ace-step-1.5': 'ace-step-1.5',
    'minimax': 'minimax-music3',
    'minimax-music-3': 'minimax-music3',
    'minimax-cloud': 'music-3.0',
    'minimax-api': 'music-3.0',
    'minimax-3.0': 'music-3.0',
}
SUPPORTED_MODELS = LYRIA_MODELS + MINIMAX_CLOUD_MODELS + LOCAL_BACKENDS
API_VERSION = 'v1beta'
REST_ENDPOINT = f'https://generativelanguage.googleapis.com/{API_VERSION}/interactions'
DEFAULT_MINIMAX_CLOUD_CN = 'https://api.minimaxi.com/v1/music_generation'
DEFAULT_MINIMAX_CLOUD_INTL = 'https://api.minimax.io/v1/music_generation'
DEFAULT_COMFYUI_URL = 'http://127.0.0.1:8188'
DEFAULT_MINIMAX_URL = 'http://192.168.3.13:8002'
DEFAULT_ACE_CHECKPOINT = 'ace_step_1.5_turbo_aio.safetensors'
DEFAULT_TIMEOUT_S = 300
KEY_FILE = 'local-gemini-key.txt'
MINIMAX_KEY_FILE = 'local-minimax-key.txt'
AUDIO_MIME_MAP = {
    '.wav': 'audio/wav',
    '.mp3': 'audio/mp3',
    '.ogg': 'audio/ogg_opus',
}
FORMAT_TO_MIME = {
    'wav': 'audio/wav',
    'mp3': 'audio/mp3',
    'flac': 'audio/flac',
    'audio/wav': 'audio/wav',
    'audio/mp3': 'audio/mp3',
    'audio/flac': 'audio/flac',
}
MIME_TO_EXT = {
    'audio/wav': '.wav',
    'audio/x-wav': '.wav',
    'audio/mp3': '.mp3',
    'audio/mpeg': '.mp3',
    'audio/flac': '.flac',
    'audio/x-flac': '.flac',
    'audio/ogg_opus': '.ogg',
}


def _direct_opener():
    # Bypass system HTTP proxies for local/LAN servers (e.g. 127.0.0.1:8188, 192.168.x.x).
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _normalize_backend(request):
    raw = str(request.get('model') or request.get('backend') or DEFAULT_MODEL).strip()
    return BACKEND_ALIASES.get(raw.lower(), raw)


def _read_key_file(path):
    if not path.is_file():
        return None
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        s = line.strip()
        if s and not s.startswith('#'):
            return s
    return None


def find_api_key(env=None, search_dirs=None):
    """Locate Gemini API key from env or gitignored local-gemini-key.txt (never logs value)."""
    env = os.environ if env is None else env
    for var in ('GEMINI_API_KEY', 'GOOGLE_API_KEY'):
        val = (env.get(var) or '').strip()
        if val:
            return val, f'env:{var}'
    dirs = search_dirs if search_dirs is not None else [Path(__file__).resolve().parent]
    for base in dirs:
        val = _read_key_file(Path(base) / KEY_FILE)
        if val:
            return val, f'file:{KEY_FILE}'
    return None, None


def find_minimax_api_key(env=None, search_dirs=None):
    """Locate MiniMax Cloud API key from env or gitignored local-minimax-key.txt (never logs value)."""
    env = os.environ if env is None else env
    val = (env.get('MINIMAX_API_KEY') or '').strip()
    if val:
        return val, 'env:MINIMAX_API_KEY'
    dirs = search_dirs if search_dirs is not None else [Path(__file__).resolve().parent]
    for base in dirs:
        val = _read_key_file(Path(base) / MINIMAX_KEY_FILE)
        if val:
            return val, f'file:{MINIMAX_KEY_FILE}'
    return None, None


def _resolve_minimax_cloud_endpoint(request=None, env=None):
    env = os.environ if env is None else env
    req = request or {}
    if req.get('endpoint'):
        url = str(req['endpoint']).strip().rstrip('/')
        return url if url.endswith('/music_generation') else f'{url}/v1/music_generation'
    if req.get('base_url'):
        url = str(req['base_url']).strip().rstrip('/')
        return url if url.endswith('/music_generation') else f'{url}/v1/music_generation'
    region = str(req.get('region') or env.get('MUSERELAY_MINIMAX_REGION') or '').strip().lower()
    if region in ('intl', 'global', 'io', 'us'):
        return DEFAULT_MINIMAX_CLOUD_INTL
    if env.get('MUSERELAY_MINIMAX_CLOUD_URL'):
        url = env['MUSERELAY_MINIMAX_CLOUD_URL'].strip().rstrip('/')
        return url if url.endswith('/music_generation') else f'{url}/v1/music_generation'
    return DEFAULT_MINIMAX_CLOUD_CN


def _probe_http(url, timeout=1.0):
    try:
        req = urllib.request.Request(url, method='GET')
        with _direct_opener().open(req, timeout=timeout) as r:
            return 200 <= r.status < 400
    except Exception:
        return False


def status(env=None, search_dirs=None, probe_local=False):
    """Report optional diffusion backend readiness without exposing secrets."""
    env = os.environ if env is None else env
    key, source = find_api_key(env=env, search_dirs=search_dirs)
    mm_key, mm_source = find_minimax_api_key(env=env, search_dirs=search_dirs)
    sdk = bool(importlib.util.find_spec('google.genai'))
    comfy_url = (env.get('MUSERELAY_COMFYUI_URL') or DEFAULT_COMFYUI_URL).rstrip('/')
    minimax_url = (env.get('MUSERELAY_MINIMAX_URL') or DEFAULT_MINIMAX_URL).rstrip('/')
    info = dict(
        default_model=DEFAULT_MODEL,
        supported_models=list(SUPPORTED_MODELS),
        sdk_installed=sdk,
        api_key_configured=bool(key),
        api_key_source=source,
        minimax_cloud_key_configured=bool(mm_key),
        minimax_cloud_key_source=mm_source,
        minimax_cloud_endpoint=_resolve_minimax_cloud_endpoint(env=env),
        transport='google-genai' if sdk else 'urllib-rest',
        api_version=API_VERSION,
        comfyui_url=comfy_url,
        minimax_url=minimax_url,
    )
    if probe_local:
        info['comfyui_online'] = _probe_http(f'{comfy_url}/system_stats')
        info['minimax_online'] = _probe_http(f'{minimax_url}/health')
    return info


def build_ace_workflow(request):
    """Build native ComfyUI API prompt graph for ACE-Step 1.5 Turbo AIO checkpoint."""
    prompt = str(request.get('prompt') or '').strip()
    lyrics = str(request.get('lyrics') or '').strip()
    if not prompt and not lyrics:
        raise ValueError('ace-step-1.5 请求必须提供 prompt 或 lyrics')
    duration = float(request.get('duration', 30.0))
    if not (2.0 <= duration <= 600.0):
        raise ValueError('duration 范围须在 2 至 600 秒')
    bpm = int(request.get('bpm', 120))
    if not (10 <= bpm <= 300):
        raise ValueError('bpm 范围须在 10 至 300')
    seed = int(request.get('seed', 42))
    steps = int(request.get('steps', 8))
    cfg = float(request.get('cfg', 1.0))
    shift = float(request.get('shift', 3.0))
    language = str(request.get('language', 'zh'))
    keyscale = str(request.get('keyscale', 'C major'))
    timesig = str(request.get('timesignature', '4'))
    ckpt = str(request.get('checkpoint', DEFAULT_ACE_CHECKPOINT))
    fmt = str(request.get('format', 'flac')).lower()
    if fmt not in ('flac', 'mp3', 'wav'):
        raise ValueError('ace-step-1.5 输出格式支持 flac / mp3 / wav')
    prefix = str(request.get('filename_prefix', 'muserelay/ace15'))
    save_node = (
        dict(class_type='SaveAudioMP3', inputs=dict(audio=['7', 0], filename_prefix=prefix, quality='320k'))
        if fmt == 'mp3'
        else dict(class_type='SaveAudio', inputs=dict(audio=['7', 0], filename_prefix=prefix))
    )
    return {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': ckpt}},
        '2': {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['1', 0], 'shift': shift}},
        '3': {
            'class_type': 'TextEncodeAceStepAudio1.5',
            'inputs': {
                'clip': ['1', 1],
                'tags': prompt,
                'lyrics': lyrics,
                'seed': seed,
                'bpm': bpm,
                'duration': duration,
                'timesignature': timesig,
                'language': language,
                'keyscale': keyscale,
                'generate_audio_codes': bool(request.get('generate_audio_codes', True)),
                'cfg_scale': float(request.get('lm_cfg_scale', 2.0)),
                'temperature': float(request.get('temperature', 0.85)),
                'top_p': float(request.get('top_p', 0.9)),
                'top_k': int(request.get('top_k', 0)),
                'min_p': float(request.get('min_p', 0.0)),
            },
        },
        '4': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['3', 0]}},
        '5': {'class_type': 'EmptyAceStep1.5LatentAudio', 'inputs': {'seconds': duration, 'batch_size': 1}},
        '6': {
            'class_type': 'KSampler',
            'inputs': {
                'model': ['2', 0],
                'positive': ['3', 0],
                'negative': ['4', 0],
                'latent_image': ['5', 0],
                'seed': seed,
                'steps': steps,
                'cfg': cfg,
                'sampler_name': str(request.get('sampler_name', 'euler')),
                'scheduler': str(request.get('scheduler', 'simple')),
                'denoise': 1.0,
            },
        },
        '7': {'class_type': 'VAEDecodeAudio', 'inputs': {'samples': ['6', 0], 'vae': ['1', 2]}},
        '8': save_node,
    }


def build_minimax_payload(request):
    """Build JSON payload for LAN/local MiniMax-Music3 HTTP serving endpoint."""
    prompt = str(request.get('prompt') or request.get('instructions') or '').strip()
    lyrics = str(request.get('lyrics') or '').strip()
    if not prompt and not lyrics:
        raise ValueError('minimax-music3 请求必须提供 prompt/instructions 或 lyrics')
    duration = float(request.get('duration', 30.0))
    if not (2.0 <= duration <= 300.0):
        raise ValueError('minimax-music3 duration 范围须在 2 至 300 秒')
    return dict(
        model='MiniMaxAI/MiniMax-Music3',
        instructions=prompt,
        lyrics=lyrics or '[Instrumental]',
        duration=duration,
        guidance_scale=float(request.get('guidance_scale', 1.7)),
        seed=int(request.get('seed', 42)),
        format=str(request.get('format', 'wav')).lower(),
    )


def build_minimax_cloud_payload(request, model='music-3.0'):
    """Build JSON payload for official MiniMax Cloud /v1/music_generation API."""
    prompt = str(request.get('prompt') or request.get('instructions') or '').strip()
    lyrics = str(request.get('lyrics') or '').strip()
    is_inst = bool(request.get('is_instrumental', False))
    if not prompt and not lyrics:
        raise ValueError(f'{model} 请求必须提供 prompt 或 lyrics')
    fmt = str(request.get('format', 'mp3')).strip().lower()
    if fmt not in ('mp3', 'wav'):
        raise ValueError(f'{model} 输出格式支持 mp3 / wav')
    sr = int(request.get('sample_rate', 44100))
    if sr not in (16000, 24000, 32000, 44100):
        raise ValueError('MiniMax sample_rate 仅支持 16000 / 24000 / 32000 / 44100')
    bitrate = int(request.get('bitrate', 256000))
    if bitrate not in (32000, 64000, 128000, 256000):
        raise ValueError('MiniMax bitrate 仅支持 32000 / 64000 / 128000 / 256000')
    out_fmt = str(request.get('output_format', 'hex')).strip().lower()
    if out_fmt not in ('hex', 'url'):
        raise ValueError('MiniMax output_format 仅支持 hex / url')

    body = dict(
        model=model,
        prompt=prompt,
        audio_setting=dict(sample_rate=sr, bitrate=bitrate, format=fmt),
        output_format=out_fmt,
    )
    if lyrics:
        body['lyrics'] = lyrics
    elif is_inst or model in ('music-3.0', 'music-2.6', 'music-2.5'):
        body['is_instrumental'] = True
    if request.get('lyrics_optimizer'):
        body['lyrics_optimizer'] = True
    return body


def build_payload(request):
    """Validate request JSON and build backend-specific payload (Lyria 4, MiniMax Cloud, ACE-Step 1.5, LAN MiniMax)."""
    if not isinstance(request, dict):
        raise ValueError('diffuse 请求须为 JSON 对象')
    model = _normalize_backend(request)
    if model not in SUPPORTED_MODELS:
        raise ValueError(f'不支持的扩散模型: {model}（可选 {", ".join(SUPPORTED_MODELS)}）')
    timeout_s = float(request.get('timeout_s', DEFAULT_TIMEOUT_S))
    if not (5.0 <= timeout_s <= 1200.0):
        raise ValueError('timeout_s 范围须在 5 至 1200 秒')

    if model == 'ace-step-1.5':
        endpoint = str(request.get('endpoint') or os.environ.get('MUSERELAY_COMFYUI_URL') or DEFAULT_COMFYUI_URL).rstrip('/')
        wf = build_ace_workflow(request)
        fmt = str(request.get('format', 'flac')).lower()
        return dict(model=model, prompt=wf), dict(timeout_s=timeout_s, endpoint=endpoint, output_mime=FORMAT_TO_MIME.get(fmt, 'audio/flac'), reference=None)

    if model == 'minimax-music3':
        endpoint = str(request.get('endpoint') or os.environ.get('MUSERELAY_MINIMAX_URL') or DEFAULT_MINIMAX_URL).rstrip('/')
        body = build_minimax_payload(request)
        fmt = body['format']
        if fmt not in ('wav', 'mp3'):
            raise ValueError('minimax-music3 输出格式支持 wav / mp3')
        return body, dict(timeout_s=timeout_s, endpoint=endpoint, output_mime=FORMAT_TO_MIME[fmt], reference=None)

    if model in MINIMAX_CLOUD_MODELS:
        endpoint = _resolve_minimax_cloud_endpoint(request)
        body = build_minimax_cloud_payload(request, model=model)
        fmt = body['audio_setting']['format']
        return body, dict(timeout_s=timeout_s, endpoint=endpoint, output_mime=FORMAT_TO_MIME[fmt], reference=None)

    prompt = str(request.get('prompt') or '').strip()
    lyrics = str(request.get('lyrics') or '').strip()
    if not prompt and not lyrics:
        raise ValueError('diffuse 请求必须提供 prompt 或 lyrics')
    full_text = prompt if not lyrics else (f'{prompt}\n\nLyrics:\n{lyrics}' if prompt else f'Lyrics:\n{lyrics}')

    fmt_raw = str(request.get('format', 'wav')).strip().lower()
    if fmt_raw not in ('wav', 'mp3', 'audio/wav', 'audio/mp3'):
        raise ValueError(f'不支持的输出格式: {fmt_raw}（可选 wav / mp3）')
    out_mime = FORMAT_TO_MIME[fmt_raw]

    ref_path = request.get('reference_audio')
    parts = [dict(type='text', text=full_text)]
    ref_meta = None
    if ref_path:
        if not request.get('confirm_upload', False):
            raise ValueError('上传本地参考音频到外部 Lyria 接口需显式设置 confirm_upload=true（且仅支持纯器乐参考）')
        p = Path(ref_path).resolve(strict=True)
        mime = AUDIO_MIME_MAP.get(p.suffix.lower())
        if not mime:
            raise ValueError(f'参考音频格式不支持: {p.suffix}（仅支持 .wav / .mp3 / .ogg）')
        raw = p.read_bytes()
        parts.append(dict(type='audio', mime_type=mime, data=base64.b64encode(raw).decode('ascii')))
        ref_meta = dict(path=str(p), mime_type=mime, bytes=len(raw))

    body = dict(
        model=model,
        input=parts if len(parts) > 1 else full_text,
        response_format=dict(type='audio', mime_type=out_mime),
    )
    prev_id = request.get('previous_interaction_id')
    if prev_id:
        if not isinstance(prev_id, str) or not prev_id.strip():
            raise ValueError('previous_interaction_id 须为非空字符串')
        body['previous_interaction_id'] = prev_id.strip()
    if 'seed' in request and request['seed'] is not None:
        seed = request['seed']
        if type(seed) is not int or seed < 0:
            raise ValueError('seed 须为非负整数')
        body['generation_config'] = dict(seed=seed)

    return body, dict(timeout_s=timeout_s, endpoint=REST_ENDPOINT, output_mime=out_mime, reference=ref_meta)


def _download_audio_uri(uri, api_key=None, timeout_s=120):
    headers = {}
    if api_key and 'googleapis.com' in urllib.parse.urlparse(uri).netloc:
        headers['x-goog-api-key'] = api_key
    req = urllib.request.Request(uri, headers=headers, method='GET')
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')[:500]
        raise RuntimeError(f'Lyria 音频 URI 下载失败 HTTP {exc.code}: {detail}') from exc


def _extract_result(resp, api_key=None):
    """Normalize either google.genai.interactions.Interaction or REST JSON dict."""
    if isinstance(resp, dict):
        interaction_id = resp.get('id') or resp.get('interaction_id')
        st = resp.get('status')
        out_text = resp.get('output_text')
        audio = resp.get('output_audio')
        if not audio and isinstance(resp.get('outputs'), list):
            for part in resp['outputs']:
                if isinstance(part, dict) and part.get('type') == 'audio':
                    audio = part
                elif isinstance(part, dict) and part.get('type') == 'text' and not out_text:
                    out_text = part.get('text')
        if (not audio or not out_text) and isinstance(resp.get('steps'), list):
            text_parts = []
            for step in reversed(resp['steps']):
                if not isinstance(step, dict):
                    continue
                step_type = step.get('type')
                if step_type == 'user_input':
                    break
                if step_type != 'model_output':
                    continue
                content = step.get('content')
                if not isinstance(content, list):
                    continue
                for item in reversed(content):
                    if not isinstance(item, dict):
                        continue
                    item_type = item.get('type')
                    if item_type == 'audio' and audio is None:
                        audio = item
                    elif item_type == 'text' and not out_text:
                        t = item.get('text')
                        if isinstance(t, str):
                            text_parts.append(t)
            if not out_text and text_parts:
                out_text = ''.join(reversed(text_parts))
        errors = resp.get('errors')
        if isinstance(audio, dict):
            audio_data = audio.get('data')
            mime = audio.get('mime_type') or audio.get('mimeType')
            sr = audio.get('sample_rate') or audio.get('sampleRate')
            ch = audio.get('channels')
            uri = audio.get('uri')
        else:
            audio_data = mime = sr = ch = uri = None
    else:
        interaction_id = getattr(resp, 'id', None) or getattr(resp, 'interaction_id', None)
        st = getattr(resp, 'status', None)
        out_text = getattr(resp, 'output_text', None)
        errors = getattr(resp, 'errors', None)
        audio = getattr(resp, 'output_audio', None)
        audio_data = getattr(audio, 'data', None) if audio is not None else None
        mime = getattr(audio, 'mime_type', None) if audio is not None else None
        sr = getattr(audio, 'sample_rate', None) if audio is not None else None
        ch = getattr(audio, 'channels', None) if audio is not None else None
        uri = getattr(audio, 'uri', None) if audio is not None else None

    if errors:
        raise RuntimeError(f'Lyria 接口返回错误: {errors}')
    if audio_data:
        if isinstance(audio_data, bytes):
            raw_bytes = audio_data
        elif isinstance(audio_data, str):
            raw_bytes = base64.b64decode(audio_data)
        else:
            raise RuntimeError('未知的音频数据载荷类型')
    elif isinstance(uri, str) and uri.startswith(('http://', 'https://')):
        raw_bytes = _download_audio_uri(uri, api_key=api_key)
    else:
        raise RuntimeError(f'Lyria 响应未包含内联音频数据（status={st!r}, uri={uri!r}）')
    return dict(
        interaction_id=interaction_id,
        status=str(st) if st is not None else 'completed',
        output_text=out_text,
        mime_type=mime or 'audio/mp3',
        sample_rate=sr,
        channels=ch,
        audio_bytes=raw_bytes,
    )


def _call_sdk(api_key, body, timeout_s):
    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(api_version=API_VERSION, timeout=int(timeout_s * 1000)),
    )
    return client.interactions.create(api_version=API_VERSION, timeout=timeout_s, **body)


def _call_rest(api_key, body, timeout_s):
    req = urllib.request.Request(
        REST_ENDPOINT,
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'x-goog-api-key': api_key,
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')[:500]
        raise RuntimeError(f'Lyria REST 请求失败 HTTP {exc.code}: {detail}') from exc


def _call_comfyui(endpoint, workflow, timeout_s):
    opener = _direct_opener()
    req = urllib.request.Request(
        f'{endpoint}/prompt',
        data=json.dumps({'prompt': workflow}).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with opener.open(req, timeout=30) as resp:
            queued = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')[:500]
        raise RuntimeError(f'ComfyUI /prompt 失败 HTTP {exc.code}: {detail}') from exc
    prompt_id = queued.get('prompt_id')
    if not prompt_id:
        raise RuntimeError(f'ComfyUI 未返回 prompt_id: {queued}')

    deadline = time.monotonic() + timeout_s
    audio_info = None
    while time.monotonic() < deadline:
        with opener.open(f'{endpoint}/history/{prompt_id}', timeout=15) as resp:
            hist = json.loads(resp.read().decode('utf-8'))
        item = hist.get(prompt_id)
        if item:
            st = item.get('status', {})
            if st.get('status_str') == 'error':
                raise RuntimeError(f'ComfyUI 执行失败: {st}')
            for out_node in item.get('outputs', {}).values():
                audios = out_node.get('audio') or out_node.get('audios')
                if audios:
                    audio_info = audios[0]
                    break
            if audio_info:
                break
        time.sleep(0.5)
    if not audio_info:
        raise RuntimeError(f'ComfyUI 等待超时（>{timeout_s}s）或未产出音频（prompt_id={prompt_id}）')

    query = urllib.parse.urlencode({
        'filename': audio_info['filename'],
        'subfolder': audio_info.get('subfolder', ''),
        'type': audio_info.get('type', 'output'),
    })
    with opener.open(f'{endpoint}/view?{query}', timeout=60) as resp:
        audio_bytes = resp.read()
    ext = Path(audio_info['filename']).suffix.lower() or '.flac'
    mime = {'.wav': 'audio/wav', '.mp3': 'audio/mp3', '.flac': 'audio/flac'}.get(ext, 'audio/flac')
    return dict(
        interaction_id=prompt_id,
        status='completed',
        output_text=None,
        mime_type=mime,
        sample_rate=48000,
        channels=2,
        audio_bytes=audio_bytes,
    )


def _call_minimax_http(endpoint, body, timeout_s):
    opener = _direct_opener()
    req = urllib.request.Request(
        f'{endpoint}/generate',
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            ctype = (resp.headers.get('Content-Type') or '').lower()
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')[:500]
        raise RuntimeError(f'MiniMax-Music3 服务请求失败 HTTP {exc.code}: {detail}') from exc
    if 'application/json' in ctype:
        data = json.loads(raw.decode('utf-8'))
        b64 = data.get('audio_base64') or (data.get('output_audio') or {}).get('data')
        if not b64:
            raise RuntimeError(f'MiniMax-Music3 响应缺少音频数据: {data}')
        return dict(
            interaction_id=data.get('id'),
            status=data.get('status', 'completed'),
            output_text=data.get('output_text'),
            mime_type=data.get('mime_type', 'audio/wav'),
            sample_rate=data.get('sample_rate', 44100),
            channels=data.get('channels', 2),
            audio_bytes=base64.b64decode(b64),
        )
    mime = 'audio/mp3' if 'mpeg' in ctype or 'mp3' in ctype else 'audio/wav'
    return dict(
        interaction_id=None,
        status='completed',
        output_text=None,
        mime_type=mime,
        sample_rate=44100,
        channels=2,
        audio_bytes=raw,
    )


def _call_minimax_cloud(api_key, endpoint, body, timeout_s):
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}',
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            result = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')[:500]
        raise RuntimeError(f'MiniMax 云端 API 请求失败 HTTP {exc.code}: {detail}') from exc
    base_resp = result.get('base_resp') or {}
    if base_resp.get('status_code', 0) != 0:
        raise RuntimeError(
            f"MiniMax 云端 API 错误 ({base_resp.get('status_code')}): {base_resp.get('status_msg')} (trace_id={result.get('trace_id')})"
        )
    data = result.get('data') or {}
    audio_field = data.get('audio') or result.get('audio')
    if not audio_field or not isinstance(audio_field, str):
        raise RuntimeError(f'MiniMax 云端响应未包含音频数据: {result}')
    if audio_field.startswith(('http://', 'https://')):
        with urllib.request.urlopen(audio_field, timeout=120) as aresp:
            audio_bytes = aresp.read()
    else:
        audio_bytes = bytes.fromhex(audio_field)
    extra = result.get('extra_info') or {}
    fmt = (body.get('audio_setting') or {}).get('format', 'mp3')
    return dict(
        interaction_id=result.get('trace_id'),
        status='completed',
        output_text=None,
        mime_type=FORMAT_TO_MIME.get(fmt, 'audio/mp3'),
        sample_rate=extra.get('music_sample_rate') or (body.get('audio_setting') or {}).get('sample_rate', 44100),
        channels=extra.get('music_channel', 2),
        audio_bytes=audio_bytes,
    )


def generate(request, out, transport=None):
    """Generate or multi-turn edit an audio asset via Lyria 4, MiniMax Cloud, local ComfyUI ACE-Step 1.5, or LAN MiniMax."""
    model = _normalize_backend(request)
    body, meta = build_payload(request)
    st = status()
    if request.get('dry_run', False):
        redacted = dict(body)
        if isinstance(redacted.get('input'), list):
            redacted['input'] = [
                (dict(p, data=f'<base64:{len(p["data"])} chars>') if p.get('type') == 'audio' else p)
                for p in redacted['input']
            ]
        ready = (
            True if model in LOCAL_BACKENDS
            else (st['minimax_cloud_key_configured'] if model in MINIMAX_CLOUD_MODELS else st['api_key_configured'])
        )
        return dict(
            dry_run=True,
            ready=ready,
            backend_status=st,
            endpoint=meta['endpoint'],
            timeout_s=meta['timeout_s'],
            request_preview=redacted,
            reference=meta['reference'],
            note='dry_run 仅校验请求与环境就绪度，未联网、未写入文件',
        )

    out_dir = Path(out).resolve()
    if out_dir.exists():
        raise FileExistsError(out_dir)

    if model == 'ace-step-1.5':
        chosen = 'comfyui-http'
        key_source = None
        parsed = _call_comfyui(meta['endpoint'], body['prompt'], meta['timeout_s'])
    elif model == 'minimax-music3':
        chosen = 'minimax-http'
        key_source = None
        parsed = _call_minimax_http(meta['endpoint'], body, meta['timeout_s'])
    elif model in MINIMAX_CLOUD_MODELS:
        mm_key, key_source = find_minimax_api_key()
        if not mm_key:
            raise RuntimeError(
                f'未找到 MiniMax API Key：请设置环境变量 MINIMAX_API_KEY，或在技能目录创建被忽略的 {MINIMAX_KEY_FILE}'
            )
        chosen = 'minimax-cloud-rest'
        parsed = _call_minimax_cloud(mm_key, meta['endpoint'], body, meta['timeout_s'])
    else:
        api_key, key_source = find_api_key()
        if not api_key:
            raise RuntimeError(
                f'未找到 Gemini API Key：请设置环境变量 GEMINI_API_KEY / GOOGLE_API_KEY，或在技能目录创建被忽略的 {KEY_FILE}（Lyria 4 需付费层 Key）'
            )
        chosen = transport or st['transport']
        if chosen == 'google-genai':
            raw_resp = _call_sdk(api_key, body, meta['timeout_s'])
        elif chosen == 'urllib-rest':
            raw_resp = _call_rest(api_key, body, meta['timeout_s'])
        else:
            raise ValueError(f'未知传输方式: {chosen}')
        parsed = _extract_result(raw_resp, api_key=api_key)

    ext = MIME_TO_EXT.get(str(parsed['mime_type']).lower(), '.wav' if 'wav' in meta['output_mime'] else '.mp3')
    out_dir.mkdir(parents=True, exist_ok=False)
    audio_path = out_dir / f'generated{ext}'
    audio_path.write_bytes(parsed['audio_bytes'])
    sha = hashlib.sha256(parsed['audio_bytes']).hexdigest()

    api_ver = (
        'comfyui' if model == 'ace-step-1.5'
        else ('minimax-http' if model == 'minimax-music3'
              else ('v1/music_generation' if model in MINIMAX_CLOUD_MODELS else API_VERSION))
    )
    record = dict(
        provenance='local_diffusion_asset' if model in LOCAL_BACKENDS else 'external_diffusion_asset',
        editable_score=False,
        model=model,
        api_version=api_ver,
        endpoint=meta['endpoint'],
        transport=chosen,
        key_source=key_source,
        interaction_id=parsed['interaction_id'],
        previous_interaction_id=body.get('previous_interaction_id'),
        status=parsed['status'],
        mime_type=parsed['mime_type'],
        sample_rate=parsed['sample_rate'],
        channels=parsed['channels'],
        audio_file=audio_path.name,
        bytes=len(parsed['audio_bytes']),
        sha256=sha,
        output_text=parsed['output_text'],
        reference=meta['reference'],
        next_step_hint='可将生成音频用作 backing 伴奏，或经 extract 分离/扒谱后再进入谱面精修；由主模型结合实听与 judge/review 完成评审',
    )
    dump(out_dir / 'diffusion.json', record)
    return dict(folder=str(out_dir), audio_path=str(audio_path), **record)


def _parse_output_text_meta(text):
    """Extract optional title, bpm, and plain lyric lines from Lyria/diffusion output_text."""
    if not isinstance(text, str) or not text.strip():
        return dict(title=None, bpm=None, lyrics='')
    title = None
    bpm = None
    lyric_lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith('# ') and title is None:
            title = line[2:].strip()
            continue
        if line.startswith('#'):
            continue
        if line.startswith('>'):
            m = re.search(r'\bbpm\s*:\s*(\d{2,3}(?:\.\d+)?)', line, re.I)
            if m and bpm is None:
                val = float(m.group(1))
                if 45 <= val <= 210:
                    bpm = int(val) if val.is_integer() else round(val, 2)
            continue
        if re.match(r'^\[[^\]]+\]$', line):
            continue
        lyric_lines.append(line)
    return dict(title=title, bpm=bpm, lyrics='\n'.join(lyric_lines))


def _resolve_diffusion_source(source):
    if not source or not isinstance(source, str):
        raise ValueError('diffuse-to-score 需要非空 source（扩散输出目录或音频文件路径）')
    p = Path(source).expanduser().resolve(strict=True)
    diff_meta = {}
    if p.is_dir():
        meta_path = p / 'diffusion.json'
        if not meta_path.is_file():
            raise FileNotFoundError(f'目录中未找到 diffusion.json: {p}')
        diff_meta = read_json(meta_path)
        audio_name = diff_meta.get('audio_file')
        if not audio_name:
            raise ValueError(f'diffusion.json 缺少 audio_file 字段: {meta_path}')
        audio_path = (p / audio_name).resolve(strict=True)
    else:
        if p.suffix.lower() not in ('.wav', '.mp3', '.flac', '.ogg', '.m4a'):
            raise ValueError(f'不支持的音频文件格式: {p.suffix}')
        audio_path = p
        sib = p.parent / 'diffusion.json'
        if sib.is_file():
            cand = read_json(sib)
            if isinstance(cand, dict) and cand.get('audio_file') == p.name:
                diff_meta = cand
    parsed_meta = _parse_output_text_meta(diff_meta.get('output_text'))
    return audio_path, diff_meta, parsed_meta


def to_score(request, out):
    """Bridge a diffusion output directory or audio asset into an editable format 1 MuseRelay score."""
    if not isinstance(request, dict):
        raise ValueError('diffuse-to-score 请求须为 JSON 对象')
    mode = str(request.get('mode', 'backing')).strip().lower()
    if mode not in ('backing', 'extract'):
        raise ValueError('mode 仅支持 backing 或 extract')

    audio_path, diff_meta, parsed_meta = _resolve_diffusion_source(request.get('source'))
    if 'bpm' in request and request['bpm'] is not None:
        bpm = float(request['bpm'])
        if not 45 <= bpm <= 210:
            raise ValueError('bpm 范围为 45–210')
        bpm = int(bpm) if bpm.is_integer() else round(bpm, 2)
    else:
        bpm = parsed_meta['bpm'] or 120

    idea = str(request.get('idea') or parsed_meta['title'] or f"Diffusion ({diff_meta.get('model') or audio_path.stem})").strip()
    if 'lyrics' in request and request['lyrics'] is not None:
        lyrics = str(request['lyrics']).strip()
    elif request.get('auto_lyrics', True):
        lyrics = parsed_meta['lyrics']
    else:
        lyrics = ''

    provenance = dict(
        model=diff_meta.get('model'),
        interaction_id=diff_meta.get('interaction_id'),
        audio_path=str(audio_path),
        sha256=diff_meta.get('sha256'),
        bridge_mode=mode,
    )

    if request.get('dry_run', False):
        return dict(
            dry_run=True,
            mode=mode,
            source_audio=str(audio_path),
            bpm=bpm,
            idea=idea,
            lyrics_detected=bool(lyrics),
            lyrics_preview=lyrics[:120],
            render=bool(request.get('render', False)),
            source_diffusion=provenance,
            note='dry_run 仅校验扩散源与桥接计划，未加载音频模型、未写入文件',
        )

    out_dir = Path(out).resolve()
    if out_dir.exists():
        raise FileExistsError(out_dir)

    if mode == 'backing':
        if request.get('midi'):
            import engine
            idea_for_plan = idea if re.search(r'\d{2,3}\s*bpm', idea, re.I) else f'{idea} {bpm} bpm'
            midi_arg = Path(request['midi']).resolve(strict=True)
            score = engine.plan(idea_for_plan, midi_arg, request.get('sample', ()), str(audio_path))
            if request.get('words'):
                from craft import fit_words
                words_val = read_json(request['words']) if isinstance(request['words'], str) else request['words']
                fit_words(score, words_val)
            for k in ('lead_db', 'backing_db', 'room', 'timbre'):
                if k in request and request[k] is not None:
                    score[k] = request[k]
        else:
            lead = request.get('lead')
            if not lead:
                beat = 60.0 / bpm
                lead = [[round(i * beat, 6), 60, round(beat * 0.8, 6), 0.5] for i in range(4)]
                provenance['lead_is_placeholder'] = True
            score = normalize(dict(
                format=1,
                idea=idea,
                bpm=bpm,
                lead=lead,
                timbre=request.get('timbre', 'bell'),
                arrangement=[],
                backing=str(audio_path),
                lead_db=float(request.get('lead_db', -12 if provenance.get('lead_is_placeholder') else 0)),
                backing_db=float(request.get('backing_db', -3 if provenance.get('lead_is_placeholder') else -5)),
                room=float(request.get('room', 0)),
            ))
            if request.get('text_tokens'):
                score['text_tokens'] = list(request['text_tokens'])

        score['source_diffusion'] = provenance
        score['history'] = [dict(
            action='diffuse-to-score',
            mode='backing',
            source=str(audio_path),
            model=diff_meta.get('model'),
        )]

        render_info = None
        out_dir.mkdir(parents=True, exist_ok=False)
        if request.get('render', False):
            import engine
            render_info = engine.render(score, out_dir, dry=bool(request.get('dry_only', False)))
        else:
            dump(out_dir / 'score.json', score)

        return dict(
            folder=str(out_dir),
            score_path=str(out_dir / 'score.json'),
            mode='backing',
            editable_score=True,
            bpm=score['bpm'],
            notes=len(score['lead']),
            backing=score.get('backing'),
            digest=digest(score),
            source_diffusion=provenance,
            rendered=render_info,
            next_step_hint='可直接编辑 score.json，或用 preview-revise / revise / render / review 进入精修与主模型评审',
        )

    from extraction import extract as run_extract
    extract_req = dict(
        audio=str(audio_path),
        mode=request.get('extract_mode', 'mix'),
        lyrics=lyrics,
        melody=request.get('melody', 'auto'),
        recognize=bool(request.get('recognize', True)),
        device=request.get('device', 'auto'),
        language=request.get('language', 'zh'),
    )
    extract_report = run_extract(extract_req, out_dir)
    score_file = out_dir / 'score.json'
    if not score_file.is_file():
        raise RuntimeError('extract 未生成 score.json（请检查 extract_mode 与 melody 参数）')

    score = load(score_file)
    score['idea'] = idea
    score['bpm'] = bpm
    backing_wav = out_dir / 'backing.wav'
    if request.get('attach_backing', True) and backing_wav.is_file():
        score['backing'] = str(backing_wav.resolve())
        score['arrangement'] = []
    provenance['extract_mode'] = extract_req['mode']
    score['source_diffusion'] = provenance
    score['history'] = [dict(
        action='diffuse-to-score',
        mode='extract',
        source=str(audio_path),
        model=diff_meta.get('model'),
        extract_mode=extract_req['mode'],
    )]
    dump(score_file, score)

    render_info = None
    if request.get('render', False):
        import engine
        render_dir = out_dir / 'render'
        render_dir.mkdir(parents=True, exist_ok=False)
        render_info = engine.render(score, render_dir, dry=bool(request.get('dry_only', False)))

    return dict(
        folder=str(out_dir),
        score_path=str(score_file),
        mode='extract',
        editable_score=True,
        bpm=score['bpm'],
        notes=len(score['lead']),
        backing=score.get('backing'),
        digest=digest(score),
        extract_report=extract_report,
        source_diffusion=provenance,
        rendered=render_info,
        next_step_hint='已从扩散产物提取可编辑 score.json（含旋律/词元与分离伴奏），可用 preview-revise / revise / render / judge 进入精修闭环',
    )
