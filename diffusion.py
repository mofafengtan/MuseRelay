"""Optional external diffusion music backend (Lyria 4 via Gemini Interactions API v1beta)."""
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

from project import dump

DEFAULT_MODEL = 'lyria-4'
SUPPORTED_MODELS = ('lyria-4', 'lyria-3.5', 'lyria-3-pro-preview', 'lyria-3-clip-preview')
API_VERSION = 'v1beta'
REST_ENDPOINT = f'https://generativelanguage.googleapis.com/{API_VERSION}/interactions'
DEFAULT_TIMEOUT_S = 300
KEY_FILE = 'local-gemini-key.txt'
AUDIO_MIME_MAP = {
    '.wav': 'audio/wav',
    '.mp3': 'audio/mp3',
    '.ogg': 'audio/ogg_opus',
}
FORMAT_TO_MIME = {
    'wav': 'audio/wav',
    'mp3': 'audio/mp3',
    'audio/wav': 'audio/wav',
    'audio/mp3': 'audio/mp3',
}
MIME_TO_EXT = {
    'audio/wav': '.wav',
    'audio/x-wav': '.wav',
    'audio/mp3': '.mp3',
    'audio/mpeg': '.mp3',
    'audio/ogg_opus': '.ogg',
}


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


def status(env=None, search_dirs=None):
    """Report optional diffusion backend readiness without exposing secrets."""
    key, source = find_api_key(env=env, search_dirs=search_dirs)
    sdk = bool(importlib.util.find_spec('google.genai'))
    return dict(
        default_model=DEFAULT_MODEL,
        sdk_installed=sdk,
        api_key_configured=bool(key),
        api_key_source=source,
        transport='google-genai' if sdk else 'urllib-rest',
        api_version=API_VERSION,
    )


def build_payload(request):
    """Validate request JSON and build a v1beta Interactions API body for Lyria 4."""
    if not isinstance(request, dict):
        raise ValueError('diffuse 请求须为 JSON 对象')
    model = str(request.get('model') or request.get('backend') or DEFAULT_MODEL).strip()
    if model not in SUPPORTED_MODELS:
        raise ValueError(f'不支持的扩散模型: {model}（可选 {", ".join(SUPPORTED_MODELS)}）')
    prompt = str(request.get('prompt') or '').strip()
    lyrics = str(request.get('lyrics') or '').strip()
    if not prompt and not lyrics:
        raise ValueError('diffuse 请求必须提供 prompt 或 lyrics')
    full_text = prompt if not lyrics else (f'{prompt}\n\nLyrics:\n{lyrics}' if prompt else f'Lyrics:\n{lyrics}')

    fmt_raw = str(request.get('format', 'wav')).strip().lower()
    if fmt_raw not in FORMAT_TO_MIME:
        raise ValueError(f'不支持的输出格式: {fmt_raw}（可选 wav / mp3）')
    out_mime = FORMAT_TO_MIME[fmt_raw]

    timeout_s = float(request.get('timeout_s', DEFAULT_TIMEOUT_S))
    if not (5.0 <= timeout_s <= 900.0):
        raise ValueError('timeout_s 范围须在 5 至 900 秒')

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
        response_format=dict(type='audio', mime_type=out_mime, delivery='inline'),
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

    return body, dict(timeout_s=timeout_s, output_mime=out_mime, reference=ref_meta)


def _extract_result(resp):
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
    if not audio_data:
        raise RuntimeError(f'Lyria 响应未包含内联音频数据（status={st!r}, uri={uri!r}）')
    if isinstance(audio_data, bytes):
        raw_bytes = audio_data
    elif isinstance(audio_data, str):
        raw_bytes = base64.b64decode(audio_data)
    else:
        raise RuntimeError('未知的音频数据载荷类型')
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


def generate(request, out, transport=None):
    """Generate or multi-turn edit an audio asset via Lyria 4 and save provenance to out/."""
    body, meta = build_payload(request)
    st = status()
    if request.get('dry_run', False):
        redacted = dict(body)
        if isinstance(redacted.get('input'), list):
            redacted['input'] = [
                (dict(p, data=f'<base64:{len(p["data"])} chars>') if p.get('type') == 'audio' else p)
                for p in redacted['input']
            ]
        return dict(
            dry_run=True,
            ready=st['api_key_configured'],
            backend_status=st,
            endpoint=REST_ENDPOINT,
            timeout_s=meta['timeout_s'],
            request_preview=redacted,
            reference=meta['reference'],
            note='dry_run 仅校验请求与环境就绪度，未联网、未写入文件',
        )

    out_dir = Path(out).resolve()
    if out_dir.exists():
        raise FileExistsError(out_dir)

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

    parsed = _extract_result(raw_resp)
    ext = MIME_TO_EXT.get(str(parsed['mime_type']).lower(), '.wav' if 'wav' in meta['output_mime'] else '.mp3')
    out_dir.mkdir(parents=True, exist_ok=False)
    audio_path = out_dir / f'generated{ext}'
    audio_path.write_bytes(parsed['audio_bytes'])
    sha = hashlib.sha256(parsed['audio_bytes']).hexdigest()

    record = dict(
        provenance='external_diffusion_asset',
        editable_score=False,
        model=body['model'],
        api_version=API_VERSION,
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
