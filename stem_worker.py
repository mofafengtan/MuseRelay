"""Isolated torch/torchaudio backend. Only local arrays cross the interpreter boundary."""
from pathlib import Path
import sys
import numpy as np


def split(path, weights):
    import torch
    from torchaudio.models import hdemucs_high
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    model = hdemucs_high(sources=['drums','bass','other','vocals'])
    model.load_state_dict(torch.load(weights, map_location='cpu', weights_only=True))
    model.to(device).eval()
    x = torch.from_numpy(np.load(path/'mix.npy').T.copy())
    std, mean = torch.std_mean(x.mean(0))
    std = std.clamp_min(1e-6)
    audio = (x-mean)/std
    length, edge = 44100*7,44100
    out = torch.zeros(4,2,x.shape[1])
    norm = torch.zeros(x.shape[1])
    ramp = torch.linspace(.001,1,edge)
    win = torch.ones(length)
    win[:edge],win[-edge:] = ramp,ramp.flip(0)
    with torch.inference_mode():
        for i in range(0,x.shape[1],length-edge):
            buf = audio[:,i:i+length]
            n = buf.shape[1]
            y = model(torch.nn.functional.pad(buf,(0,length-n))[None].to(device))[0,:,:,:n].cpu()
            out[:,:,i:i+n] += y*win[:n]
            norm[i:i+n] += win[:n]
            if i+n == x.shape[1]:
                break
    out = out/norm*std
    out[2] += x-out.sum(0)
    for name, stem in zip(model.sources,out):
        np.save(path/(name+'.npy'),stem.T.numpy())
    (path/'device.txt').write_text(device)


if __name__ == '__main__':
    split(Path(sys.argv[1]),sys.argv[2])
