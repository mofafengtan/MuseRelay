"""Two editable starting arrangements. Times are seconds after planning."""
import re
import numpy as np
from scipy.signal import butter, sosfilt
from voice import SR, hz
from audio_io import mido


def from_midi(path):
    m = mido.MidiFile(path, charset="latin1")
    if m.type == 2 or m.ticks_per_beat <= 0:
        raise ValueError("需要标准 PPQ 格式 0 或 1 MIDI")
    clock = 0
    tempo = None
    started, notes = {}, []
    for msg in m:
        clock += msg.time
        if msg.type == "set_tempo" and not tempo:
            tempo = msg.tempo
        if msg.type not in ("note_on", "note_off") or msg.channel == 9:
            continue
        pair = msg.channel, msg.note
        if msg.type == "note_on" and msg.velocity:
            started[pair] = (clock, msg.velocity)
        elif pair in started:
            t, vel = started.pop(pair)
            if clock-t >= .035:
                notes.append([round(t,6), msg.note, round(clock-t,6), round(.55+vel/230,3)])
    notes.sort()
    if not notes:
        raise ValueError("找不到旋律音符，请提供单轨主旋律 MIDI")
    if any(a[0]+a[2] > b[0]+.003 for a,b in zip(notes,notes[1:])):
        raise ValueError("这份 MIDI 有同时发声的音符，请让助手选出单声部旋律轨")
    return round(mido.tempo2bpm(tempo or 500000), 5), notes


def sketch(idea):
    """Offline fallback. The host agent can replace every note and parameter."""
    text = idea.lower()
    fast = any(w in text for w in ['燃','跑','追','战','快节奏','激烈','疾','热血','动感','chase','fast'])
    dark = any(w in text for w in ['暗','悬','夜','冷','忧','悲','雨','孤','伤','诡','dark','sad','rain'])
    light = any(w in text for w in ['可爱','活泼','阳光','欢快','明亮','happy'])
    soft = any(w in text for w in ['温柔','安静','舒缓','慢','眠','soft','slow'])
    match = re.search(r'(\d{2,3})\s*bpm',text)
    bpm = int(match[1]) if match else 144 if fast else 81 if soft else 118 if light else 96
    if not 45 <= bpm <= 210:
        raise ValueError('速度范围为 45–210 BPM')
    if dark or fast and not light:
        prog = [[38,53,57,60,64],[34,53,57,60,62],[41,53,57,60,67],[36,52,55,60,62],
                [38,53,57,60,64],[34,53,57,60,62],[33,52,55,57,61],[38,53,57,62,64]]
        line = [[69,72,74,76,77],[76,74,69,65,69],[72,69,67,65,67],[67,72,76,74],
                [69,72,74,77,81],[79,77,74,72,69],[73,76,79,76,73],[74,69,74]]
    else:
        prog = [[36,52,55,59,62],[31,50,55,57,59],[33,52,55,60,64],[29,52,55,57,60],
                [38,53,57,60,64],[31,50,55,59,64],[36,52,55,59,62],[36,52,55,60,64]]
        line = [[67,71,72,76,74],[71,69,67,62,67],[69,72,76,79,76],[72,69,67,64],
                [65,69,72,76,74],[71,74,76,79,74],[76,74,72,71,67],[64,67,72]]
    patterns = [[0,.75,1.5,2,3],[0,.5,1,2,2.75],[.25,.75,1.5,2.5,3],[0,1,1.75,2.5],
                [0,.5,1.5,2.25,3],[0,.75,1.5,2,3],[0,.5,1,2,2.75],[0,.75,1.5]]
    pulse = 60/bpm
    lead, backing = [], []
    def add(inst, at, pitch, dur, gain, pan=0):
        backing.append([inst,round(.12+at*pulse,6),pitch,round(dur*pulse,6),gain,pan])
    for i, chord in enumerate(prog):
        bar = i*4
        last = i == 7
        times = patterns[i]
        for j, (at, pitch, stop) in enumerate(zip(times,line[i],times[1:]+[3.88])):
            lead.append([round(.12+(bar+at)*pulse,6),pitch,round((stop-at)*pulse*.91,6),[1,.78,.95,.86,.9][j]])
        for j,pitch in enumerate(chord[1:]):
            add("pad",bar+j*.019,pitch,3.87,.047 if i<4 else .062,(j-1.5)*.34)
        for j in range(4 if last else 8):
            p = chord[1+[0,2,1,3,2,1,3,2][j]]
            add("keys",bar+j*.5,p+12,.67,.076 if j%2==0 else .048,(-1)**j*.44)
        for at in ([0] if last else [0,1.5,2,3.5] if fast else [0,2.5]):
            add("bass",bar+at,chord[0]+(12 if at==3.5 else 0),2.9 if last else .86 if fast else 1.4,.183)
        if i>=1 or fast:
            for at in ([0] if last else [0,1,2,3] if fast else [0,1.5,2.5] if i>=4 else [0,2.5]):
                add("kick",bar+at,36,.8,.32 if not soft else .2)
            if not last:
                for at in [1,3]:
                    add("snare",bar+at,38,.54,.15 if not soft else .083)
                for j in range(8):
                    add("hat",bar+j*.5,42,.17,.044 if j%2 else .026,.25)
        if fast and not last:
            for j in range(4):
                add("keys",bar+j+.25,chord[0]+24,.21,.068,-.32)
    return dict(bpm=bpm, lead=lead, arrangement=backing, timbre='bell' if light or soft else 'reedy')


def tone(inst,note,sec,seed):
    t=np.arange(max(1,round(sec*SR)))/SR
    phi=2*np.pi*hz(note)*t
    noise=np.random.default_rng(seed).normal(size=len(t)) if inst in ('snare','hat') else None
    if inst=='kick':
        x=np.sin(2*np.pi*(46*t+2.48*(1-np.exp(-t*48))))*np.exp(-t*11)
    elif inst=='snare':
        x=(sosfilt(butter(2,1150,fs=SR,btype='highpass',output='sos'),noise)*.48+np.sin(2*np.pi*182*t)*.7)*np.exp(-t*17)
    elif inst=='hat':
        x=sosfilt(butter(2,7600,fs=SR,btype='highpass',output='sos'),noise)*np.exp(-t*43)
    elif inst=='bass':
        x=(np.sin(phi)+.38*np.sin(2*phi)+.13*np.sin(3*phi)) * np.exp(-t*1.28)
    elif inst=='pad':
        x=(.5*np.sin(.996*phi)+.5*np.sin(1.004*phi)+.17*np.sin(2*phi))*np.minimum(1,t/.17)
    elif inst in ('keys','bell'):
        x=np.sin(phi+1.58*np.sin(phi*2.003)*np.exp(-t*13))*np.exp(-t*(5 if inst=='keys' else 2))
    elif inst=='reedy':
        a=phi+.16*np.sin(2*np.pi*5*t)*np.clip(t*3,0,1)
        x=(np.sin(a)+.28*np.sin(2*a)+.17*np.sin(3*a))*(.76+.24*np.exp(-t*6))
    else:
        raise ValueError("未知乐器 "+inst)
    rise=.012 if inst in ('reedy','bass') else .002
    fall=min(.16 if inst=='pad' else .045,sec*.26)
    return x*np.minimum(1,t/rise)*np.clip((t[-1]-t)/fall,0,1)**1.3
