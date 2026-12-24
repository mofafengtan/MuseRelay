"""Bar-based musical form and motif structure analysis (score-first, audio-supplemented)."""
import math
from pathlib import Path
from project import load

FORM_NOTE = '按真实小节的密度、能量、亮度与重复动机划分结构标签（A/B/...），不以响度峰值直接认定副歌'


def _motif_signature(notes, bar_start, bar_s, beats):
    """Build transposition-invariant interval + 16th-grid onset signature for a bar."""
    if not notes:
        return ()
    ordered = sorted(notes, key=lambda x: (x[0], x[1]))
    slots = max(1, beats * 4)
    grid = [min(slots - 1, max(0, round((n[0] - bar_start) / bar_s * slots))) for n in ordered]
    intervals = [0] + [int(ordered[i][1]) - int(ordered[i - 1][1]) for i in range(1, len(ordered))]
    return tuple(zip(grid, intervals))


def _motif_similarity(sig_a, sig_b):
    if not sig_a or not sig_b:
        return 0.0
    if sig_a == sig_b:
        return 1.0
    set_a, set_b = set(sig_a), set(sig_b)
    exact = 2.0 * len(set_a & set_b) / (len(set_a) + len(set_b))
    iv_a = [x[1] for x in sig_a[1:]]
    iv_b = [x[1] for x in sig_b[1:]]
    if iv_a and iv_b:
        n = min(len(iv_a), len(iv_b))
        iv_sim = sum(1 for i in range(n) if iv_a[i] == iv_b[i]) / max(len(iv_a), len(iv_b))
    else:
        iv_sim = 1.0 if len(sig_a) == len(sig_b) else 0.0
    return round(0.6 * exact + 0.4 * iv_sim, 4)


def _audio_bar_stats(audio_path, offset_s, bar_s, n_bars):
    """Compute supplementary per-bar RMS dBFS and spectral centroid Hz from audio."""
    import numpy as np
    from voice import decode, SR

    y = decode(str(audio_path), 1)
    mono = y[:, 0] if y.ndim == 2 else y
    stats = []
    for b in range(n_bars):
        i0 = max(0, round((offset_s + b * bar_s) * SR))
        i1 = min(len(mono), round((offset_s + (b + 1) * bar_s) * SR))
        if i1 - i0 < 16:
            stats.append((None, None))
            continue
        seg = mono[i0:i1].astype(np.float64)
        rms = float(np.sqrt(np.mean(seg * seg)))
        rms_db = round(20.0 * math.log10(max(rms, 1e-10)), 2) if rms > 1e-9 else None
        win = np.hanning(len(seg))
        mag = np.abs(np.fft.rfft(seg * win))
        mag_sum = float(mag.sum())
        if mag_sum > 1e-12:
            freqs = np.fft.rfftfreq(len(seg), d=1.0 / SR)
            centroid = round(float(np.dot(freqs, mag) / mag_sum), 1)
        else:
            centroid = None
        stats.append((rms_db, centroid))
    return stats, len(mono) / SR


def _bar_vector(bar):
    return (
        bar['density'],
        bar['energy'],
        bar['occupancy'],
        (bar['brightness'] or 0.0),
    )


def _section_distance(bars_a, bars_b):
    if not bars_a or not bars_b:
        return 1.0
    va = [sum(_bar_vector(b)[k] for b in bars_a) / len(bars_a) for k in range(4)]
    vb = [sum(_bar_vector(b)[k] for b in bars_b) / len(bars_b) for k in range(4)]
    feat_diff = sum(abs(x - y) for x, y in zip(va, vb)) / 4.0
    motifs_a = {b['motif_id'] for b in bars_a if b['motif_id']}
    motifs_b = {b['motif_id'] for b in bars_b if b['motif_id']}
    if motifs_a and motifs_b:
        motif_overlap = len(motifs_a & motifs_b) / len(motifs_a | motifs_b)
        return round(0.45 * min(1.0, feat_diff) + 0.55 * (1.0 - motif_overlap), 4)
    return round(min(1.0, feat_diff), 4)


def analyze_form(request):
    """Analyze real bar-level energy, density, brightness, repeated motifs and neutral form labels."""
    if not isinstance(request, dict):
        raise ValueError('form 请求须为 JSON 对象')
    cfg = None
    if 'score_data' in request:
        cfg = request['score_data']
    elif 'score' in request:
        cfg = load(request['score'])
    audio = request.get('audio')
    if cfg is None and not audio:
        raise ValueError('form 分析至少需要 score 或 audio')

    bpm = float(request.get('bpm', cfg['bpm'] if cfg else 120.0))
    beats = int(request.get('beats', 4))
    offset_s = float(request.get('offset_s', 0.0))
    if not (10.0 <= bpm <= 600.0) or not (1 <= beats <= 12) or offset_s < 0.0:
        raise ValueError('小节参数越界（bpm 10–600，beats 1–12，offset_s >= 0）')
    bar_s = 60.0 / bpm * beats

    lead = cfg.get('lead', []) if cfg else []
    arr = cfg.get('arrangement', []) if cfg else []
    score_end = 0.0
    for row in lead:
        score_end = max(score_end, float(row[0]) + float(row[2]))
    for row in arr:
        score_end = max(score_end, float(row[1]) + float(row[3]))

    audio_stats = None
    audio_dur = 0.0
    if audio:
        audio_path = Path(audio).resolve(strict=True)
        # First pass estimate if audio-only, otherwise cover max(score_end, audio_dur)
        est_bars = max(1, math.ceil(max(score_end - offset_s, bar_s) / bar_s))
        audio_stats, audio_dur = _audio_bar_stats(audio_path, offset_s, bar_s, est_bars)
        total_end = max(score_end, audio_dur)
        n_bars = max(1, math.ceil(max(total_end - offset_s, bar_s) / bar_s))
        if n_bars != est_bars:
            audio_stats, audio_dur = _audio_bar_stats(audio_path, offset_s, bar_s, n_bars)
    else:
        n_bars = max(1, math.ceil(max(score_end - offset_s, bar_s) / bar_s))

    bars = []
    sigs = []
    for b in range(n_bars):
        t0 = offset_s + b * bar_s
        t1 = t0 + bar_s
        b_lead = [row for row in lead if t0 - 1e-6 <= float(row[0]) < t1 - 1e-6]
        b_arr = [row for row in arr if t0 - 1e-6 <= float(row[1]) < t1 - 1e-6]

        occ = 0.0
        for row in lead:
            s, e = float(row[0]), float(row[0]) + float(row[2])
            if e > t0 and s < t1:
                occ += min(e, t1) - max(s, t0)
        occupancy = round(min(1.0, occ / bar_s), 4)

        sym_energy = 0.0
        pitches = []
        for row in b_lead:
            dur = min(float(row[2]), max(0.0, t1 - float(row[0])))
            sym_energy += float(row[3]) * dur / bar_s
            pitches.append(int(row[1]))
        for row in b_arr:
            dur = min(float(row[3]), max(0.0, t1 - float(row[1])))
            sym_energy += 0.5 * float(row[4]) * dur / bar_s
            if row[0] not in ('kick', 'snare', 'hat'):
                pitches.append(int(row[2]))

        density = round((len(b_lead) + len(b_arr)) / beats, 4)
        brightness = round(max(0.0, min(1.0, (sum(pitches) / len(pitches) - 36.0) / 48.0)), 4) if pitches else None
        pitch_range = [min(pitches), max(pitches)] if pitches else None
        sig = _motif_signature(b_lead, t0, bar_s, beats)
        sigs.append(sig)

        entry = dict(
            bar=b + 1,
            start_s=round(t0, 4),
            end_s=round(t1, 4),
            lead_notes=len(b_lead),
            arrangement_notes=len(b_arr),
            density=density,
            occupancy=occupancy,
            energy=round(sym_energy, 4),
            brightness=brightness,
            pitch_range=pitch_range,
            motif_id=None,
        )
        if audio_stats is not None:
            rms_db, centroid = audio_stats[b]
            entry['audio_rms_dbfs'] = rms_db
            entry['audio_brightness_hz'] = centroid
        bars.append(entry)

    # Detect repeated motifs across bars via transposition-invariant contour + rhythm similarity.
    motif_threshold = float(request.get('motif_threshold', 0.75))
    if not (0.0 < motif_threshold <= 1.0):
        raise ValueError('motif_threshold 须在 (0, 1] 范围内')
    families = []
    assigned = {}
    for i in range(n_bars):
        if i in assigned or not sigs[i]:
            continue
        members = [i]
        sims = []
        for j in range(i + 1, n_bars):
            if j in assigned or not sigs[j]:
                continue
            sim = _motif_similarity(sigs[i], sigs[j])
            if sim >= motif_threshold:
                members.append(j)
                sims.append(sim)
        if len(members) >= 2:
            mid = f'M{len(families) + 1}'
            for idx in members:
                assigned[idx] = mid
                bars[idx]['motif_id'] = mid
            families.append(dict(
                motif_id=mid,
                bars=[m + 1 for m in members],
                occurrences=len(members),
                mean_similarity=round(sum(sims) / len(sims), 4),
            ))

    phrase_bars = int(request.get('phrase_bars', min(4, max(1, n_bars // 2)) if n_bars >= 2 else 1))
    if not (1 <= phrase_bars <= 32):
        raise ValueError('phrase_bars 须在 1 到 32 之间')

    blocks = [bars[i:i + phrase_bars] for i in range(0, n_bars, phrase_bars)]
    prototypes = []  # (label, block_bars)
    sections = []
    for blk in blocks:
        best_label, best_dist = None, 1e9
        for label, proto in prototypes:
            d = _section_distance(blk, proto)
            if d < best_dist:
                best_dist, best_label = d, label
        if best_label is not None and best_dist <= 0.28:
            label = best_label if best_dist <= 0.12 else f"{best_label}'"
        else:
            base_idx = len(prototypes)
            label = chr(ord('A') + base_idx) if base_idx < 26 else f'S{base_idx + 1}'
            prototypes.append((label, blk))

        bright_vals = [b['brightness'] for b in blk if b['brightness'] is not None]
        rms_vals = [b['audio_rms_dbfs'] for b in blk if b.get('audio_rms_dbfs') is not None]
        sec = dict(
            label=label,
            bars=[blk[0]['bar'], blk[-1]['bar']],
            start_s=blk[0]['start_s'],
            end_s=blk[-1]['end_s'],
            mean_density=round(sum(b['density'] for b in blk) / len(blk), 4),
            mean_energy=round(sum(b['energy'] for b in blk) / len(blk), 4),
            mean_occupancy=round(sum(b['occupancy'] for b in blk) / len(blk), 4),
            mean_brightness=round(sum(bright_vals) / len(bright_vals), 4) if bright_vals else None,
            motifs=sorted({b['motif_id'] for b in blk if b['motif_id']}),
        )
        if rms_vals:
            sec['mean_audio_rms_dbfs'] = round(sum(rms_vals) / len(rms_vals), 2)
        sections.append(sec)

    return dict(
        source='score+audio' if (cfg and audio) else ('score' if cfg else 'audio'),
        bpm=bpm,
        beats=beats,
        bar_seconds=round(bar_s, 4),
        total_bars=n_bars,
        bars=bars,
        motifs=families,
        sections=sections,
        note=FORM_NOTE,
    )
