"""Explicit local model setup. No import-time download, no user media sent."""
from pathlib import Path
import hashlib,tarfile,tempfile,shutil,urllib.request,argparse,os

KIM='https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/Kim_Vocal_2.onnx'
CTC='https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-zipformer-ctc-zh-int8-2025-07-03.tar.bz2'
HASHES={
'Kim_Vocal_2.onnx':'ce74ef3b6a6024ce44211a07be9cf8bc6d87728cc852a68ab34eb8e58cde9c8b',
'model.int8.onnx':'e291b9c468b651e2697caa09bc684326c3addc6a019e78eb537cfd1a8248ca07',
'tokens.txt':'6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd',
'bbpe.model':'503204e0690eff065e30d0e01898c9ab06d0e6dc376a741eb6846198f95b2f82',
'ctc.tar.bz2':'f3ad1814fea34c407eab0cc3df6f6b625419ac9a60d8aebd8efe772a8e85ef67'}

def verify(path):
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=HASHES[path.name]:
            raise ValueError('文件校验失败 '+path.name)

def install(folder,which):
    folder.mkdir(parents=True,exist_ok=True)
    kim='Kim_Vocal_2.onnx'
    names=[kim] if which=='separation' else ['model.int8.onnx','tokens.txt','bbpe.model']
    missing=[]
    for name in names:
        if (folder/name).exists():verify(folder/name)
        else:missing.append(name)
    if not missing:return
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        stage=Path(staging)
        dest=stage/(kim if which=='separation' else 'ctc.tar.bz2')
        with urllib.request.urlopen(KIM if which=='separation' else CTC,timeout=120) as src,dest.open('xb') as f:
            shutil.copyfileobj(src,f)
        verify(dest)
        if which=='speech':
            with tarfile.open(dest,'r|bz2') as archive:
                for item in archive:
                    name=Path(item.name).name
                    if name in missing and item.isfile():
                        with archive.extractfile(item) as src,(stage/name).open('xb') as f:
                            shutil.copyfileobj(src,f)
        for name in missing:verify(stage/name)
        for name in missing:(stage/name).rename(folder/name)

if __name__=='__main__':
    from inference import root
    parser=argparse.ArgumentParser()
    parser.add_argument('models',nargs='+',choices=['speech','separation'])
    for option in parser.parse_args().models:
        install(root(),option)
        print(option,'verified')
