"""Render a constant-tempo syllable score to aligned 24-bit stems and lyric MIDI."""
import argparse
import csv
from project import read_json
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
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        with proc.stdin as stream:
            for at in range(0,len(y),65536):
                stream.write(memoryview(np.ascontiguousarray(y[at:at+65536],dtype="<f4")).cast("B"))
        if proc.wait():raise subprocess.CalledProcessError(proc.returncode,cmd)
    rate, z = wavfile.read(path)
    if rate != SR or z.shape != y.shape or any(np.max(abs(z[i:i+65536]/2**31-y[i:i+65536]))>1e-6 for i in range(0,len(z),65536)):
        raise ValueError(f"PCM readback failed: {path}")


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


def write_silence(path,template,length):
    # Reuse the verified lead's PCM container, never its samples. Only a
    # final data chunk of the exact expected size is eligible.
    size=length*6
    with template.open('rb') as src:
        header=src.read(12)
        if header[:4]!=b'RIFF' or header[8:]!=b'WAVE':return False
        while src.tell()<65536:
            tag=src.read(4)
            count=int.from_bytes(src.read(4),'little')
            if len(tag)!=4:return False
            if tag==b'data':
                if count!=size or src.tell()+size!=template.stat().st_size:return False
                offset=src.tell()
                src.seek(0)
                with path.open('xb') as dest:
                    dest.write(src.read(offset))
                    dest.truncate(offset+size)
                rate,z=wavfile.read(path)
                if rate!=SR or z.shape!=(length,2) or z.any():raise ValueError('静音轨校验失败')
                return True
            src.seek(count+(count&1),1)
    return False
