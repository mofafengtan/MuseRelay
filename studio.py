"""MuseRelay CLI. Importing this module never starts a service."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from api import COMMANDS,call
from project import dump,read_json

HAS_STUDY=Path(__file__).with_name('study.py').is_file()

def __getattr__(key):
    # Preserve 0.4 imports used by projects and regression tests.
    if key in ('plan','unit','run','render','SR','inspect_audio','decode','sec','wavfile','np','Bank'):
        if key=='wavfile':
            from scipy.io import wavfile
            return wavfile
        import engine
        return getattr(engine,key)
    raise AttributeError(key)

def main():
    if sys.argv[1:2]==['study']:
        if not HAS_STUDY:
            raise RuntimeError('study 仅在 MuseRelay 完全体（full）中提供')
        from study import main as study_main
        return study_main(sys.argv[2:])
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='cmd',required=True)
    for name,(description,pos,required,optional) in COMMANDS.items():
        cmd=commands.add_parser(name,help=description,argument_default=argparse.SUPPRESS)
        for k in pos:cmd.add_argument(k,**({'nargs':'+'} if k=='scores' else {}))
        for k in required+optional:
            action='append' if k in ('sample','lock') else 'store_true' if k=='dry_only' else 'store'
            cmd.add_argument('--'+k.replace('_','-'),action=action,required=k in required)
    if HAS_STUDY:
        commands.add_parser('study',help='手动学习、实验与复验，详见 STUDY.md')
    commands.add_parser('tools',help='显示工具参数')
    worker=commands.add_parser('worker',help='运行临时 JSONL 会话')
    worker.add_argument('--idle',type=int,default=90)
    args=vars(parser.parse_args())
    name=args.pop('cmd')
    if name=='worker':
        from worker import serve
        return serve(args['idle'])
    if name=='tools':
        from mcp_adapter import list_tools
        result=list_tools()
    else:
        result=call(name,args)
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))

if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    try:main()
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
