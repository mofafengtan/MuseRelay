"""Local CC0 concept search and source-bound, opt-in tonal checks."""
import copy
import gzip
import json
import re
from functools import lru_cache
from pathlib import Path

REV = '355893cfe84a764e2994696218471e5008922804'
SRC = 'https://github.com/music-comp/ai-music-theory/blob/'+REV+'/concept-cards/'
C = '21st-century-classroom/'
O = 'open-music-theory/'
F = 'fundamentals-music-comp/'
TERMS = {
    '和声功能 功能和声':C+'harmonic-function', '属七 属和弦':C+'dominant-seventh-chord',
    '解决 属七 导音':C+'v7-to-i-voice-leading','七音':C+'seventh-chord-resolution',
    '终止式 终止 收束':C+'perfect-authentic-cadence','半终止':O+'half-cadence',
    '阻碍终止':O+'deceptive-cadence','转调':C+'modulation','声部进行 声部连接':O+'voice-leading',
    '平行五度 平行八度 对位':O+'parallel-fifths-octaves','交叉':O+'voice-crossing',
    '经过音 非和弦音':O+'passing-tone','邻音 辅助音':O+'neighbor-tone',
    '动机 主题':C+'motive','碎片 压缩 动机发展':C+'motivic-fragmentation',
    '乐句 乐段 问答':O+'period','乐句 句式 陈述 延续':O+'sentence',
    '模进':F+'pattern-and-sequence-in-elaboration','变奏 重复 发展':F+'variation-methods',
    '伴奏 织体 钢琴':F+'accompaniment-types','音域':C+'voice-ranges',
    '旋律':C+'rules-of-melody','和声 和弦':C+'harmonic-function',
}
BIND = {'sequence':F+'pattern-and-sequence-in-elaboration','resolution':C+'v7-to-i-voice-leading','cadence':C+'perfect-authentic-cadence',
        'crossing':O+'voice-crossing','parallel':O+'parallel-fifths-octaves',
        'repetition':F+'variation-methods','fragment':C+'motivic-fragmentation'}
TASKS = {'sequence':'按指定的调内级数模进，保留起音与时值。',
    'resolution':'仅对标明的属七到主和弦连接，检查外声部导音上行、七音下行。',
    'cadence':'指定完全正格终止时检查低音属到主与旋律末音，另核实和弦及转位。',
    'parallel':'严格写作检查成对声部同向五度和八度。流行风格不默认改写。',
    'crossing':'检查同起点的高低声部次序。',
    'repetition':'保留基本动机；连续原样重复时考虑改变尾部落点。',
    'fragment':'对照前后半句起音与动机长度，考虑缩短材料并导向终止。'}


@lru_cache(maxsize=1)
def cards():
    return json.loads(gzip.decompress(Path(__file__).with_name('theory.json.gz').read_bytes()))


def card(key):
    title,summary,links = cards()[key]
    return dict(id=key,title=title,definition=summary,related=links[:10],url=SRC+key+'.md')


def search(query,limit=12):
    q = query.lower().strip()
    found = [v for ks,v in TERMS.items() if any(k in q for k in ks.split())]
    words = set(re.findall('[a-z0-9]+',q))
    if words:
        matches = []
        for k,(title,_,tags) in cards().items():
            text = (title+' '+k.split('/')[-1]+' '+' '.join(tags)).lower()
            hits = words.intersection(re.findall('[a-z0-9]+',text))
            if hits:
                matches.append((title.lower()!=q,-len(hits),len(title),k))
        found.extend(x[-1] for x in sorted(matches))
    return [card(k) for k in list(dict.fromkeys(found))[:limit]]


def _int(value):
    return type(value) is int


def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _str_list(value, field):
    if not isinstance(value, (list, tuple)) or not all(isinstance(x, str) and x for x in value):
        raise ValueError(f'{field} must be a list of non-empty strings')
    return list(value)


def _validate_spec(spec, tracks=None):
    if not isinstance(spec, dict):
        raise ValueError('theory spec must be an object')
    if 'melody' in spec and (not isinstance(spec['melody'], str) or not spec['melody']):
        raise ValueError('melody must be a non-empty string')
    if 'motif_notes' in spec:
        w = spec['motif_notes']
        if not _int(w) or w < 2:
            raise ValueError('motif_notes must be an integer >= 2')
    if 'editable' in spec:
        _str_list(spec['editable'], 'editable')
    if 'locks' in spec:
        for item in _str_list(spec['locks'], 'locks'):
            if '.' not in item:
                raise ValueError(f'invalid lock format: {item!r}')
            tname, idx = item.rsplit('.', 1)
            if not tname or not idx.isdigit():
                raise ValueError(f'invalid lock format: {item!r}')
    if 'sequence' in spec and spec['sequence'] is not None:
        seq = spec['sequence']
        if not isinstance(seq, (list, tuple)) or len(seq) != 4 or not all(_int(v) for v in seq):
            raise ValueError('sequence must be [start, dest, count, steps] integers')
        pcs = spec.get('scale')
        if not isinstance(pcs, (list, tuple)) or len(pcs) != 7 or not all(_int(v) and 0 <= v <= 11 for v in pcs) or len(set(pcs)) != 7:
            raise ValueError('expected seven distinct pitch classes in 0..11')
    if 'fragment' in spec and spec['fragment'] is not None:
        frag = spec['fragment']
        if not isinstance(frag, (list, tuple)) or len(frag) != 2 or not all(_num(v) for v in frag):
            raise ValueError('fragment must be [left, right] seconds')
        if frag[0] < 0 or frag[1] <= frag[0]:
            raise ValueError('fragment requires 0 <= left < right')
    if 'voices' in spec and spec['voices'] is not None:
        pairs = spec['voices']
        if not isinstance(pairs, (list, tuple)) or len(pairs) != 2 or not all(isinstance(v, str) and v for v in pairs) or pairs[0] == pairs[1]:
            raise ValueError('voices must be two distinct track names')
        if tracks is not None and (pairs[0] not in tracks or pairs[1] not in tracks):
            raise ValueError('voices tracks not found in score')
    if 'strict' in spec and not isinstance(spec['strict'], bool):
        raise ValueError('strict must be a boolean')
    if spec.get('v7') or spec.get('pac'):
        root = spec.get('tonic_pc')
        if not _int(root) or not 0 <= root <= 11 or spec.get('mode') not in ('major', 'minor'):
            raise ValueError('supply tonic_pc (0..11) and mode (major/minor)')
    if 'v7' in spec and spec['v7'] is not None:
        v7 = spec['v7']
        if not isinstance(v7, (list, tuple)):
            raise ValueError('v7 must be a list of [track, index] pairs')
        for pair in v7:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not isinstance(pair[0], str) or not _int(pair[1]):
                raise ValueError('each v7 item must be [track, index]')
            if tracks is not None and pair[0] not in tracks:
                raise ValueError(f'v7 track not found: {pair[0]!r}')
    if spec.get('pac'):
        bass_name = spec.get('bass')
        if not isinstance(bass_name, str) or not bass_name:
            raise ValueError('pac requires bass track name')
        if tracks is not None and bass_name not in tracks:
            raise ValueError(f'bass track not found: {bass_name!r}')


def plan(intent='',spec=None):
    spec = {} if spec is None else spec
    _validate_spec(spec)
    chosen = search(intent or '动机发展 乐句 伴奏 和声功能 终止式')
    active = ['repetition','fragment']
    if spec.get('sequence'):
        active.append('sequence')
    if spec.get('voices'):
        active.append('crossing')
        if spec.get('strict'):
            active.append('parallel')
    if spec.get('v7'):
        active.append('resolution')
    if spec.get('pac'):
        active.append('cadence')
    sources = {c['id']:c for c in chosen}
    for rule in active:
        sources[BIND[rule]]=card(BIND[rule])
    return dict(revision=REV,intent=intent,theory=spec,concepts=list(sources.values()),
                constraints={r:dict(source=BIND[r],action=TASKS[r]) for r in active})


def parts(score):
    if not isinstance(score, dict):
        raise ValueError('score must be an object')
    raw = score['tracks'] if 'tracks' in score else {'lead':score.get('lead',[])}
    if not isinstance(raw, dict):
        raise ValueError('tracks must be an object')
    return raw


def inspect(score,brief):
    spec = score.get('theory',{})
    tracks = parts(score)
    _validate_spec(spec, tracks)
    issues = []
    def flag(rule,name,i,reason,to=None):
        issues.append(dict(rule=rule,source=brief['constraints'][rule]['source'],
                           track=name,index=i,reason=reason,suggest=to))
    name = spec.get('melody','lead')
    lead = tracks.get(name,[])
    width = spec.get('motif_notes',4)
    if len(lead)>=2*width:
        def signature(group):
            return [(n[1]-group[0][1],round(n[0]-group[0][0],2)) for n in group]
        if signature(lead[:width])==signature(lead[width:2*width]) and lead[0][1]==lead[width][1]:
            flag('repetition',name,width,'开头两组起音及音高相同，核对是否有意重复')
    if spec.get('sequence'):
        start,dest,count,steps = spec['sequence']
        if not (0<=start<start+count<=dest and dest+count<=len(lead)):
            raise ValueError('invalid sequence span')
        pcs = spec['scale']
        scale = [k for k in range(128) if k%12 in pcs]
        for j in range(count):
            k = lead[start+j][1]
            if k not in scale:
                continue
            pos = scale.index(k)+steps
            if 0<=pos<len(scale) and lead[dest+j][1]!=scale[pos]:
                flag('sequence',name,dest+j,'目标句没有保留指定的调内模进',scale[pos])
    if spec.get('fragment') and len(lead)>=4:
        left,right = spec['fragment']
        a = sum(left<=e[0]<right for e in lead)
        b = sum(right<=e[0]<2*right-left for e in lead)
        if b<=a:
            flag('fragment',name,0,'指定延续段起音未增加，仅作节奏密度提示')
    pairs = spec.get('voices')
    if pairs:
        low,high = pairs
        a,b = tracks[low],tracks[high]
        by_time = {round(n[0],3):i for i,n in enumerate(a)}
        prev = None
        for j,event in enumerate(b):
            i = by_time.get(round(event[0],3))
            if i is None:
                continue
            l,h = a[i][1],event[1]
            if l>h:
                flag('crossing',high,j,'高声部低于低声部')
            if prev and spec.get('strict') and (l-prev[0])*(h-prev[1])>0:
                from music21 import voiceLeading, pitch
                q = voiceLeading.VoiceLeadingQuartet(*(pitch.Pitch(midi=v) for v in (prev[1],h,prev[0],l)))
                if q.parallelFifth() or q.parallelOctave():
                    flag('parallel',high,j,'同向平行完全五度或八度')
            prev = (l,h)
    if spec.get('v7') or spec.get('pac'):
        root = spec['tonic_pc']
        for track,i in spec.get('v7',[]):
            notes = tracks[track]
            if not 0<=i<len(notes)-1:
                raise ValueError('invalid V7 event')
            k = notes[i][1]
            degree = (k-root)%12
            target = k+1 if degree==11 else k-(1 if spec['mode']=='major' else 2) if degree==5 else None
            if target is not None and notes[i+1][1]!=target:
                flag('resolution',track,i+1,'标注 V7 的倾向音未按严格方案解决',target)
        if spec.get('pac'):
            bass = tracks[spec['bass']]
            if len(bass)<2 or not lead:
                raise ValueError('cadence needs bass and melody')
            if [(e[1]-root)%12 for e in bass[-2:]]!=[7,0]:
                flag('cadence',spec['bass'],len(bass)-1,'低音末两音未构成属至主')
            if lead[-1][1]%12!=root:
                k=lead[-1][1]
                flag('cadence',name,len(lead)-1,'指定正格终止的旋律未落主音',k+(root-k+6)%12-6)
    return issues


def evaluate(score,repair=False):
    spec = score.get('theory',{})
    tracks = parts(score)
    _validate_spec(spec, tracks)
    brief = plan(score.get('intent',score.get('idea','')),spec)
    if not any(tracks.values()):
        return dict(plan=brief,before=[],after=[],changes=[],status='no_notes'),copy.deepcopy(score)
    before = inspect(score,brief)
    candidate = copy.deepcopy(score)
    current = before
    changes = []
    editable = set(spec.get('editable',[]))
    locks = set(spec.get('locks',[]))
    for item in before if repair else ():
        name,i,k = item['track'],item['index'],item['suggest']
        if k is None or not 0<=k<=127 or name not in editable or name in ('vocals','drums'):
            continue
        if name+'.'+str(i) in locks:
            continue
        note = parts(candidate)[name][i]
        old = note[1]
        if abs(k-old)>2:
            continue
        note[1]=k
        after = inspect(candidate,brief)
        def ids(rows):
            return {(x['rule'],x['track'],x['index']) for x in rows}
        if ids(after)<ids(current):
            changes.append(dict(track=name,index=i,old=old,new=k,source=item['source']))
            current=after
        else:
            note[1]=old
    return dict(plan=brief,before=before,after=current,changes=changes,
                status='needs_listening'),candidate


def execute(req,out):
    if not isinstance(req, dict):
        raise ValueError('request must be an object')
    action = req.get('action','plan')
    if action=='plan':
        result=plan(req.get('intent',''),req.get('theory'))
        if out:
            folder=Path(out)
            folder.mkdir(parents=True)
            (folder/'plan.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        return result
    if not out:
        raise ValueError('audit and repair require --out')
    if action not in ('audit','repair'):
        raise ValueError('unknown theory action')
    if not req.get('score'):
        raise ValueError('audit and repair require score path')
    score = json.loads(Path(req['score']).read_text(encoding='utf-8-sig'))
    report,updated = evaluate(score,action=='repair')
    if req.get('plan'):
        original=json.loads(Path(req['plan']).read_text(encoding='utf-8-sig'))
        if original!=report['plan']:
            raise ValueError('plan does not match current knowledge and intent')
    folder = Path(out)
    folder.mkdir(parents=True)
    for name,data in [('review',report),('score',updated)]:
        (folder/(name+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    return dict(before=len(report['before']),after=len(report['after']),changes=report['changes'])
