"""Render a constant-tempo syllable score to aligned 24-bit stems and lyric MIDI."""
import argparse
import csv
import json
from pathlib import Path
import subprocess

import imageio_ffmpeg
import mido
import numpy as np
from scipy import signal
from scipy.io import wavfile

from voice import Bank, SR, decode, frames

PPQ = 1920


def onset_error(y, ahead):
    n = frames(5)
    level = np.sqrt(np.maximum(0, signal.fftconvolve(y*y, np.ones(n)/n, "same")))
    p = np.flatnonzero(level > .35*np.percentile(level, 85))
    if not p.size or not np.isfinite(y).all():
        raise ValueError("Silent or invalid syllable")
    return (p[0]-ahead)*1000/SR


def write_wave(path, y):
    if not np.isfinite(y).all() or np.max(abs(y)) >= 1:
        raise ValueError(f"Invalid levels: {path}")
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-n", "-f", "f32le",
           "-ar", str(SR), "-ac", "2", "-i", "-", "-c:a", "pcm_s24le", str(path)]
    subprocess.run(cmd, input=y.astype("<f4").tobytes(), check=True)
    rate, z = wavfile.read(path)
    if rate != SR or z.shape != y.shape or np.max(abs(z/2**31 - y)) > 1e-6:
        raise ValueError(f"PCM readback failed: {path}")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def make_midi(events, roles, tempo, dst):
    def tick(seconds):
        return round(mido.second2tick(seconds, PPQ, tempo))
    mid = mido.MidiFile(ticks_per_beat=PPQ, charset="utf8")
    mid.add_track("Tempo").append(mido.MetaMessage("set_tempo", tempo=tempo))
    for layer, role in enumerate(roles):
        track = mid.add_track(role)
        msgs = []
        channel = layer if layer < 9 else layer+1
        for e in events:
            if e["role"] != role:
                continue
            t0 = e["s"]
            msgs.append((tick(t0), 1, mido.MetaMessage("lyrics", text=e.get("lyric", e["key"]))))
            notes = [(0,e["note"]), *e.get("turns",[]), (e["ms"],None)]
            for (t, pitch), (end, _) in zip(notes,notes[1:]):
                a, b = tick(t0+t/1000), tick(t0+end/1000)
                if t < 0 or end <= t or a >= b:
                    raise ValueError(f"Invalid turns at {t0}s")
                vel = int(np.clip(round(e.get("gain", .10)*800),1,127))
                msgs.append((a, 2, mido.Message("note_on",note=pitch,velocity=vel,channel=channel)))
                msgs.append((b, 0, mido.Message("note_off",note=pitch,velocity=0,channel=channel)))
        last = 0
        for now, _, msg in sorted(msgs, key=lambda item: item[:2]):
            track.append(msg.copy(time=now-last))
            last = now
    for track in mid.tracks:
        track.append(mido.MetaMessage('end_of_track'))
    mid.save(dst)
    check = mido.MidiFile(dst, charset="utf8")
    if any(list(a) != list(b) for a,b in zip(mid.tracks,check.tracks)) or len(check.tracks) != len(mid.tracks):
        raise ValueError("MIDI round trip failed")
    return sum(m.type=="note_on" for track in check.tracks for m in track)
