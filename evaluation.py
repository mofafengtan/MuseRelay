"""Evidence-based review and before/after candidate judging shared by all interfaces."""
from collections import Counter
import math
from pathlib import Path
from knowledge import lookup
from project import load, read_json

UNCHECKED = ['听感与意图匹配', '可懂度', '个人偏好']
AUDIO_SECTIONS = ('lead', 'mix', 'encoded')
AUDIO_FIELDS = ('peak_dbfs', 'rms_dbfs', 'full_scale_samples', 'centroid_hz', 'seconds')
DEFAULT_PROTECTED = (
    ('flags', 'lower', 0.0),
    ('unused_samples', 'lower', 0.0),
    ('lead.full_scale_samples', 'lower', 0.0),
    ('mix.full_scale_samples', 'lower', 0.0),
    ('encoded.full_scale_samples', 'lower', 0.0),
)


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def assess(cfg, report):
    counts = Counter(r[1] for r in report['review'])
    findings = [dict(kind=k, count=v, stage='export' if k.startswith('mp3') else 'voice')
                for k, v in counts.items()]
    if report.get('encoded', {}).get('full_scale_samples') and not counts['mp3_peak_overload']:
        findings.append(dict(kind='full_scale', stage='export'))
    if cfg.get('units'):
        unused = sorted(set(cfg['units']) - set(cfg['lyrics']))
        if unused:
            findings.append(dict(kind='unused_samples', keys=unused, stage='lyrics'))
    return dict(status='review' if findings else 'measured_ok', findings=findings,
                evidence=['score', 'rendered PCM'] + (['decoded MP3'] if 'encoded' in report else []),
                unchecked=list(UNCHECKED))


def review(cfg, report):
    result = assess(cfg, report)
    topics = {'stretch': 'stretch', 'unused_samples': 'words', 'onset_ms': 'words', 'late_attack_ms': 'words'}
    query = ' '.join(dict.fromkeys(topics.get(f['kind'], 'verify') for f in result['findings']))
    suggestions = [x for x in lookup(query) if x['direct']]
    return dict(result, suggestions=suggestions, notes=report['notes'],
                flags=len(report['review']), mode=report['mode'])


def metrics(cfg, report, extra=None):
    """Extract comparable numeric readings; missing or non-finite values stay absent."""
    out = {}
    if isinstance(report.get('review'), list):
        counts = Counter(r[1] for r in report['review'] if isinstance(r, (list, tuple)) and len(r) >= 2)
        out['flags'] = float(len(report['review']))
        out['stretch_flags'] = float(counts['stretch'])
        out['onset_flags'] = float(counts['onset_ms'])
        out['late_attack_flags'] = float(counts['late_attack_ms'])
        out['mp3_overload_flags'] = float(counts['mp3_peak_overload'])
    if isinstance(cfg, dict):
        if cfg.get('units'):
            out['unused_samples'] = float(len(set(cfg['units']) - set(cfg.get('lyrics', []))))
        elif 'review' in report:
            out['unused_samples'] = 0.0
    for sec in AUDIO_SECTIONS:
        block = report.get(sec)
        if not isinstance(block, dict):
            continue
        for field in AUDIO_FIELDS:
            val = block.get(field)
            if _finite(val):
                out[f'{sec}.{field}'] = float(val)
    if extra is not None:
        if not isinstance(extra, dict):
            raise ValueError('自定义读数须为 JSON 对象')
        for key, val in extra.items():
            if _finite(val):
                out[str(key)] = float(val)
            else:
                out.pop(str(key), None)
    return out


def _eval_goal(spec, before, after):
    direction = spec.get('direction', 'lower')
    min_improve = float(spec.get('min_improve', 0.0))
    if min_improve < 0 or not math.isfinite(min_improve):
        raise ValueError('min_improve 须为非负有限数值')
    if direction == 'lower':
        improvement = before - after
    elif direction == 'higher':
        improvement = after - before
    elif direction == 'target':
        target = spec.get('target')
        if not _finite(target):
            raise ValueError('target 方向目标必须提供有限 target 数值')
        improvement = abs(before - float(target)) - abs(after - float(target))
    else:
        raise ValueError(f'未知目标方向: {direction}')
    improved = (improvement > 1e-12) if min_improve == 0.0 else (improvement >= min_improve - 1e-12)
    return round(improvement, 6), improved


def _eval_protect(spec, before, after):
    direction = spec.get('direction', 'lower')
    if direction == 'lower':
        limit = float(spec.get('max_regress', 0.0))
        if limit < 0 or not math.isfinite(limit):
            raise ValueError('max_regress 须为非负有限数值')
        regress = max(0.0, after - before)
        ok = regress <= limit + 1e-12
    elif direction == 'higher':
        limit = float(spec.get('max_regress', 0.0))
        if limit < 0 or not math.isfinite(limit):
            raise ValueError('max_regress 须为非负有限数值')
        regress = max(0.0, before - after)
        ok = regress <= limit + 1e-12
    elif direction == 'band':
        limit = float(spec.get('max_delta', spec.get('max_regress', 0.0)))
        if limit < 0 or not math.isfinite(limit):
            raise ValueError('max_delta 须为非负有限数值')
        regress = abs(after - before)
        ok = regress <= limit + 1e-12
    else:
        raise ValueError(f'未知保护方向: {direction}')
    return round(regress, 6), ok


def judge(baseline_cfg, baseline_report, candidate_cfg, candidate_report,
          goal=None, protect=None, loudness=None,
          baseline_metrics=None, candidate_metrics=None, include_defaults=True):
    """Compare candidate against baseline; only mark technical_candidate when all gates pass."""
    base_m = metrics(baseline_cfg, baseline_report, baseline_metrics)
    cand_m = metrics(candidate_cfg, candidate_report, candidate_metrics)

    goals = [dict(metric='flags', direction='lower')] if goal is None else ([goal] if isinstance(goal, dict) else list(goal))
    if not goals or not all(isinstance(g, dict) and g.get('metric') for g in goals):
        raise ValueError('goal 须为非空目标或目标列表，且包含 metric')

    prot_list = []
    seen_prot = set()
    if include_defaults:
        for metric_name, direction, max_reg in DEFAULT_PROTECTED:
            if metric_name in base_m:
                prot_list.append(dict(metric=metric_name, direction=direction, max_regress=max_reg))
                seen_prot.add(metric_name)
    if protect is not None:
        raw_prot = [protect] if isinstance(protect, dict) else list(protect)
        for item in raw_prot:
            if not isinstance(item, dict) or not item.get('metric'):
                raise ValueError('protect 项必须包含 metric')
            if item['metric'] in seen_prot:
                prot_list = [p for p in prot_list if p['metric'] != item['metric']]
            prot_list.append(dict(item))
            seen_prot.add(item['metric'])

    missing = []
    for sec in AUDIO_SECTIONS:
        if isinstance(baseline_report.get(sec), dict) and not isinstance(candidate_report.get(sec), dict):
            missing.append(f'candidate.{sec}')

    goal_results = []
    for spec in goals:
        m = spec['metric']
        if m not in base_m:
            missing.append(f'baseline.{m}')
        if m not in cand_m:
            missing.append(f'candidate.{m}')
        if m not in base_m or m not in cand_m:
            goal_results.append(dict(metric=m, direction=spec.get('direction', 'lower'),
                                     before=base_m.get(m), after=cand_m.get(m), improved=False, missing=True))
            continue
        imp, ok = _eval_goal(spec, base_m[m], cand_m[m])
        goal_results.append(dict(metric=m, direction=spec.get('direction', 'lower'),
                                 before=base_m[m], after=cand_m[m], improvement=imp, improved=ok))

    protected_results = []
    for spec in prot_list:
        m = spec['metric']
        if m not in base_m:
            missing.append(f'baseline.{m}')
        if m not in cand_m:
            missing.append(f'candidate.{m}')
        if m not in base_m or m not in cand_m:
            protected_results.append(dict(metric=m, direction=spec.get('direction', 'lower'),
                                          before=base_m.get(m), after=cand_m.get(m), ok=False, missing=True))
            continue
        reg, ok = _eval_protect(spec, base_m[m], cand_m[m])
        protected_results.append(dict(metric=m, direction=spec.get('direction', 'lower'),
                                      before=base_m[m], after=cand_m[m], regress=reg, ok=ok))

    loudness_check = None
    if loudness:
        lcfg = {} if loudness is True else dict(loudness)
        sec = lcfg.get('section') or ('mix' if isinstance(baseline_report.get('mix'), dict) else 'lead')
        if sec not in AUDIO_SECTIONS:
            raise ValueError(f'不支持的响度对比区段: {sec}')
        peak_limit = float(lcfg.get('peak_limit_dbfs', -0.1))
        rms_key, peak_key = f'{sec}.rms_dbfs', f'{sec}.peak_dbfs'
        needed = [(rms_key, base_m, 'baseline'), (rms_key, cand_m, 'candidate'),
                  (peak_key, base_m, 'baseline'), (peak_key, cand_m, 'candidate')]
        l_missing = [f'{side}.{k}' for k, tbl, side in needed if k not in tbl]
        if l_missing:
            missing.extend(l_missing)
            loudness_check = dict(section=sec, ok=False, missing=l_missing)
        else:
            restore_db = round(base_m[rms_key] - cand_m[rms_key], 4)
            restored_peak = round(cand_m[peak_key] + restore_db, 4)
            peak_ok = restored_peak <= peak_limit + 1e-9
            rechecks = []
            for spec, gres in zip(goals, goal_results):
                coupled = spec.get('loudness_coupled')
                if coupled is None:
                    coupled = spec['metric'] in (rms_key, peak_key)
                if coupled and not gres.get('missing'):
                    restored_val = round(gres['after'] + restore_db, 6)
                    imp_r, ok_r = _eval_goal(spec, gres['before'], restored_val)
                    rechecks.append(dict(metric=spec['metric'], restored_after=restored_val,
                                         improvement=imp_r, improved=ok_r))
            goals_still_ok = all(r['improved'] for r in rechecks)
            loudness_check = dict(section=sec, restore_db=restore_db, restored_peak_dbfs=restored_peak,
                                  peak_limit_dbfs=peak_limit, peak_ok=peak_ok,
                                  goal_rechecks=rechecks, goals_still_ok=goals_still_ok,
                                  ok=peak_ok and goals_still_ok)

    missing = list(dict.fromkeys(missing))
    reasons = []
    if missing:
        reasons.append('missing_readings: ' + ', '.join(missing))
    failed_goals = [g['metric'] for g in goal_results if not g.get('missing') and not g['improved']]
    if failed_goals:
        reasons.append('goal_not_improved: ' + ', '.join(failed_goals))
    regressed = [p['metric'] for p in protected_results if not p.get('missing') and not p['ok']]
    if regressed:
        reasons.append('protected_regressed: ' + ', '.join(regressed))
    if loudness_check and not loudness_check.get('missing') and not loudness_check['ok']:
        if not loudness_check['peak_ok']:
            reasons.append(f"loudness_restore_overload: {loudness_check['restored_peak_dbfs']} > {loudness_check['peak_limit_dbfs']} dBFS")
        if not loudness_check['goals_still_ok']:
            reasons.append('goal_lost_after_loudness_restore')

    if missing:
        verdict, keep = 'incomplete', 'baseline'
    elif reasons:
        verdict, keep = 'revert', 'baseline'
    else:
        verdict, keep = 'technical_candidate', 'candidate'

    return dict(
        verdict=verdict,
        keep=keep,
        reasons=reasons,
        missing_readings=missing,
        goals=goal_results,
        protected=protected_results,
        loudness_check=loudness_check,
        baseline_assessment=assess(baseline_cfg, baseline_report),
        candidate_assessment=assess(candidate_cfg, candidate_report),
        unchecked=list(UNCHECKED),
    )


def judge_folders(request):
    """Run before/after judge on two rendered export directories."""
    if not isinstance(request, dict) or not request.get('baseline') or not request.get('candidate'):
        raise ValueError('judge 请求必须提供 baseline 与 candidate 目录')
    base_dir = Path(request['baseline']).resolve()
    cand_dir = Path(request['candidate']).resolve()
    result = judge(
        load(base_dir / 'score.json'), read_json(base_dir / 'qc.json'),
        load(cand_dir / 'score.json'), read_json(cand_dir / 'qc.json'),
        goal=request.get('goal'),
        protect=request.get('protect'),
        loudness=request.get('loudness'),
        baseline_metrics=request.get('baseline_metrics'),
        candidate_metrics=request.get('candidate_metrics'),
        include_defaults=request.get('include_defaults', True),
    )
    result['baseline_folder'] = str(base_dir)
    result['candidate_folder'] = str(cand_dir)
    result['rollback_to'] = str(base_dir)
    return result
