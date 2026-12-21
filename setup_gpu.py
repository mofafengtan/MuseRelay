"""Explicit optional DirectML installation. Never replaces CPU ONNX Runtime."""
import sys,os,shutil,subprocess,tempfile
from pathlib import Path
from devices import provider_dir,preferred

def main():
    folder=provider_dir().resolve()
    if not preferred():raise SystemExit('没有合适的 Windows DXGI 设备')
    probe="import sys;sys.path.insert(0,sys.argv[1]);import onnxruntime as o;assert 'DmlExecutionProvider' in o.get_available_providers();print(o.__version__)"
    if folder.exists():
        if not (folder/'onnxruntime').is_dir():raise SystemExit('运行库目录已存在，请通过 MUSERELAY_DML 另选路径')
        subprocess.run([sys.executable,'-c',probe,str(folder)],check=True)
        return
    folder.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as d:
        dest=Path(d)/'dml'
        cmd=['uv','pip','install','--python',sys.executable] if shutil.which('uv') else [sys.executable,'-m','pip','install']
        subprocess.run(cmd+['--target',str(dest),'--no-deps','onnxruntime-directml==1.24.4'],check=True)
        subprocess.run([sys.executable,'-c',probe,str(dest)],check=True)
        dest.rename(folder)

if __name__=='__main__':main()
