"""From stereo PCM to draft parts, then from explicit agent scores to isolated returns."""
from pathlib import Path
import json, os, subprocess, sys, tempfile, hashlib
import numpy as np
from scipy import signal
from scipy.io import wavfile
import mido
from voice import decode, SR
from experience import recall

ROLES = ('vocals','drums','bass','other')
GM = {'vocals':53,'drums':0,'bass':33,'other':0,'piano':0,'strings':48,'lead':0}
WEIGHTS = {'hd2.pt':'a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816',
           'nmp.onnx':'2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec'}


def save(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')


def models(req):
    return Path(req.get('models') or os.getenv('MUSERELAY_ENSEMBLE') or
                Path(os.getenv('LOCALAPPDATA',Path.home()))/'MuseRelay/models/ensemble')


def midi(path, tracks, bpm, phrases=()):
    tempo = mido.bpm2tempo(bpm)
    mid = mido.MidiFile(ticks_per_beat=960)
    mid.add_track('tempo').append(mido.MetaMessage('set_tempo',tempo=tempo))
    for i,(name,notes) in enumerate(tracks.items()):
        ch = 9 if name=='drums' else i
        tr = mid.add_track(name)
        tr.append(mido.Message('program_change',channel=ch,program=GM[name]))
        events = []
        for start,key,d,v in notes:
            events.extend([(start,1,key,v),(start+d,0,key,0)])
        prev = 0
        for t,on,key,v in sorted(events):
            tick = round(mido.second2tick(t,960,tempo))
            tr.append(mido.Message('note_on' if on else 'note_off',channel=ch,
                                   note=int(key),velocity=int(v),time=tick-prev))
            prev = tick
    if phrases:
        mid.charset = 'utf8'
        tr = mid.add_track('lyrics')
        prev = 0
        for c in sorted(phrases,key=lambda e:e['time']):
            tick = round(mido.second2tick(c['time'],960,tempo))
            tr.append(mido.MetaMessage('lyrics',text=c['text'],time=tick-prev))
            prev = tick
    mid.save(path)


def write_parts(folder,tracks,bpm):
    midi(folder/'all.mid', tracks,bpm)
    for role,notes in tracks.items():
        midi(folder/(role+'.mid'),{role:notes},bpm)


def pitches(y, session, role):
    a = signal.resample_poly(y,1,2)
    pad = 16*256
    z = np.pad(a,(pad,43844))
    frames = []
    for i in range(0,len(a),140*256):
        note,onset = session.run(['StatefulPartitionedCall:1','StatefulPartitionedCall:2'],
                                  {session.get_inputs()[0].name:z[i:i+43844][None,:,None]})
        frames.append(np.stack((note[0,16:156],onset[0,16:156])))
    p,q = np.concatenate(frames,axis=1)
    hop = 256/22050
    events = []
    low, high = {'vocals':(45,88),'bass':(23,61),'other':(26,103)}[role]
    for k in range(low-21, high-20):
        v = p[:,k]
        score = np.maximum(q[:,k],v-np.roll(v,3))
        for j in signal.find_peaks(score,height=.36,distance=7)[0]:
            end = j+1
            while end < len(v) and v[end]>.23 and (end-j<7 or q[end,k]<.42):
                end += 1
            if end-j>=6 and j*hop<len(y)/SR:
                events.append([round(j*hop,4),int(k+21),round(min((end-j)*hop,len(y)/SR-j*hop),4),
                               int(np.clip(120*v[j:end].mean(),20,120))])
    return sorted(events)


def hits(y):
    result = []
    for key,band in [(36,(35,115)),(38,(180,1800)),(42,(6500,14000))]:
        x = signal.sosfilt(signal.butter(3,band,fs=SR,btype='bandpass',output='sos'),y)
        env = np.sqrt(np.mean(x[:len(x)//441*441].reshape(-1,441)**2,axis=1))
        peaks = signal.find_peaks(env,distance=10,prominence=max(.001,env.max()*.15))[0]
        for j in peaks:
            result.append([round(max(0,int(j)-2)*.01,3),key,.08,int(30+90*env[j]/env.max())])
    return sorted(result)


def profile(tracks):
    info = {}
    for role, notes in tracks.items():
        if not notes:
            continue
        keys = np.array([n[1] for n in notes])
        info[role] = dict(count=len(notes),register=[int(keys.min()),int(keys.max())],
                          median_duration=float(np.median([n[2] for n in notes])))
    return info


def prepare(req,out):
    import onnxruntime as ort
    out = Path(out)
    out.mkdir(parents=True)
    m = models(req)
    for name,digest in WEIGHTS.items():
        with (m/name).open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=digest:
                raise ValueError('check model '+name)
    x = decode(req['audio'],2)
    if not SR<=len(x)<=SR*180 or not np.isfinite(x).all():
        raise ValueError('expected 1–180s PCM')
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        p = Path(tmp)
        np.save(p/'mix.npy',x)
        worker = os.getenv('MUSERELAY_TORCH_PYTHON')
        if not worker and (m/'python.txt').exists():
            worker = (m/'python.txt').read_text(encoding='utf-8-sig').strip()
        subprocess.run([worker or sys.executable,
                        str(Path(__file__).with_name('stem_worker.py')),str(p),str(m/'hd2.pt')],check=True)
        return analyze(p,out,req,ort)


def analyze(p,out,req,ort):
    x = np.load(p/'mix.npy')
    session = ort.InferenceSession(str(models(req)/'nmp.onnx'),providers=['CPUExecutionProvider'])
    tracks = {}
    total = np.zeros_like(x)
    for role in ROLES:
        a = np.load(p/(role+'.npy'))
        if not np.isfinite(a).all():
            raise ValueError('invalid stem')
        wavfile.write(out/(role+'.wav'),SR,a)
        total += a
        y = a.mean(1)
        tracks[role] = hits(y) if role=='drums' else pitches(y,session,role)
    error = float(np.max(abs(x-total)))
    if error>1e-5:
        raise ValueError('stem sum mismatch')
    bpm = float(req.get('bpm',120))
    write_parts(out,tracks,bpm)
    report = dict(device=(p/'device.txt').read_text(),seconds=len(x)/SR,sum_error=error,
                  pcm_sha256=hashlib.sha256(x.tobytes()).hexdigest(),profile=profile(tracks))
    save(out/'draft.json',dict(bpm=bpm,tracks=tracks,lyrics=req.get('lyrics',[]),status='transcription_draft'))
    from theory import plan
    save(out/'theory-plan.json',plan(req.get('intent',''),req.get('theory')))
    report['guide'] = recall(req.get('intent','音色 主题回归 层次 歌词 唱法 衔接 留白'),req.get('project'))['general']
    save(out/'analysis.json',report)
    return report

PATCH = {'piano':'acoustic_grand_piano','lead':'acoustic_grand_piano',
         'bass':'electric_bass_finger','strings':'string_ensemble_1'}


def instrument(root, role, note, cache):
    choices = {}
    for f in root.glob(PATCH[role]+'_*.mp3'):
        tag = f.stem.split('_')[-1]
        if tag[0] in 'CF' and tag[1:].isdigit():
            choices[(int(tag[1:])+1)*12+(5 if tag[0]=='F' else 0)] = f
    if not choices:
        raise ValueError('missing samples: '+role)
    k = min(choices,key=lambda n:(abs(n-note),n))
    if choices[k] not in cache:
        data = decode(choices[k],2)
        active = np.where(abs(data).max(1)>.001)[0]
        cache[choices[k]] = data[max(0,active[0]-150):].copy()
    if (role,note) not in cache:
        cache[role,note] = signal.resample_poly(cache[choices[k]],1000,round(1000*2**((note-k)/12)),axis=0)
    return cache[role,note]


def sing_clip(x,semitones):
    if not semitones:
        return x.copy()
    import parselmouth as pm
    from parselmouth.praat import call
    sound = pm.Sound(x.mean(1),SR)
    obj = call(sound,'To Manipulation',.01,95,950)
    tier = call(obj,'Extract pitch tier')
    call(tier,'Multiply frequencies',0,sound.duration,2**(semitones/12))
    call([tier,obj],'Replace pitch tier')
    y = call(obj,'Get resynthesis (overlap-add)').values[0]
    return np.repeat(y[:,None],2,axis=1).astype('f')


def audit(score, reference):
    tracks = score['tracks']
    rules = recall(score.get('intent','主题回归 层次 留白 唱法 歌词 衔接 音色'),score.get('project'))
    used = [v for v in rules['general'] if v['direct']]
    checks = {}
    for name, event in tracks.items():
        if not event or name not in (*PATCH,'vocals','drums'):
            raise ValueError('missing or unknown part '+name)
        for t,k,d,v in event:
            if not (score['start']<=t<t+d<=score['end'] and 0<=k<=127 and 1<=v<=127):
                raise ValueError('out of bounds '+name)
    lead = [e[1] for e in tracks.get('lead',[])]
    if lead:
        checks['motif'] = any(lead[i:i+3]==lead[:3] and lead[i+3]!=lead[3] for i in range(3,len(lead)-3))
    if 'drums' in tracks:
        checks['space'] = tracks['drums'][0][0]-score['start'] >= 240/score['bpm']
    checks['words'] = all(c.get('text') for c in score.get('phrases',[]))
    checks['vocal'] = all(abs(c.get('shift',0))<=4 for c in score.get('phrases',[]))
    chords = score.get('chords',[])
    misses = []
    for role in ('bass','lead','piano'):
        for t,k,d,v in tracks.get(role,[]):
            for time,pcs in chords:
                if abs(time-t)<.035 and k%12 not in pcs:
                    misses.append([role,t,k])
    matches = {scope:[v['id'] for v in items] for scope,items in rules.items()
               if scope not in ('general','pending','theory')}
    return dict(rules=used,experience_ids=matches,checks=checks,review_accents=misses,
                source_profile=reference,score_profile=profile(tracks),status='needs_listening')


def outline(notes):
    line = []
    for t,k,d,v in sorted(notes,key=lambda e:(e[0],-e[3])):
        if line and t-line[-1][0]<.045:
            continue
        if line:
            line[-1][2] = min(line[-1][2],t-line[-1][0])
        line.append([t,k,d,v])
    return line


def perform(req,out):
    folder = Path(req['prepared'])
    score = json.loads(Path(req['score']).read_text(encoding='utf-8-sig'))
    meta = json.loads((folder/'analysis.json').read_text(encoding='utf8'))
    x = decode(req['audio'],2)
    if hashlib.sha256(x.tobytes()).hexdigest()!=meta['pcm_sha256']:
        raise ValueError('different source')
    from theory import evaluate
    report = audit(score,meta['profile'])
    report['theory'],_ = evaluate(score)
    first = len(x)
    if round(SR*score['start'])!=first or score['end']<=score['start']:
        raise ValueError('source duration mismatch')
    out = Path(out)
    out.mkdir(parents=True)
    if ('vocals' in score['tracks']) != bool(score.get('phrases')):
        raise ValueError('supply vocal phrases and a corresponding MIDI part together')
    n = round(SR*score['end'])
    result = np.zeros((n,2),'f')
    result[:first] = x
    cache = {}
    buses = {}
    def put(bus,time,data,duration,level,release=.06,attack=.003):
        i = round(time*SR)
        a = data[:min(n-i,round(duration*SR))].copy()
        if i<first or not len(a) or not np.isfinite(a).all():
            raise ValueError('invalid clip')
        for edge,seconds in [(a,attack),(a[::-1],release)]:
            m = min(len(edge)//2,round(seconds*SR))
            edge[:m] *= np.linspace(0,1,m)[:,None]
        bus[i:i+len(a)] += a*level

    for name,notes in score['tracks'].items():
        bus = buses[name] = np.zeros_like(result)
        if name=='vocals':
            continue
        if name=='drums':
            drums = decode(folder/'drums.wav',2)
        for t,k,d,v in notes:
            if name=='drums':
                a,b = score['kit'][str(k)]
                y = drums[round(a*SR):round(b*SR)]
            else:
                y = instrument(models(req),name,k,cache)
            gain = score['gain'][name]*v/100/max(.015,float(abs(y).max()))
            put(bus,t,y,d,gain,min(d*.35,.24) if name!='drums' else .026)
    if score.get('phrases'):
        vocal = decode(folder/'vocals.wav',2)
        for c in score['phrases']:
            if 'clip' in c:
                clip = decode(c['clip'],2)
                dur = c.get('duration',len(clip)/SR)
                if dur<=0 or c['time']+dur>score['end']:
                    raise ValueError('invalid voice clip')
                y = sing_clip(clip,c.get('shift',0))
                put(buses['vocals'],c['time'],y,dur,c['gain'],.047,.013)
            else:
                a,b = c['source']
                if not 0<=a<b<=len(vocal)/SR or c['time']+b-a>score['end']:
                    raise ValueError('invalid voice slice')
                y = sing_clip(vocal[round(a*SR):round(b*SR)],c['shift'])
                put(buses['vocals'],c['time'],y,b-a,c['gain'],.047,.013)
    tail = buses['release'] = np.zeros_like(result)
    size = min(first-1,n-first,round(SR*.18))
    tail[first:first+size] = x[-2:-2-size:-1]*np.exp(-np.arange(size)[:,None]/(SR*.032))
    for delay,gain in ((.21,.19),(.42,.095)):
        j = round(SR*delay)
        m = min(n-first,j,first)
        tail[first:first+m] += x[first-m:first]*np.linspace(1,0,m)[:,None]*gain
    for name,bus in buses.items():
        if name!='release':
            for delay,level in ((.051,.07),(.128,.048),(.235,.027)):
                j = round(SR*delay)
                bus[j:] += bus[:-j,::-1]*level
        m = min(n-first,SR//2)
        bus[-m:] *= np.linspace(1,0,m)[:,None]
        result[first:] += bus[first:]
    peak = float(abs(result[first:]).max())
    if not np.isfinite(peak) or peak<1e-5:
        raise ValueError('invalid render')
    scale = min(1,.97/peak)
    if 'return_db' in score:
        from scipy.ndimage import maximum_filter1d, uniform_filter1d
        gain = float(score['return_db'])
        if not -12 <= gain <= 9:
            raise ValueError('return_db outside -12..9')
        ceiling = maximum_filter1d(abs(result[first:]).max(axis=1),size=4411)
        envelope = np.minimum(10**(gain/20),.97/np.maximum(ceiling,1e-8))
        curve = uniform_filter1d(envelope,size=2205)[:,None]
        scale = float(curve.max())
        report['gain_min'] = float(curve.min())
        for bus in buses.values():
            bus[first:] *= curve/scale
        result[first:] *= curve/scale
    result[first:] *= scale
    for name,bus in buses.items():
        wavfile.write(out/(name+'.wav'),SR,bus*scale)
    wavfile.write(out/'mix.wav',SR,result)
    check = wavfile.read(out/'mix.wav')[1]
    if not np.array_equal(check[:first],x):
        raise ValueError('prefix changed')
    report.update(protected_samples=first,scale=scale,seconds=n/SR)
    write_parts(out,score['tracks'],score['bpm'])
    midi(out/'all.mid',score['tracks'],score['bpm'],score.get('phrases',[]))
    if score.get('phrases'):
        midi(out/'vocals.mid',{'vocals':score['tracks']['vocals']},score['bpm'],score['phrases'])
    import style
    report['style'] = {}
    for role in score['tracks']:
        query = dict(role=role,scope='phrase',midi=str(out/(role+'.mid')),start=score['start'],end=score['end'])
        if score.get('artist'):
            query['artist'] = score['artist']
        if style.dossier(query) and role in ('lead','bass','vocals'):
            try:
                ref = out/(role+'-outline.mid')
                midi(ref,{role:outline(score['tracks'][role])},score['bpm'])
                query['midi'] = str(ref)
                hits = style.match(query)
                report['style'][role] = [dict(id=h['id'],gaps=h['gaps']) for h in hits[:3]]
            except (ValueError,FileNotFoundError) as exc:
                report['style'][role] = {'unavailable':str(exc)}
        else:
            report['style'][role] = []
    save(out/'score.json',score)
    save(out/'review.json',report)
    return dict(seconds=n/SR,scale=scale,checks=report['checks'],status='needs_listening')
