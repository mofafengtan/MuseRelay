"""44.1 kHz mono samples, pitch-synchronous voice units and local edits."""
from functools import lru_cache
from pathlib import Path
import hashlib
import struct
import subprocess

import imageio_ffmpeg
import numpy as np
import parselmouth
from scipy import signal
from scipy.ndimage import gaussian_filter1d

SR = 44100


def hz(midi):
    return 440 * 2 ** ((midi - 69) / 12)


def frames(ms):
    return round(ms * SR / 1000)


def decode(path, channels=1):
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
           "-protocol_whitelist", "file,pipe", "-i", str(path), "-ar", str(SR),
           "-ac", str(channels), "-f", "f32le", "-"]
    data = subprocess.run(cmd, check=True, stdout=subprocess.PIPE).stdout
    y = np.frombuffer(data, "<f4")
    return y if channels == 1 else y.reshape(-1, channels)


def chunks(data):
    i = 0
    while i + 8 <= len(data):
        tag, n = struct.unpack_from("<4sI", data, i)
        if i + 8 + n > len(data):
            raise ValueError("Truncated SF2 chunk")
        yield tag, data[i+8:i+8+n]
        i += 8 + n + (n & 1)


def sample_sf2(path, name):
    # Read an explicitly selected mono PCM region, not a whole SF2 program.
    data = path.read_bytes()
    if data[:4] != b"RIFF" or data[8:12] != b"sfbk":
        raise ValueError(f"Not an SF2 file: {path}")
    groups = {d[:4]: dict(chunks(d[4:])) for tag, d in chunks(data[12:]) if tag == b"LIST"}
    pcm = np.frombuffer(groups[b"sdta"][b"smpl"], "<i2")
    headers = struct.iter_unpack("<20s5IBbHH", groups[b"pdta"][b"shdr"])
    matches = [h for h in headers if h[0].split(b"\0")[0].decode("latin1") == name]
    if len(matches) != 1:
        raise ValueError(f"Expected one SF2 sample named {name}, found {len(matches)}")
    _, i, j, _, _, rate, *_ = matches[0]
    if not (0 <= i < j <= len(pcm) and 400 <= rate <= 384000):
        raise ValueError("Invalid PCM region")
    return signal.resample_poly(pcm[i:j].astype(float) / 32768, SR, rate)


class Bank:
    def __init__(self, data, root, sfroot=None):
        from native_core import backend
        self.dll,self.engine_id=backend()
        self.units = data["units"]
        self.hashes = data.get("sha256", {})
        self.root = Path(root).resolve()
        self.sfroot = Path(sfroot or root).resolve()

    @lru_cache(maxsize=24)
    def audio(self, name, sample):
        root = self.sfroot if sample else self.root
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"Sample path outside root: {name}")
        if name in self.hashes and hashlib.sha256(path.read_bytes()).hexdigest() != self.hashes[name]:
            raise ValueError(f"{name} 与原录音不符，先复核切点并新增采样标注。")
        return sample_sf2(path, sample) if sample else decode(path)

    @lru_cache(maxsize=128)
    def clip(self, key):
        d = self.units[key]
        y = self.audio(d["file"], d.get("sample"))
        if "cut_s" in d:
            a, b = [round(t * SR) for t in d["cut_s"]]
            if not 0 <= a < b <= len(y):
                raise ValueError(f"{key}: cut_s outside audio")
            y = y[a:b]
        return y.astype(float)

    @lru_cache(maxsize=128)
    def marks(self, key):
        d = self.units[key]
        q = self.clip(key)
        s, e = map(frames, d["vowel_ms"])
        f = d["hz"]
        if not (55 <= f <= 1200 and 0 <= s < e <= len(q) and (e-s)*f/SR >= 5):
            raise ValueError(f"{key}: verify hz and vowel_ms (at least five cycles)")
        if np.std(q[s:e]) < 1e-5:
            raise ValueError(f"{key}: silent vowel")
        q = signal.sosfiltfilt(signal.butter(2, [min(95, f*.5), 14500],
                                             btype="bandpass", fs=SR, output="sos"), q)
        # Follow changing periods. Start in a stable region and search both ways.
        floor = f*.61
        padded = np.pad(q, round(2*SR/floor))
        pitch = parselmouth.Sound(padded, sampling_frequency=SR).to_pitch_ac(
            time_step=.0015, pitch_floor=floor, pitch_ceiling=min(1600, f*1.57),
            silence_threshold=.075, voicing_threshold=.38)
        freq = pitch.selected_array["frequency"]
        t = pitch.xs()*SR - round(2*SR/floor)
        valid = (freq > 0) & (t >= s) & (t <= e)
        if not valid.any():
            raise ValueError(f"{key}: no voiced frames, verify vowel and root pitch")
        ff = gaussian_filter1d(np.interp(np.arange(len(q)), t[valid], freq[valid]), 48)
        mid = (s+e)//2
        peak = mid + np.argmax(np.abs(q[mid:mid+round(SR/ff[mid])]))
        centers = [peak]
        for direction in (-1, 1):
            j = peak
            while (j > s if direction < 0 else j < e):
                period = SR/ff[j]
                m = round(j+direction*period)
                rad, span = round(.155*period), round(.69*period)
                if min(m-rad, j) < span or max(m+rad, j)+span > len(q):
                    break
                a, b = q[j-span:j+span], q[m-span-rad:m+span+rad]
                energy = np.r_[0, np.cumsum(b*b)]
                cc = np.correlate(b, a) / np.sqrt((energy[len(a):]-energy[:-len(a)]+1e-9)*(a@a+1e-8))
                offsets = np.arange(-rad, rad+1)
                j = m + offsets[np.argmax(cc-3.6*(offsets/period)**2)]
                centers.append(j)
        if len(centers) < 4:
            raise ValueError(f"{key}: too few reliable pitch marks")
        marks = np.sort(centers)
        return q, marks, gaussian_filter1d(np.gradient(marks.astype(float)), 1.15)

    def sing(self, ev):
        key, ms, midi = ev["key"], ev["ms"], ev["note"]
        d = self.units[key]
        q, marks, periods = self.marks(key)
        n = frames(ms)
        attack = min(frames(d.get("head_ms", 15)), round(.25*n), marks[0]-1)
        if attack < 0 or ms < 25 or not 0 <= midi <= 127:
            raise ValueError(f"{key}: invalid attack, length or pitch")
        # Anchor the pitched nucleus just after the grid. Preserve short consonants.
        ahead = max(0, attack - frames(5))
        length = n + ahead
        idx = np.arange(length)
        u = (idx-attack)/(length-attack)
        t = (idx-ahead)/SR
        bend = -.115*np.exp(-np.maximum(idx-attack, 0)/(.011*SR))-.055*np.clip((u-.81)/.19, 0, 1)
        if ms > 270:
            bend += np.clip((idx/SR-.125)/.16, 0, 1)*(.085*np.sin(2*np.pi*5.32*idx/SR)+.034*np.sin(2*np.pi*2.1*idx/SR))
        prev = midi
        for when, note in ev.get("turns", []):
            bend += (note-prev)*np.clip((t-when/1000+.004)/.008, 0, 1)
            prev = note
        if "cents" in ev:
            bend += np.interp(t*1000, *zip(*ev["cents"]))/100
        step = SR/hz(midi) * 2**(-bend/12)
        phase = np.cumsum(1/step)
        phase -= phase[attack]
        centers = np.interp(np.arange(np.ceil(phase[0]), np.ceil(phase[-1])), phase, idx)
        centers = np.r_[centers, centers[-1]+step[-1], centers[-1]+2*step[-1]]
        f = np.clip((centers-attack)/(length-attack), 0, 1)
        if ms > 285:
            f += .074*np.sin(2*np.pi*f)
        held = d.get("sustain", False) and ms > 300
        if held:
            f = np.interp(f, [0,.085,.45,.84,1], [0,.19,.44,.70,1])
        f **= d.get("warp", 1)
        if ms > d.get("long_after_ms", 165):
            f **= d.get("long_warp", 1)
        pos = marks[0] + f*(marks[-1]-marks[0])
        loc = np.interp(pos, marks, np.arange(len(marks)))
        left = np.clip(loc.astype(int), 0, len(marks)-2)
        frac = loc-left
        width = step[np.clip(centers.astype(int), 0, length-1)]*1.015
        scale = ev.get("scale", np.clip((hz(midi)*np.median(periods)/SR)**.61, .55, 1.58))
        if self.dll or hasattr(self,'exporter'):
            from native_core import pulses,grains
            rows=pulses(marks,periods,scale,centers,width,left,frac)
            if hasattr(self,'exporter'):
                return self.exporter.write(self,ev,q,rows,attack,ahead,length,held,d,marks)
            y=grains(self.dll,q,rows,length)
        else:
            # Chunk the pulse matrix for long vowels.
            y = np.zeros(length)
            weights = np.zeros(length)
            grid = np.arange(len(q))
            for start in range(0, len(centers), 256):
                sl = slice(start, start+256)
                half = int(width[sl].max())+1
                ix = np.round(centers[sl]).astype(int)[:,None] + np.arange(-half,half+1)
                off = ix-centers[sl,None]
                win = .5+.5*np.cos(np.pi*np.clip(off/width[sl,None],-1,1))
                grains = 0
                for j, wt in ((left[sl], 1-frac[sl]), (left[sl]+1, frac[sl])):
                    speed = scale*(periods[j]/np.median(periods))**.77
                    grains += wt[:,None]*np.interp(marks[j,None]+off*speed[:,None],grid,q)
                ok = (ix >= 0) & (ix < length)
                np.add.at(y, ix[ok], (win*grains)[ok])
                np.add.at(weights, ix[ok], win[ok])
            y /= np.maximum(weights, .45)
        if attack:
            h = max(0, marks[0]-attack-(frames(7) if d.get("sibilant") else 0))
            consonant = q[h:h+attack].copy()
            if d.get("sibilant"):
                consonant *= min(1.06, .60*np.std(y[attack:])/max(1e-5,np.std(consonant)))
            if held and "breath" in d:
                other, a, b = d["breath"]
                breath = self.clip(other)[frames(a):frames(b)]
                if len(breath) >= attack:
                    consonant = breath[-attack:]*min(2., .34*np.std(y[attack:])/max(1e-5,np.std(breath)))
            fade = min(frames(4),attack)
            alpha = .5+.5*np.cos(np.pi*np.clip((idx[:attack]-attack+fade)/fade,0,1))
            y[:attack] += alpha*(consonant-y[:attack])
        y = signal.sosfiltfilt(signal.butter(2,[min(100,hz(midi)*.7),14600],btype="bandpass",fs=SR,output="sos"),y)
        y *= np.sin(np.pi/2*np.clip(idx/(.0038*SR),0,1))**2
        y *= np.sin(np.pi/2*np.clip((length-1-idx)/min(.028*SR,length*.16),0,1))**2
        y *= np.interp(u,[0,.2,.75,1],[1,1,.953,.84])
        if held:
            y *= np.interp(u,[0,.095,.28,.65,.83,1],[.64,1.02,.91,1,.91,.51])
        if d.get("front_boost"):
            y *= np.interp(u,[0,.14,.36,1],[1.35,1.26,1,.98])
        y /= max(.0001,np.sqrt((y@y)/n))
        if "band_db" in ev:
            lo, hi, gain = ev["band_db"]
            bp = signal.butter(2,[lo,hi],btype="bandpass",fs=SR,output="sos")
            y += (10**(gain/20)-1)*signal.sosfiltfilt(bp,y)
        if "gain_db" in ev:
            y *= 10**(np.interp(t*1000,*zip(*ev["gain_db"]))/20)
        return y, ahead

