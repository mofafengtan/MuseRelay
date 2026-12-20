"""Evidence-based review shared by all interfaces."""
from collections import Counter
from knowledge import lookup

def assess(cfg,report):
    counts=Counter(r[1] for r in report['review'])
    findings=[dict(kind=k,count=v,stage='export' if k.startswith('mp3') else 'voice')
              for k,v in counts.items()]
    if report.get('encoded',{}).get('full_scale_samples') and not counts['mp3_peak_overload']:
        findings.append(dict(kind='full_scale',stage='export'))
    if cfg.get('units'):
        unused=sorted(set(cfg['units'])-set(cfg['lyrics']))
        if unused:
            findings.append(dict(kind='unused_samples',keys=unused,stage='lyrics'))
    return dict(status='review' if findings else 'measured_ok',findings=findings,
                evidence=['score','rendered PCM']+(['decoded MP3'] if 'encoded' in report else []),
                unchecked=['听感与意图匹配','可懂度','个人偏好'])


def review(cfg,report):
    result=assess(cfg,report)
    topics={'stretch':'stretch','unused_samples':'words','onset_ms':'words','late_attack_ms':'words'}
    query=' '.join(dict.fromkeys(topics.get(f['kind'],'verify') for f in result['findings']))
    suggestions=[x for x in lookup(query) if x['direct']]
    return dict(result, suggestions=suggestions, notes=report['notes'],
                flags=len(report['review']), mode=report['mode'])
