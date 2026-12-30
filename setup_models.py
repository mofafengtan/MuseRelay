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

KIM_CPU='Kim_Vocal_2.cpu-v1.onnx'
KIM_CPU_SHA256='86122ef7b870ae8e27f66b8e07ffc97abf28e4a1f2aec827e2500c6e60404dd5'

def kim_cpu_model(source):
    """Return only a verified layout derived from the original Kim weights."""
    candidate=source.with_name(KIM_CPU)
    try:
        if not candidate.is_file():return source
        verify(source)
        with candidate.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()==KIM_CPU_SHA256:return candidate
    except (ValueError,OSError):
        pass
    return source

def prepare_kim_cpu(folder):
    """Local, offline graph rewrite. Never change or replace the source."""
    source=folder/'Kim_Vocal_2.onnx'
    verify(source)
    dest=folder/KIM_CPU
    if dest.exists():
        if kim_cpu_model(source)==dest:return
        raise FileExistsError(dest)
    import onnx
    model=onnx.load(source,load_external_data=False)
    graph=model.graph
    first,act,swap_in,*middle,swap_out,last=graph.node
    # A 1x1 convolution and ReLU act independently at each spatial point.
    # Swap the spatial axes on four channels instead of on 48 channels.
    first.input[0]=swap_in.output[0]
    swap_in.input[0]=graph.input[0].name
    act.output[0]='tr_before'
    middle[0].input[0]='tr_before'
    last.input[0]=swap_out.input[0]
    last.output[0]='tr_after'
    swap_out.input[0]='tr_after'
    swap_out.output[0]=graph.output[0].name
    del graph.node[:]
    graph.node.extend([swap_in,first,act,*middle,last,swap_out])
    onnx.checker.check_model(model)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage=Path(tmp)/KIM_CPU
        onnx.save(model,stage)
        with stage.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=KIM_CPU_SHA256:
                raise ValueError('Unexpected Kim layout, keep original model')
        os.link(stage,dest)

if __name__=='__main__':
    from inference import root
    parser=argparse.ArgumentParser()
    parser.add_argument('models',nargs='+',choices=['speech','separation','kim-cpu'])
    for option in parser.parse_args().models:
        if option=='kim-cpu':prepare_kim_cpu(root())
        else:install(root(),option)
        print(option,'verified')
