"""Firefox-only music transport. No default browser, CDP or external dispatcher."""
from contextlib import contextmanager, suppress
import configparser
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

from backend_health import exclusive

HOME = 'https://gemini.google.com/app'
ORIGIN = 'https://gemini.google.com'


def binary(env, cfg):
    explicit = env.get('MUSERELAY_FIREFOX_BIN') or cfg.get('firefox_bin')
    candidates = [explicit] if explicit else [
        shutil.which('firefox', path=env.get('PATH')),
        *[Path(env[k]) / 'Mozilla Firefox/firefox.exe'
          for k in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA') if env.get(k)],
        '/Applications/Firefox.app/Contents/MacOS/firefox',
    ]
    for item in candidates:
        if item:
            path = Path(item).expanduser()
            if (path.is_absolute() and path.is_file() and
                    path.resolve().name.lower() in ('firefox.exe', 'firefox', 'firefox-esr')):
                return path.resolve()


def configured(env, cfg):
    if not binary(env, cfg) or not importlib.util.find_spec('websockets'):
        return False
    from importlib.metadata import version, PackageNotFoundError
    try:
        return version('websockets').split('.')[0] == '15'
    except PackageNotFoundError:
        return False


class BiDi:
    def __init__(self, ws):
        self.ws = ws
        self.seq = 0

    def call(self, method, **params):
        self.seq += 1
        self.ws.send(json.dumps(dict(id=self.seq, method=method, params=params)))
        deadline = time.monotonic() + 25
        while True:
            msg = json.loads(self.ws.recv(timeout=max(0.01, deadline - time.monotonic())))
            if msg.get('id') == self.seq:
                if msg.get('type') == 'error':
                    raise RuntimeError(f"Firefox BiDi {method}: {msg.get('error')}")
                return msg['result']

    def navigate(self, url):
        self.context = self.call('browsingContext.create', type='tab')['context']
        self.call('browsingContext.navigate', context=self.context, url=url, wait='interactive')

    def evaluate(self, expression):
        r = self.call('script.evaluate', expression=expression, target={'context': self.context},
                      awaitPromise=True)
        if r['type'] != 'success':
            raise RuntimeError('Firefox 页面脚本未完成，未重试发送')
        return r['result']

    def page(self, code):
        # Check origin in the same JS turn as every action, including text entry.
        result = self.evaluate("(()=>{if(location.origin!==" + json.dumps(ORIGIN) +
                               ")return 'wrong_origin';" + HELPERS + code + "})()")
        value = result.get('value')
        if value in ('wrong_origin', 'needs_human'):
            raise RuntimeError('needs_human: 请在Firefox 完成登录或验证，未自动操作授权')
        return value


def registered_profile(name, registry=None):
    """Resolve one exact Firefox profile name. Never accept an arbitrary directory."""
    if registry is None:
        if os.name != 'nt':
            raise RuntimeError('现有配置模式目前仅支持 Windows Firefox')
        registry = Path(os.environ['APPDATA']) / 'Mozilla/Firefox/profiles.ini'
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(registry, encoding='utf-8-sig')
    matches = [ini[k] for k in ini.sections()
               if k.startswith('Profile') and ini[k].get('Name') == name]
    if len(matches) != 1:
        raise RuntimeError('Firefox 配置名称不存在或不唯一')
    entry = matches[0]
    path = Path(entry['Path'])
    if entry.getboolean('IsRelative', fallback=True):
        if path.is_absolute() or '..' in path.parts:
            raise RuntimeError('Firefox 相对路径异常')
        path = registry.parent / path
    if not path.is_absolute() or not (path / 'prefs.js').is_file():
        raise RuntimeError('Firefox 配置未初始化')
    return path.resolve(strict=True)


def check_idle(profile):
    try:
        with (profile / 'parent.lock').open('rb'):
            pass
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise RuntimeError('profile_busy: 请正常退出使用该配置的 Firefox 后重试') from exc


@contextmanager
def session(root, cfg, *, headless=False):
    if not configured(os.environ, cfg):
        raise RuntimeError('请安装 Firefox 和 websockets>=15,<16')
    from websockets.sync.client import connect
    from websockets.exceptions import WebSocketException
    exe = binary(os.environ, cfg)
    if not exe:
        raise RuntimeError('未找到 Firefox，请配置 firefox_bin')
    name = os.environ.get('MUSERELAY_FIREFOX_PROFILE') or cfg.get('firefox_profile_name')
    profile = registered_profile(name) if name else root / 'firefox-profile'
    with exclusive(root / 'firefox.lock'):
        if name:
            check_idle(profile)
        else:
            profile.mkdir(exist_ok=True)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        args = [str(exe), '-no-remote', '-profile', str(profile), '--remote-debugging-port',
                str(port), *(['-headless'] if headless else []), 'about:blank']
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL)
        ws = None
        owned = False
        try:
            deadline = time.monotonic() + 25
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    ws = connect(f'ws://127.0.0.1:{port}/session', proxy=None,
                                 open_timeout=2, close_timeout=2, max_size=4 << 20)
                    break
                except (OSError, WebSocketException):
                    time.sleep(0.25)
            if not ws:
                raise RuntimeError('Firefox BiDi 启动失败，请检查配置目录是否已被占用')
            client = BiDi(ws)
            resp = client.call('session.new', capabilities={'alwaysMatch': {'browserName': 'firefox'}})
            caps = resp['capabilities']
            if (caps['browserName'].lower() != 'firefox' or
                    not caps.get('moz:profile') or
                    Path(caps['moz:profile']).resolve() != profile.resolve()):
                raise RuntimeError('Firefox 专用实例校验失败')
            owned = True
            client.version = caps['browserVersion']
            yield client
        except WebSocketException as exc:
            raise RuntimeError('Firefox BiDi 连接中断，请检查页面，勿重复发送') from exc
        finally:
            if owned:
                with suppress(Exception):
                    client.call('browser.close')
            if ws:
                ws.close()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                if not name:
                    proc.terminate()
                    proc.wait(timeout=5)


HELPERS = r"""
const visible = e => e && e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
const pick = sel => [...document.querySelectorAll(sel)].find(visible);
const editor = () => pick('rich-textarea [contenteditable=true], [contenteditable=true][role=textbox],textarea[aria-label]');
const buttons = () => [...document.querySelectorAll('button,[role=button],a[download],[role=menuitem]')].filter(visible);
const label = b => (b.getAttribute('aria-label') || b.title || b.innerText || '').trim();
const account = () => !!pick('a[href*="accounts.google.com/SignOutOptions"],a[aria-label*="Google Account"],button[aria-label*="Google Account"],a[aria-label*="Google 帐号"],a[aria-label*="Google 账号"],a[aria-label*="Google 帳戶"]');
const download = () => buttons().filter(b=>/^(download( audio| music| mp3| song| track| file)?|下载(音频|音乐|歌曲|文件| MP3)?)$/i.test(label(b)));
if (pick('iframe[src*="recaptcha"][title*="challenge"],input[type=password],input[type=email],a[href*="accounts.google.com/ServiceLogin"]')
    || [...buttons(),...document.querySelectorAll('a[href]')].some(b=>visible(b)&&/^(sign in|log in|登录|登入|登录账号|登入帳戶)$/i.test(label(b)))) return 'needs_human';
"""


def wait_for(client, expression, deadline, message):
    while time.monotonic() < deadline:
        value = client.page(expression)
        if value:
            return value
        time.sleep(0.5)
    raise RuntimeError(message)


def open_gemini(client):
    client.navigate(HOME)
    wait_for(client, 'return !!editor() && account()', time.monotonic()+25,
             'Gemini 编辑器不可用，请检查登录、网络或页面布局')


def check(root, cfg, live=False, login=False):
    """A local smoke test never navigates to Gemini. Login requires human interaction."""
    with session(root, cfg, headless=not (live or login)) as client:
        result = dict(browser='firefox', version=client.version, protocol='webdriver-bidi',
                      online=None, ready=None, reason='local_only')
        if not live and not login:
            client.navigate('data:text/html,<title>MuseRelay</title>')
            if client.evaluate('document.title').get('value') != 'MuseRelay':
                raise RuntimeError('Firefox BiDi 自测失败')
            return result
        client.navigate(HOME)
        deadline = time.monotonic() + (240 if login else 20)
        editor_only = False
        while time.monotonic() < deadline:
            try:
                if client.page('return !!editor() && account()'):
                    return dict(result, online=True, ready=None, reason='signed_in_editor')
                editor_only = editor_only or client.page('return !!editor()')
            except RuntimeError as exc:
                if 'needs_human' not in str(exc):
                    raise
                if not login:
                    return dict(result, online=None, ready=False, reason='needs_human')
            time.sleep(0.8)
        return dict(result, online=True if editor_only else None, ready=False,
                    reason='login_unconfirmed' if editor_only else 'editor_unavailable')


def select_music(client):
    """Never send a generation prompt to the ordinary text chat."""
    active = "return buttons().some(b=>/^(Deselect Music|取消选择音乐|取消选中音乐)$/i.test(label(b)))"
    if client.page(active):
        return
    deadline = time.monotonic() + 35
    wait_for(client, """
        const menu=buttons().find(b=>/^(Upload & tools|Tools|上传和工具|工具)$/i.test(label(b)));
        if (!menu)return false;
        menu.click();return true
    """, deadline, '未找到工具菜单，未发送')
    wait_for(client, """
        const items=[...document.querySelectorAll('gem-menu-item,[role=menuitem]')]
          .filter(e=>visible(e)&&/^(Create music|创作音乐|生成音乐|制作音乐)$/i.test(e.innerText.trim()));
        if(items.length!==1)return false;
        items[0].click();return true
    """, deadline, '未找到唯一的创作音乐入口，未发送')
    wait_for(client, active, deadline, '无法确认音乐模式，未发送')


def collect(client, body, reference, folder, timeout):
    """The session has a fresh chat. Submit once and accept only a fresh, isolated download."""
    deadline = time.monotonic() + timeout
    client.call('browser.setDownloadBehavior',
                downloadBehavior=dict(type='allowed', destinationFolder=str(folder)))
    if client.page('return download().length || editor().value?.trim() || editor().innerText?.trim()'):
        raise RuntimeError('请先打开空白对话，避免误取旧音频或覆盖草稿')
    if reference:
        field = client.evaluate("location.origin===" + json.dumps(ORIGIN) +
                                " && document.querySelector('input[type=file][accept*=image],input[type=file]')")
        if not field.get('sharedId'):
            raise RuntimeError('未发现图片上传入口，未上传或发送')
        client.call('input.setFiles', context=client.context, element={'sharedId': field['sharedId']},
                    files=[reference['path']])
        wait_for(client, "return !!pick('img[src^=\"blob:\"],img[src^=\"data:image\"],.attachment-preview')",
                 min(deadline, time.monotonic()+30), '无法确认图片预览，未发送')
    prompt = json.dumps(body['web_prompt'])
    live = body.get('browser') == 'firefox'
    if not client.page("""
        const e=editor(); e.focus();
        const text=""" + prompt + """;
        if(e.tagName==='TEXTAREA'){
          e.value=text; e.dispatchEvent(new Event('input',{bubbles:true}));
        } else {document.execCommand('insertText',false,text)}
        const norm=t=>t.replace(/\\s+/g,' ').trim();
        return norm(e.value??e.innerText)===norm(text)
    """):
        raise RuntimeError('无法确认文本，未发送')
    if live:
        # Let the rich-text editor commit its pending updates before clicking.
        time.sleep(2)
        if not client.page("return buttons().some(b=>/^(Deselect Music|取消选择音乐|取消选中音乐)$/i.test(label(b)))"):
            raise RuntimeError('输入后音乐模式已退出，未发送')
    wait_for(client, """
        const send=buttons().filter(b=>/^(send|send message|send prompt|submit|发送|发送消息|提交)$/i.test(label(b)));
        if(send.length!==1 || send[0].disabled || send[0].getAttribute('aria-disabled')==='true')return false;
        send[0].click();return true
    """, min(deadline, time.monotonic()+15), '未找到唯一可用的发送按钮，未发送')
    if live:
        wait_for(client, """
            const w=document.querySelector('chat-window');
            const empty=!((editor()?.innerText || editor()?.value || '').trim());
            return !!w && empty && (buttons().some(b=>w.contains(b)&&
                /^(Stop response|Copy prompt|停止回答|停止生成|复制提示词)$/i.test(label(b))) || !!w.querySelector('model-response'))
        """, time.monotonic()+25, '点击后未确认受理，先检查会话，不自动重发')
        deadline = time.monotonic() + timeout
    return receive_audio(client, folder, deadline)


def receive_audio(client, folder, deadline):
    clicked = False
    format_selected = False
    previous = None
    while time.monotonic() < deadline:
        if not clicked:
            clicked = client.page("""
              const items=download();
              if(items.length!==1 || items[0].disabled)return false;
              items[0].click();return true
            """)
        if clicked and not format_selected:
            format_selected = client.page("""
                const mp3=buttons().filter(b=>/^(Audio only|仅音频|仅下载音频)/i.test(label(b))
                    && /mp3/i.test(label(b)+' '+b.innerText));
                if(mp3.length!==1||mp3[0].disabled)return false;
                mp3[0].click();return true
            """)
        files = [p for p in folder.iterdir() if p.is_file() and not p.is_symlink()]
        if len(files) == 1 and files[0].suffix.lower() == '.mp3':
            p = files[0]
            info = (p.name, p.stat().st_size, p.stat().st_mtime_ns)
            if info == previous and 0 < info[1] <= 64*1024*1024:
                data = p.read_bytes()
                if not (data.startswith(b'ID3') or data[:2] in (b'\xff\xfb', b'\xff\xf3', b'\xff\xf2')):
                    raise RuntimeError('下载内容不是 MP3，已拒绝入库')
                return data
            previous = info
        time.sleep(0.8)
    if clicked:
        raise RuntimeError('已找到下载按钮，但未收到完整 MP3。请核对音频格式菜单，不要重新生成')
    raise RuntimeError('网页已受理，等待生成或连接超时。请回查原对话，不要重新生成')


def generate(root, cfg, body, meta):
    if not configured(os.environ, cfg):
        raise RuntimeError('需要 Firefox 和 websockets>=15，未尝试其他浏览器')
    with session(root, cfg) as client:
        open_gemini(client)
        select_music(client)
        time.sleep(3)
        parent = Path(body['watch_dir'])
        parent.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(dir=parent, prefix='gemini-'))
        data = collect(client, body, meta.get('reference'), folder, meta['timeout_s'])
        return dict(interaction_id=None, status='completed', mime_type='audio/mpeg',
                    audio_bytes=data, output_text=body.get('output_text'), sample_rate=None, channels=None)
