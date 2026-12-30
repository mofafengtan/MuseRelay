"""One public call contract for the CLI, Python and optional transports."""
from pathlib import Path
import sys
from project import load,read_json,dump,revise,preview_revise,digest

_HERE=Path(__file__).resolve().parent
OPTIONAL_MODULES={
    'theory': 'theory',
    'guide-vocal': 'guide_vocal',
    'voice-clone': 'vocal_clone',
    'parts-prepare': 'ensemble',
    'parts-render': 'ensemble',
}

def has_module(name):
    return (_HERE/(name+'.py')).is_file()

def edition():
    extras=('study','theory','ensemble','guide_vocal','vocal_clone','semantic')
    return 'full' if any(has_module(m) for m in extras) else 'lite'

# positional arguments, required options, optional options
_ALL_COMMANDS={
    'theory': ('编谱计划、谱面评估或限域修订',('request',),(),('out',)),
    'guide-vocal': ('绮萱 DiffSinger 导唱和可选本机换声',('request',),('out',),()),
    'voice-clone': ('用本地 Seed-VC 零样本复刻参考人声音色',('request',),(),('out',)),
    'parts-prepare': ('从混音分轨并生成各轨 MIDI 草稿',('request',),('out',),()),
    'parts-render': ('按声部谱与原声切片渲染并审阅',('request',),('out',),()),
    'refine': ('保护句外干声并优化音符电平',('request',),('out',),()),
    'music-lab': ('分析律动、风格聚类或选择评测区间',('request',),(),()),
    'learn': ('将有证据的反馈和版本差异存入本机库',('request',),(),()),
    'recall': ('分层检索知识与本机案例',('request',),(),('project',)),
    'forget-case': ('按 ID 移除本机案例或风格参考',('uid',),(),()),
    'style-test': ('按曲目留一检验作者检索',('request',),(),()),
    'style-add': ('保存原生风格特征',('request',),(),()),
    'style-match': ('检索相似作品或乐句',('request',),(),()),
    'style-diff': ('按声部/乐句/整段权重排序输出风格差异明细',('request',),(),()),
    'style-profile': ('汇总指定作者或作品的多个参考',('request',),(),()),
    'style-adapt': ('按参考生成独立演唱候选谱',('request',),('out',),()),
    'style-index': ('为风格档案或特征向量构建 int8 文件映射索引',('request',),('out',),()),
    'style-search': ('在 int8 风格向量索引中检索近邻',('request',),(),()),
    'compile-native': ('将采样干声谱面编译为独立渲染工程',('score',),('out',),()),
    'extract': ('音频分离、识别、对齐与扒谱流水线',('request',),('out',),()),
    'voice-build': ('从文件、素材目录或经典 ZIP 建立音源索引',('source',),('out',),('reference',)),
    'guide': ('查询本地音乐规则',('request',),(),()),
    'workflow': ('按需发现、匹配或装载解耦工作流模块（list / match / show）',('action',),(),('name','query','dir')),
    'doctor': ('检查音频运行环境',(),(),()),
    'create': ('根据想法、MIDI 或采样生成工程',('idea',),('out',),('midi','sample','backing','words','dry_only')),
    'sing': ('读取歌声请求并渲染',('request',),('out',),('dry_only',)),
    'render': ('渲染一份工程',('score',),('out',),('dry_only',)),
    'sf2-render': ('用 FluidSynth 与标准 SF2 音色库渲染 MIDI',('midi',),('out',),('soundfont','gain')),
    'revise': ('保护指定字段并另存修订',('score','patch'),('out','feedback'),('lock','dry_only','allow','expected_digest')),
    'preview-revise': ('预演局部修订的变动事件、过渡区间、保护区与底稿摘要校验',('score','patch'),(),('lock','allow','expected_digest')),
    'batch': ('顺序渲染一批独立工程',('scores',),('out',),('dry_only',)),
    'analyze': ('测量音频',('audio',),(),()),
    'transcribe': ('识别单旋律并导出 MIDI',('audio',),('out',),()),
    'bank-info': ('读取经典音源索引',('bank',),('out',),()),
    'review': ('读取导出目录的工程与检测报告，返回风险和建议',('folder',),(),()),
    'judge': ('前后对照判决底稿与候选的技术改善、保护项与响度复核',('request',),(),()),
}
COMMANDS={k:v for k,v in _ALL_COMMANDS.items() if k not in OPTIONAL_MODULES or has_module(OPTIONAL_MODULES[k])}
ARRAYS={'lock','sample','scores'}

def schema(name):
    description,pos,required,optional=COMMANDS[name]
    fields={}
    for key in pos+required+optional:
        if key in ARRAYS:
            field={'type':'array','items':{'type':'string','minLength':1}}
            if key=='scores':field['minItems']=1
        elif key=='dry_only':
            field={'type':'boolean'}
        else:
            field={'type':'string','minLength':1}
        fields[key]=field
    return dict(name=name,description=description,inputSchema=dict(
        type='object',properties=fields,required=list(pos+required),additionalProperties=False))

def validate(name,args):
    if name not in COMMANDS:raise ValueError('未知操作 '+str(name))
    spec=schema(name)['inputSchema']
    fields=spec['properties']
    if not isinstance(args,dict) or set(args)-fields.keys() or set(spec['required'])-args.keys():
        raise ValueError('参数缺失或包含未知字段')
    for key,value in args.items():
        if key in ARRAYS:
            valid=isinstance(value,list) and (key!='scores' or value) and all(isinstance(x,str) and x for x in value)
        elif key=='dry_only':valid=type(value) is bool
        else:valid=isinstance(value,str) and bool(value)
        if not valid:raise ValueError('参数类型或长度错误 '+key)

def call(name,arguments):
    """Dispatch JSON-compatible arguments without shell execution."""
    validate(name,arguments)
    a=arguments
    if name=='theory':
        from theory import execute
        return execute(read_json(a['request']),a.get('out'))
    if name=='guide-vocal':
        from guide_vocal import execute
        return execute(read_json(a['request']),a['out'])
    if name=='voice-clone':
        from vocal_clone import execute
        return execute(read_json(a['request']),a.get('out'))
    if name in ('refine','music-lab'):
        r=read_json(a['request'])
        if name=='music-lab' and r.get('op')=='form':
            from structure import analyze_form
            return analyze_form(r)
        import refine
        return refine.optimize(r,a['out']) if name=='refine' else refine.lab(r)
    if name in ('recall','learn','forget-case'):
        from experience import learn,recall,forget
        if name=='learn':return learn(read_json(a['request']))
        if name=='forget-case':return forget(a['uid'])
        return recall(a['request'],a.get('project'))
    if name.startswith('style-'):
        r=read_json(a['request'])
        if name=='style-index':
            from style_vectors import build_from_archive
            return build_from_archive(r,a['out'])
        if name=='style-search':
            from style_vectors import query_index
            return query_index(r)
        import style
        if name=='style-adapt':return style.adapt(r,a['out'])
        return {'style-test':style.benchmark,'style-match':style.match,'style-diff':style.diagnose,'style-profile':style.profile,'style-add':style.save}[name](r)
    if name=='compile-native':
        from compile_song import compile_song
        return compile_song(a['score'],a['out'])
    if name in ('parts-prepare','parts-render'):
        from ensemble import prepare,perform
        return (prepare if name=='parts-prepare' else perform)(read_json(a['request']),a['out'])
    if name=='extract':
        from extraction import extract
        return extract(read_json(a['request']),Path(a['out']))
    if name=='sf2-render':
        from sf2_render import render_sf2
        return render_sf2(a['midi'],a['out'],a.get('soundfont','auto'),a.get('gain','0.75'))
    if name=='voice-build':
        from voicebank import export
        return export(a['source'],a['out'],a.get('reference'))
    if name=='guide':
        from knowledge import lookup
        return lookup(a['request'])
    if name=='workflow':
        from workflows import dispatch as workflow_dispatch
        return workflow_dispatch(a['action'],name=a.get('name'),query=a.get('query'),extra_dir=a.get('dir'))
    if name=='review':
        from evaluation import review
        folder=Path(a['folder'])
        return review(load(folder/'score.json'),read_json(folder/'qc.json'))
    if name=='judge':
        from evaluation import judge_folders
        return judge_folders(read_json(a['request']))
    if name=='preview-revise':
        return preview_revise(load(Path(a['score'])),read_json(a['patch']),
                              locks=a.get('lock',[]),allow_indices=a.get('allow'),
                              expected_digest=a.get('expected_digest'))
    if name=='bank-info':
        from classic import index
        rows=index(Path(a['bank']))
        out=Path(a['out'])
        if out.exists():raise FileExistsError(out)
        dump(out,{k:sorted({v['pitch'] for v in vals}) for k,vals in rows.items()})
        return dict(aliases=len(rows),entries=sum(map(len,rows.values())))
    import engine
    if name=='doctor':
        from devices import adapters,provider_dir
        from native_core import backend
        return dict(edition=edition(),dsp='native' if backend()[0] else 'python',adapters=adapters(),
                    directml_installed=(provider_dir()/'onnxruntime').is_dir(),
                    python=sys.version.split()[0],ffmpeg=engine.imageio_ffmpeg.get_ffmpeg_version(),
                    numpy=engine.np.__version__,engine='ready')
    if name=='analyze':
        return engine.inspect_audio(engine.decode(a['audio'],2))
    out=Path(a['out'])
    dry=a.get('dry_only',False)
    if name=='transcribe':
        from singing import transcribe
        if out.exists():raise FileExistsError(out)
        lead=transcribe(a['audio'])
        events=[dict(s=t,note=n,ms=round(d*1000),key='',role='lead') for t,n,d,v in lead]
        return dict(notes=engine.make_midi(events,['lead'],500000,out),tempo='reference_only')
    if name=='batch':
        return engine.batch([Path(x) for x in a['scores']],out,dry)
    preflight=None
    if name=='sing':
        from singing import build
        cfg=build(read_json(a['request']))
    elif name=='create':
        from craft import fit_words
        if has_module('theory'):
            from theory import plan
            preflight=plan(a['idea'])
        cfg=engine.plan(a['idea'],Path(a['midi']) if 'midi' in a else None,a.get('sample',()),a.get('backing'))
        if 'words' in a:fit_words(cfg,read_json(a['words']))
    else:
        score=Path(a['score'])
        cfg=load(score)
        if name=='revise':
            if a.get('expected_digest'):
                # Verify against the on-disk score before optional voice_gain backfill.
                preview_revise(cfg,read_json(a['patch']),locks=a.get('lock',[]),
                               allow_indices=a.get('allow'),expected_digest=a.get('expected_digest'))
            if 'voice_gain' not in cfg:
                from tempfile import TemporaryDirectory
                with TemporaryDirectory() as td:
                    base=Path(td)/'base'
                    engine.run(cfg,base,dry=True)
                    cfg=load(base/'score.json')
            cfg=revise(cfg,read_json(a['patch']),a['feedback'],a.get('lock',[]),score.resolve().parent.name,
                       allow_indices=a.get('allow'))
    audit=None
    if has_module('theory'):
        from theory import evaluate
        audit,_=evaluate(cfg)
        if name=='create' and preflight is not None:
            audit['preflight']=preflight
    report=engine.run(cfg,out,dry=dry)
    if audit is not None:
        dump(out/'theory-review.json',audit)
    if name=='sing':
        return dict(folder=str(out),notes=report['notes'],flags=report['review'],engine=cfg['engine'],reading_changes=cfg.get('reading_changes',[]),
                    preview=cfg.get('preview',False),source_issues=len(cfg.get('source_issues',[])))
    key='lead' if dry else 'mix'
    return dict(folder=str(out),flags=len(report['review']),**{key:report[key]})
