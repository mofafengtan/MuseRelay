"""Fetch public instruments and inference weights, never project data."""
from pathlib import Path
import hashlib
import json
import shutil
import tempfile
import urllib.request
from ensemble import models, WEIGHTS


def setup():
    root = models({})
    root.mkdir(exist_ok=True,parents=True)
    urls = {'hd2.pt':'https://download.pytorch.org/torchaudio/models/hdemucs_high_trained.pt',
            'nmp.onnx':'https://raw.githubusercontent.com/spotify/basic-pitch/main/basic_pitch/saved_models/icassp_2022/nmp.onnx'}
    hashes = dict(WEIGHTS)
    hashes.update(json.loads(Path(__file__).with_name('ensemble_samples.json').read_text()))
    for name,sha in hashes.items():
        dest = root/name
        if dest.is_file():
            with dest.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()==sha:
                    continue
            raise ValueError('checksum mismatch: '+name)
        base = 'https://gleitz.github.io/midi-js-soundfonts/FluidR3_GM/'
        url = urls.get(name) or base+'-mp3/'.join(name.rsplit('_',1))
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            path = Path(tmp)/name
            with urllib.request.urlopen(url,timeout=120) as resp, path.open('wb') as f:
                shutil.copyfileobj(resp,f)
            with path.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()!=sha:
                    raise ValueError('unexpected download: '+name)
            path.replace(dest)
    print('verified',len(hashes))


if __name__=='__main__':
    setup()
