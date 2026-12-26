"""Optional diffusion music backends: Lyria 4 (cloud), ACE-Step 1.5 (local ComfyUI), MiniMax-Music3 (LAN HTTP)."""
import base64
import backend_health as health
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import firefox_music as firefox
import time
import urllib.error
import urllib.parse
import urllib.request

from project import digest, dump, load, normalize, read_json

DEFAULT_MODEL = 'lyria-4'
LYRIA_MODELS = ('lyria-4', 'lyria-3.5', 'lyria-3-pro-preview', 'lyria-3-clip-preview')
MINIMAX_CLOUD_MODELS = ('music-3.0', 'music-2.6', 'music-2.5', 'music-cover')
LOCAL_BACKENDS = ('ace-step-1.5', 'minimax-music3')
WEB_BACKENDS = ('gemini-web-lyria3',)
BACKEND_ALIASES = {
    'sound': 'codex-sound',
    'acestep': 'ace-step-1.5',
    'ace-step': 'ace-step-1.5',
    'comfyui-ace-step-1.5': 'ace-step-1.5',
    'minimax': 'minimax-music3',
    'minimax-music-3': 'minimax-music3',
    'minimax-cloud': 'music-3.0',
    'minimax-api': 'music-3.0',
    'minimax-3.0': 'music-3.0',
    'gemini-web': 'gemini-web-lyria3',
    'lyria3-web': 'gemini-web-lyria3',
    'lyria-3-web': 'gemini-web-lyria3',
    'gemlatch-lyria3': 'gemini-web-lyria3',
}
SUPPORTED_MODELS = LYRIA_MODELS + MINIMAX_CLOUD_MODELS + LOCAL_BACKENDS + WEB_BACKENDS + ('codex-sound',)
API_VERSION = 'v1beta'
REST_ENDPOINT = f'https://generativelanguage.googleapis.com/{API_VERSION}/interactions'
DEFAULT_MINIMAX_CLOUD_CN = 'https://api.minimaxi.com/v1/music_generation'
DEFAULT_MINIMAX_CLOUD_INTL = 'https://api.minimax.io/v1/music_generation'
DEFAULT_COMFYUI_URL = 'http://127.0.0.1:8188'
DEFAULT_MINIMAX_URL = 'http://127.0.0.1:8002'
DEFAULT_ACE_CHECKPOINT = 'ace_step_1.5_turbo_aio.safetensors'
DEFAULT_TIMEOUT_S = 300
KEY_FILE = 'local-gemini-key.txt'
MINIMAX_KEY_FILE = 'local-minimax-key.txt'
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
LYRIA3_WEB_CAPABILITIES = {
    'underlying_model': 'lyria-3',
    'clip_only': True,
    'approx_duration_s': 30,
    'supports_multiturn_edit': False,
    'supports_seed': False,
    'supports_reference_audio': False,
    'supports_reference_image': True,
    'note': 'Gemini 网页版当前使用 Lyria 3 片段模型（约 30 秒），不支持 Lyria 4 的长曲生成、previous_interaction_id 多轮精修、seed 固定与参考音频直传',
}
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


def user_config_dir(env=None):
    env = os.environ if env is None else env
    custom = (env.get('MUSERELAY_CONFIG_DIR') or '').strip()
    if custom:
        return Path(custom).expanduser().resolve()
    return (Path.home() / '.config' / 'muserelay').resolve()


def user_config_path(env=None):
    return user_config_dir(env) / 'config.json'


def load_user_config(env=None):
    p = user_config_path(env)
    if not p.is_file():
        return {}
    data = read_json(p)
    return data if isinstance(data, dict) else {}


def save_user_config(data, env=None):
    if not isinstance(data, dict):
        raise ValueError('配置须为 JSON 对象')
    p = user_config_path(env)
    p.parent.mkdir(parents=True, exist_ok=True)
    dump(p, data)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return p


def find_proxy(env=None):
    env = os.environ if env is None else env
    for var in ('MUSERELAY_PROXY', 'HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy'):
        val = (env.get(var) or '').strip()
        if val:
            return val
    cfg = load_user_config(env)
    val = (cfg.get('proxy') or '').strip() if isinstance(cfg.get('proxy'), str) else ''
    return val or None


def _cloud_opener(env=None):
    proxy = find_proxy(env)
    if proxy:
        return urllib.request.build_opener(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
    return urllib.request.build_opener()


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
    """Locate Gemini API key from env, shared ~/.config/muserelay/config.json, or legacy local-gemini-key.txt."""
    env = os.environ if env is None else env
    for var in ('GEMINI_API_KEY', 'GOOGLE_API_KEY'):
        val = (env.get(var) or '').strip()
        if val:
            return val, f'env:{var}'
    if search_dirs is None or env.get('MUSERELAY_CONFIG_DIR'):
        cfg = load_user_config(env)
        val = (cfg.get('gemini_api_key') or '').strip() if isinstance(cfg.get('gemini_api_key'), str) else ''
        if val:
            return val, 'config:user-config'
    dirs = search_dirs if search_dirs is not None else [Path(__file__).resolve().parent]
    for base in dirs:
        val = _read_key_file(Path(base) / KEY_FILE)
        if val:
            return val, f'file:{KEY_FILE}'
    return None, None


def find_minimax_api_key(env=None, search_dirs=None):
    """Locate MiniMax Cloud API key from env, shared ~/.config/muserelay/config.json, or legacy local-minimax-key.txt."""
    env = os.environ if env is None else env
    val = (env.get('MINIMAX_API_KEY') or '').strip()
    if val:
        return val, 'env:MINIMAX_API_KEY'
    if search_dirs is None or env.get('MUSERELAY_CONFIG_DIR'):
        cfg = load_user_config(env)
        val = (cfg.get('minimax_api_key') or '').strip() if isinstance(cfg.get('minimax_api_key'), str) else ''
        if val:
            return val, 'config:user-config'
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


def status(env=None, search_dirs=None, probe_local=False):
    """Report optional diffusion backend readiness without exposing secrets."""
    env = os.environ if env is None else env
    cfg = load_user_config(env) if (search_dirs is None or env.get('MUSERELAY_CONFIG_DIR')) else {}
    key, source = find_api_key(env=env, search_dirs=search_dirs)
    mm_key, mm_source = find_minimax_api_key(env=env, search_dirs=search_dirs)
    sdk = bool(importlib.util.find_spec('google') and importlib.util.find_spec('google.genai'))
    comfy_url = (env.get('MUSERELAY_COMFYUI_URL') or cfg.get('comfyui_url') or DEFAULT_COMFYUI_URL).rstrip('/')
    minimax_url = (env.get('MUSERELAY_MINIMAX_URL') or cfg.get('minimax_url') or DEFAULT_MINIMAX_URL).rstrip('/')
    cfg_dir = user_config_dir(env)
    info = dict(
        default_model=DEFAULT_MODEL,
        supported_models=list(SUPPORTED_MODELS),
        sdk_installed=sdk,
        api_key_configured=bool(key),
        api_key_source=source,
        minimax_cloud_key_configured=bool(mm_key),
        minimax_cloud_key_source=mm_source,
        minimax_cloud_endpoint=_resolve_minimax_cloud_endpoint(env=env),
        firefox_configured=firefox.configured(env, cfg),
        web_transport='firefox-bidi',
        transport='google-genai' if sdk else 'urllib-rest',
        api_version=API_VERSION,
        comfyui_autostart_available=bool(health.comfy_install(env, cfg)),
        comfyui_url=comfy_url,
        minimax_url=minimax_url,
        user_config_dir=str(cfg_dir),
        proxy_configured=bool(find_proxy(env)),
    )
    info['backends'] = _layers(info, probe_local)
    if probe_local:
        info['comfyui_online'] = info['backends']['ace-step-1.5']['online']
        info['minimax_online'] = info['backends']['minimax-music3']['online']
    return info


def _layers(info, probe_local=False, start=False):
    flags = {
        'lyria-4': info['api_key_configured'],
        'music-3.0': info['minimax_cloud_key_configured'],
        'ace-step-1.5': bool(info['comfyui_url']),
        'minimax-music3': bool(info['minimax_url']),
        'gemini-web-lyria3': info['firefox_configured'],
    }
    rows = {name: dict(configured=flag, online=None, ready=None, generation_verified=None,
                       reason='not_probed' if flag else 'configuration_required')
            for name, flag in flags.items()}
    rows['codex-sound'] = dict(configured=None, online=None, ready=None, generation_verified=None,
                               reason='host_tool_required', transport='codex-sound')
    if probe_local:
        graph = build_ace_workflow({'prompt':'probe'})
        rows['ace-step-1.5'].update(health.ensure_ace(
            info['comfyui_url'], graph, user_config_dir(), health.comfy_install(os.environ, load_user_config()), start))
        rows['minimax-music3'].update(health.probe(info['minimax_url']))
    return rows


def backends(req):
    if not isinstance(req, dict) or set(req) - {'start_ace','firefox','evidence','probe_cloud'}:
        raise ValueError('backends 仅接受 start_ace、firefox、evidence、probe_cloud')
    cloud = req.get('probe_cloud', False)
    mode = req.get('firefox', 'off')
    start = req.get('start_ace', False)
    evidence = req.get('evidence', [])
    if (mode not in ('off','local','live','login') or type(start) is not bool or type(cloud) is not bool or
            not isinstance(evidence, list) or not all(isinstance(x,str) for x in evidence)):
        raise ValueError('检查 firefox 模式、start_ace 布尔值和 evidence 目录数组')
    info = status()
    rows = _layers(info, True, start)
    if mode != 'off':
        web = rows['gemini-web-lyria3']
        try:
            web.update(firefox.check(user_config_dir(), load_user_config(),
                                     live=mode=='live', login=mode=='login'))
        except (RuntimeError, OSError) as exc:
            web.update(ready=False, reason='firefox_check_failed', detail=str(exc)[:180])
    endpoints = {'ace-step-1.5': info['comfyui_url'], 'minimax-music3': info['minimax_url'],
                 'gemini-web-lyria3': firefox.HOME, 'lyria-4': REST_ENDPOINT,
                 'music-3.0': info['minimax_cloud_endpoint']}
    if cloud:
        for model in ('lyria-4', 'music-3.0'):
            rows[model].update(health.cloud_probe(endpoints[model], find_proxy()))
    for path in evidence:
        model, proof = health.evidence(path, endpoints)
        rows[model].update(generation_verified=True, evidence=proof)
    return dict(backends=rows, note='null 表示未核验。证据对应指定历史输出，不代表当前服务在线。')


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


def build_gemini_web_lyria3_payload(request):
    """Build Firefox BiDi payload for Gemini Web Lyria 3 clip generation (strictly enforcing Lyria 3 limits)."""
    if request.get('previous_interaction_id'):
        raise ValueError('Gemini 网页版目前为 Lyria 3 片段模型，不支持 Lyria 4 的 previous_interaction_id 多轮音频精修')
    if 'seed' in request and request['seed'] is not None:
        raise ValueError('Gemini 网页版目前为 Lyria 3 片段模型，不支持指定 seed')
    if request.get('reference_audio'):
        raise ValueError('Gemini 网页版目前为 Lyria 3 片段模型，不支持参考音频直传（如需图生曲请使用 reference_image，或改用 lyria-4 API）')
    if 'duration' in request and request['duration'] is not None:
        dur = float(request['duration'])
        if not (5.0 <= dur <= 45.0):
            raise ValueError('Gemini 网页版 Lyria 3 仅支持短片段生成（约 30 秒，duration 建议在 5–45 秒内；长曲请使用 lyria-4 / ace-step-1.5 / minimax-music3）')
    fmt_raw = str(request.get('format', 'mp3')).strip().lower()
    if fmt_raw not in ('mp3', 'audio/mp3', 'audio/mpeg', 'auto'):
        raise ValueError('Gemini 网页版 Lyria 3 输出为 MP3 片段（format 请设为 mp3 或 auto，不支持无损 wav 直出）')

    prompt = str(request.get('prompt') or '').strip()
    lyrics = str(request.get('lyrics') or '').strip()
    if not prompt and not lyrics:
        raise ValueError('gemini-web-lyria3 请求必须提供 prompt 或 lyrics')

    bpm = request.get('bpm')
    bpm_line = f'BPM: {bpm}\n' if bpm is not None else ''
    web_prompt_parts = [
        '请使用 Gemini 音乐生成功能（Lyria 3）直接生成一段约 30 秒的音乐片段，无需长篇解释。',
        f'风格与编曲要求：{prompt}' if prompt else '',
        bpm_line.strip(),
        f'歌词：\n{lyrics}' if lyrics else '纯器乐（无人声）',
    ]
    web_prompt = '\n'.join(p for p in web_prompt_parts if p)

    ref_img = request.get('reference_image')
    ref_meta = None
    if ref_img:
        if request.get('confirm_upload') is not True:
            raise ValueError('上传本地参考图片到 Gemini 网页版需显式设置 confirm_upload=true')
        p = Path(ref_img).expanduser().resolve(strict=True)
        if p.suffix.lower() not in IMAGE_EXTS:
            raise ValueError(f'参考图片格式不支持: {p.suffix}（支持 png / jpg / webp / gif）')
        ref_meta = dict(path=str(p), kind='image', bytes=p.stat().st_size)

    if str(request.get('browser', 'firefox')).lower() != 'firefox' or any(
            k in request for k in ('tab_url', 'cdp_port', 'gemlatch_bin', 'port', 'endpoint', 'firefox_bin', 'firefox_profile_name', 'profile')
    ) or request.get('mode', 'new') != 'new':
        raise ValueError('Gemini Web 仅支持专用 Firefox 新对话，不接受其他浏览器、外部地址或调试端口')
    cfg = load_user_config()
    watch_dir = str(
        Path(request.get('watch_dir') or request.get('download_dir') or cfg.get('web_downloads_dir') or (user_config_dir() / 'web-downloads'))
        .expanduser()
        .resolve()
    )
    body = dict(
        model='gemini-web-lyria3',
        underlying_model='lyria-3',
        web_prompt=web_prompt,
        browser='firefox', protocol='webdriver-bidi',
        output_text=f'# {request.get("title") or "Gemini Web"}\n> {bpm_line}{lyrics}',
        watch_dir=watch_dir,
        capabilities=dict(LYRIA3_WEB_CAPABILITIES),
    )
    return body, ref_meta


def build_payload(request):
    """Validate request JSON and build backend-specific payload (Lyria 4, MiniMax Cloud, ACE-Step 1.5, LAN MiniMax, Gemini Web Lyria 3)."""
    if not isinstance(request, dict):
        raise ValueError('diffuse 请求须为 JSON 对象')
    model = _normalize_backend(request)
    if model not in SUPPORTED_MODELS:
        raise ValueError(f'不支持的扩散模型: {model}（可选 {", ".join(SUPPORTED_MODELS)}）')
    timeout_s = float(request.get('timeout_s', DEFAULT_TIMEOUT_S))
    if not (5.0 <= timeout_s <= 1200.0):
        raise ValueError('timeout_s 范围须在 5 至 1200 秒')

    if model == 'gemini-web-lyria3':
        body, ref_meta = build_gemini_web_lyria3_payload(request)
        endpoint = firefox.HOME
        return body, dict(
            timeout_s=timeout_s,
            endpoint=endpoint,
            output_mime='audio/mpeg',
            reference=ref_meta,
            capabilities=dict(LYRIA3_WEB_CAPABILITIES),
        )

    if model == 'ace-step-1.5':
        endpoint = str(request.get('endpoint') or os.environ.get('MUSERELAY_COMFYUI_URL') or load_user_config().get('comfyui_url') or DEFAULT_COMFYUI_URL).rstrip('/')
        wf = build_ace_workflow(request)
        fmt = str(request.get('format', 'flac')).lower()
        return dict(model=model, prompt=wf), dict(timeout_s=timeout_s, endpoint=endpoint, output_mime=FORMAT_TO_MIME.get(fmt, 'audio/flac'), reference=None)

    if model == 'minimax-music3':
        endpoint = str(request.get('endpoint') or os.environ.get('MUSERELAY_MINIMAX_URL') or load_user_config().get('minimax_url') or DEFAULT_MINIMAX_URL).rstrip('/')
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
        if request.get('confirm_upload') is not True:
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
        with _cloud_opener().open(req, timeout=timeout_s) as resp:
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
        with _cloud_opener().open(req, timeout=timeout_s) as resp:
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


def codex_sound(request, out):
    """Host generates once. The CLI never guesses a network endpoint or starts another backend."""
    description = str(request.get('prompt') or '').strip()
    seconds = float(request.get('seconds', request.get('duration', 30)))
    if not description or not (0.1 <= seconds <= 180) or round(seconds, 1) != seconds:
        raise ValueError('Sound 需 prompt，时长 0.1–180 秒，精度 0.1 秒')
    if request.get('lyrics') or request.get('reference_audio') or request.get('voice_id'):
        raise ValueError('该入口仅支持原创器乐、环境声和音效')
    payload = dict(caption=dict(description=description), seconds=seconds)
    if request.get('dry_run') or not request.get('audio'):
        if not request.get('dry_run') and Path(out).exists():
            raise FileExistsError(out)
        return dict(model='codex-sound', status='requires_host', tool='sound_generate_audio',
                    dry_run=bool(request.get('dry_run')), request_preview=payload,
                    ready=None, online=None, generation_verified=None)
    audio = Path(request['audio']).resolve(strict=True)
    if audio.suffix.lower() != '.wav' or not audio.is_file():
        raise ValueError('Sound 需要原始 WAV')
    data = audio.read_bytes()
    if data[:4] != b'RIFF' or data[8:12] != b'WAVE' or not health.valid_audio(data):
        raise ValueError('无效或静音 Sound WAV')
    # Never copy the private continuation, task ID or URL into a portable project.
    args = {k: request[k] for k in ('title','bpm','to_score') if k in request}
    args.update(audio=str(audio), prompt=description, platform='codex-sound', model='codex-sound')
    return ingest_web(args, out, sound=True)


def generate(request, out, transport=None):
    """Generate or multi-turn edit an audio asset via Lyria 4, MiniMax Cloud, local ComfyUI ACE-Step 1.5, LAN MiniMax, or Gemini Web Lyria 3."""
    model = _normalize_backend(request)
    if model == 'codex-sound':
        return codex_sound(request, out)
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
            else (st['firefox_configured'] if model in WEB_BACKENDS
                  else (st['minimax_cloud_key_configured'] if model in MINIMAX_CLOUD_MODELS else st['api_key_configured']))
        )
        res = dict(
            dry_run=True,
            configured=ready, ready=None, online=None, generation_verified=None,
            backend_status=st,
            endpoint=meta['endpoint'],
            timeout_s=meta['timeout_s'],
            request_preview=redacted,
            reference=meta['reference'],
            note='dry_run 仅校验请求与配置，未联网、未写入文件',
        )
        if meta.get('capabilities'):
            res['capabilities'] = meta['capabilities']
        return res

    out_dir = Path(out).resolve()
    if out_dir.exists():
        raise FileExistsError(out_dir)

    if model == 'ace-step-1.5':
        chosen = 'comfyui-http'
        key_source = None
        auto = request.get('auto_start', True)
        if type(auto) is not bool:
            raise ValueError('auto_start 须为布尔值')
        check = health.ensure_ace(meta['endpoint'], body['prompt'], user_config_dir(),
                                  health.comfy_install(os.environ, load_user_config()), start=auto)
        if not check['ready']:
            raise RuntimeError('ACE-Step 未就绪: ' + str(check))
        parsed = _call_comfyui(meta['endpoint'], body['prompt'], meta['timeout_s'])
    elif model == 'minimax-music3':
        chosen = 'minimax-http'
        key_source = None
        parsed = _call_minimax_http(meta['endpoint'], body, meta['timeout_s'])
    elif model == 'gemini-web-lyria3':
        chosen = 'firefox-bidi'
        key_source = None
        parsed = firefox.generate(user_config_dir(), load_user_config(), body, meta)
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
              else ('firefox-bidi' if model == 'gemini-web-lyria3'
                    else ('v1/music_generation' if model in MINIMAX_CLOUD_MODELS else API_VERSION)))
    )
    prov = (
        'local_diffusion_asset' if model in LOCAL_BACKENDS
        else ('web_diffusion_asset' if model in WEB_BACKENDS else 'external_diffusion_asset')
    )
    record = dict(
        provenance=prov,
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
    record['generation_verified'] = (record['status'] == 'completed' and health.valid_audio(parsed['audio_bytes']))
    record['generated_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    if model == 'ace-step-1.5':
        record['service'] = check
    if meta.get('capabilities'):
        record['capabilities'] = meta['capabilities']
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


WEB_AUDIO_EXTS = {'.mp3', '.wav', '.flac', '.ogg', '.m4a'}
WEB_EXT_TO_MIME = {
    '.mp3': 'audio/mpeg',
    '.wav': 'audio/wav',
    '.flac': 'audio/flac',
    '.ogg': 'audio/ogg',
    '.m4a': 'audio/mp4',
}


def _find_latest_web_audio(watch_dir, since_epoch=None, filename_contains=None):
    root = Path(watch_dir).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(f'watch_dir 不是目录: {root}')
    needle = filename_contains.lower() if isinstance(filename_contains, str) and filename_contains else None
    candidates = []
    for p in root.iterdir():
        if not p.is_file() or p.suffix.lower() not in WEB_AUDIO_EXTS:
            continue
        if p.name.endswith(('.crdownload', '.part', '.tmp')):
            continue
        if needle and needle not in p.name.lower():
            continue
        st = p.stat()
        if st.st_size <= 0:
            continue
        if since_epoch is not None and st.st_mtime < float(since_epoch):
            continue
        candidates.append((st.st_mtime, p))
    if not candidates:
        raise FileNotFoundError(f'在 {root} 中未找到符合条件的网页下载音频文件')
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def ingest_web(request, out, *, sound=False):
    """Ingest a web-generated music download (e.g. Gemini/AI Studio Lyria) into MuseRelay diffusion.json and optional score."""
    if not isinstance(request, dict):
        raise ValueError('web-ingest 请求须为 JSON 对象')

    audio_arg = request.get('audio')
    watch_dir = request.get('watch_dir')
    if not audio_arg and not watch_dir:
        cfg = load_user_config()
        watch_dir = cfg.get('web_downloads_dir') or str(user_config_dir() / 'web-downloads')
    if audio_arg:
        src_audio = Path(audio_arg).expanduser().resolve(strict=True)
        if src_audio.suffix.lower() not in WEB_AUDIO_EXTS:
            raise ValueError(f'不支持的网页音频格式: {src_audio.suffix}')
    elif watch_dir:
        src_audio = _find_latest_web_audio(
            watch_dir,
            since_epoch=request.get('since_epoch'),
            filename_contains=request.get('filename_contains'),
        )
    else:
        raise ValueError('web-ingest 必须提供 audio 文件路径或 watch_dir 下载目录')

    platform = str(request.get('platform', 'gemini-web')).strip() or 'gemini-web'
    default_web_model = 'lyria-3-web' if platform == 'gemini-web' else 'lyria-web'
    model = str(request.get('model') or default_web_model).strip() or default_web_model
    is_lyria3_web = (platform == 'gemini-web') or ('lyria-3' in model.lower()) or ('lyria3' in model.lower())
    title = str(request.get('title', '')).strip() or None
    prompt = str(request.get('prompt', '')).strip() or None
    lyrics = str(request.get('lyrics', '')).strip() or None
    source_url = str(request.get('source_url', '')).strip() or None
    bpm = request.get('bpm')
    if bpm is not None:
        bpm = float(bpm)
        if not 45 <= bpm <= 210:
            raise ValueError('bpm 范围为 45–210')
        bpm = int(bpm) if bpm.is_integer() else round(bpm, 2)

    output_text = request.get('output_text')
    if not output_text and (title or bpm or lyrics):
        lines = []
        if title:
            lines.append(f'# {title}')
        if bpm is not None:
            lines.append(f'> bpm: {bpm}')
        if lyrics:
            if lines:
                lines.append('')
            lines.append(lyrics)
        output_text = '\n'.join(lines)

    ext = src_audio.suffix.lower()
    mime = WEB_EXT_TO_MIME.get(ext, 'audio/mpeg')
    to_score_cfg = request.get('to_score')
    if to_score_cfg is not None and not isinstance(to_score_cfg, dict):
        raise ValueError('to_score 须为 JSON 对象')

    if request.get('dry_run', False):
        return dict(
            dry_run=True,
            source_audio=str(src_audio),
            bytes=src_audio.stat().st_size,
            platform=platform,
            model=model,
            mime_type=mime,
            title=title,
            bpm=bpm,
            lyrics_present=bool(lyrics),
            source_url=source_url,
            will_chain_to_score=bool(to_score_cfg),
            note='dry_run 仅校验网页音频发现与入库计划，未复制文件、未写入目录',
        )

    out_dir = Path(out).resolve()
    if out_dir.exists():
        raise FileExistsError(out_dir)

    out_dir.mkdir(parents=True, exist_ok=False)
    dst_audio = out_dir / f'generated{ext}'
    if request.get('move', False):
        shutil.move(str(src_audio), str(dst_audio))
    else:
        shutil.copy2(str(src_audio), str(dst_audio))

    raw_bytes = dst_audio.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()
    record = dict(
        provenance='host_audio_asset' if sound else 'web_diffusion_asset',
        editable_score=False,
        platform=platform,
        model=model,
        api_version='sound' if sound else 'web-browser',
        endpoint=source_url,
        transport='codex-sound' if sound else 'browser-download',
        key_source=None,
        interaction_id=request.get('interaction_id'),
        previous_interaction_id=None,
        status='completed',
        mime_type=mime,
        sample_rate=None,
        channels=None,
        audio_file=dst_audio.name,
        original_file=src_audio.name,
        bytes=len(raw_bytes),
        sha256=sha,
        prompt=prompt,
        output_text=output_text,
        reference=None,
        capabilities=dict(LYRIA3_WEB_CAPABILITIES) if is_lyria3_web else None,
        next_step_hint='可用 read_file 实听并结合 studio.py analyze 评审，或通过 diffuse-to-score 转入可编辑 format 1 谱面精修',
    )
    if sound:
        record.update(audio_verified=True, generation_verified=None, original_file=None)
    dump(out_dir / 'diffusion.json', record)

    score_result = None
    if to_score_cfg is not None:
        bridge_req = dict(to_score_cfg)
        bridge_req['source'] = str(out_dir)
        score_out = Path(bridge_req.pop('out')) if bridge_req.get('out') else (out_dir / 'project')
        score_result = to_score(bridge_req, score_out)

    return dict(
        folder=str(out_dir),
        audio_path=str(dst_audio),
        score_bridge=score_result,
        **record,
    )


def auth(request=None, env=None):
    """Manage user-level shared credentials, proxy, and persistent web profile in ~/.config/muserelay/config.json."""
    env = os.environ if env is None else env
    req = request or {}
    if not isinstance(req, dict):
        raise ValueError('auth 请求须为 JSON 对象')
    action = str(req.get('action', 'status')).strip().lower()
    if action not in ('status', 'set', 'migrate', 'reset'):
        raise ValueError('auth action 仅支持 status / set / migrate / reset')

    cfg_dir = user_config_dir(env)
    cfg_file = user_config_path(env)
    cfg = load_user_config(env)
    default_profile = cfg_dir / 'web-profile'
    default_downloads = cfg_dir / 'web-downloads'

    if action == 'set':
        updated = []
        for field in ('proxy', 'comfyui_url', 'minimax_url', 'web_profile_dir', 'web_downloads_dir', 'firefox_bin', 'firefox_profile_name', 'comfyui_dir'):
            if field in req:
                val = req[field]
                if val is None or (isinstance(val, str) and not val.strip()):
                    cfg.pop(field, None)
                else:
                    cfg[field] = str(val).strip()
                updated.append(field)
        if req.get('gemini_key_file'):
            val = _read_key_file(Path(req['gemini_key_file']).expanduser().resolve(strict=True))
            if not val:
                raise ValueError('gemini_key_file 未包含有效密钥')
            cfg['gemini_api_key'] = val
            updated.append('gemini_api_key')
        elif req.get('gemini_api_key_env'):
            var = str(req['gemini_api_key_env']).strip()
            val = (env.get(var) or '').strip()
            if not val:
                raise ValueError(f'环境变量 {var} 为空')
            cfg['gemini_api_key'] = val
            updated.append('gemini_api_key')
        if req.get('minimax_key_file'):
            val = _read_key_file(Path(req['minimax_key_file']).expanduser().resolve(strict=True))
            if not val:
                raise ValueError('minimax_key_file 未包含有效密钥')
            cfg['minimax_api_key'] = val
            updated.append('minimax_api_key')
        elif req.get('minimax_api_key_env'):
            var = str(req['minimax_api_key_env']).strip()
            val = (env.get(var) or '').strip()
            if not val:
                raise ValueError(f'环境变量 {var} 为空')
            cfg['minimax_api_key'] = val
            updated.append('minimax_api_key')
        if req.get('ensure_dirs', False):
            Path(cfg.get('web_profile_dir') or default_profile).expanduser().mkdir(parents=True, exist_ok=True)
            Path(cfg.get('web_downloads_dir') or default_downloads).expanduser().mkdir(parents=True, exist_ok=True)
        save_user_config(cfg, env)
        return dict(action='set', updated=updated, **auth({'action': 'status'}, env=env))

    if action == 'migrate':
        overwrite = bool(req.get('overwrite', False))
        roots = [Path(p).expanduser().resolve() for p in req.get('search_dirs', [])] if req.get('search_dirs') else [
            Path(__file__).resolve().parent,
            Path.home() / '.agents' / 'skills' / 'muserelay',
            Path.home() / '.codex' / 'skills' / 'muserelay',
        ]
        migrated = []
        for field, filename in (('gemini_api_key', KEY_FILE), ('minimax_api_key', MINIMAX_KEY_FILE)):
            if cfg.get(field) and not overwrite:
                continue
            for root in roots:
                val = _read_key_file(root / filename)
                if val:
                    cfg[field] = val
                    migrated.append(f'{field}<-{root / filename}')
                    break
        if req.get('proxy') and (overwrite or not cfg.get('proxy')):
            cfg['proxy'] = str(req['proxy']).strip()
            migrated.append('proxy')
        if migrated or not cfg_file.is_file():
            save_user_config(cfg, env)
        return dict(action='migrate', migrated=migrated, **auth({'action': 'status'}, env=env))

    if action == 'reset':
        removed = []
        if req.get('all', False):
            removed = sorted(cfg.keys())
            cfg.clear()
        else:
            for k in req.get('keys', ()):
                if k in cfg:
                    cfg.pop(k)
                    removed.append(k)
        save_user_config(cfg, env)
        return dict(action='reset', removed=removed, **auth({'action': 'status'}, env=env))

    g_key, g_src = find_api_key(env=env)
    m_key, m_src = find_minimax_api_key(env=env)
    profile_dir = Path(cfg.get('web_profile_dir') or default_profile).expanduser().resolve()
    downloads_dir = Path(cfg.get('web_downloads_dir') or default_downloads).expanduser().resolve()
    return dict(
        config_dir=str(cfg_dir),
        config_file=str(cfg_file),
        config_exists=cfg_file.is_file(),
        gemini_api_key=dict(configured=bool(g_key), source=g_src),
        minimax_api_key=dict(configured=bool(m_key), source=m_src),
        firefox_configured=firefox.configured(env, cfg),
        comfyui_autostart_available=bool(health.comfy_install(env, cfg)),
        proxy=find_proxy(env),
        comfyui_url=(env.get('MUSERELAY_COMFYUI_URL') or cfg.get('comfyui_url') or DEFAULT_COMFYUI_URL).rstrip('/'),
        minimax_url=(env.get('MUSERELAY_MINIMAX_URL') or cfg.get('minimax_url') or DEFAULT_MINIMAX_URL).rstrip('/'),
        firefox_profile_name=env.get('MUSERELAY_FIREFOX_PROFILE') or cfg.get('firefox_profile_name'),
        firefox_profile_dir=None if env.get('MUSERELAY_FIREFOX_PROFILE') or cfg.get('firefox_profile_name') else str(cfg_dir / 'firefox-profile'),
        web_profile_dir=str(profile_dir),
        web_profile_exists=profile_dir.is_dir(),
        web_downloads_dir=str(downloads_dir),
        web_downloads_exists=downloads_dir.is_dir(),
    )
