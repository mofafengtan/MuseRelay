"""Zipformer Chinese BBPE CTC, greedy decoding and constrained Viterbi."""
import numpy as np
from scipy.signal import resample_poly
from inference import root,session

# Unicode intervals of the icefall byte alphabet (32..126 are literal ASCII).
ALPHABET=''.join(chr(i) for a,b in [(256,288),(32,127),(288,306),(308,319),
                                    (321,329),(330,383),(384,423)] for i in range(a,b))
REVERSE={c:i for i,c in enumerate(ALPHABET)}

def emissions(x):
    import kaldi_native_fbank as knf
    o=knf.FbankOptions()
    o.frame_opts.dither=0
    o.frame_opts.snip_edges=False
    o.mel_opts.num_bins=80
    o.mel_opts.high_freq=-400
    audio=resample_poly(x,160,441)
    if len(audio)<1600:raise ValueError('识别至少需要 100 ms')
    model=session(root()/'model.int8.onnx')
    parts=[]
    for start in range(0,len(audio),320000):
        left=max(0,start-16000)
        segment=audio[left:start+336000]
        f=knf.OnlineFbank(o)
        f.accept_waveform(16000,segment.tolist())
        f.input_finished()
        features=np.array([f.get_frame(i) for i in range(f.num_frames_ready)],dtype='f')
        probs,n=model.run(None,dict(x=features[None],x_lens=np.array([len(features)],'int64')))
        begin=(start-left)//640
        parts.append(probs[0,begin:min(int(n[0]),begin+500)])
    return np.concatenate(parts)

def decode_ctc(logp):
    vocab=[line.rsplit(' ',1)[0] for line in (root()/'tokens.txt').read_text('utf8').splitlines()]
    best=logp.argmax(1)
    keep=np.r_[True,best[1:]!=best[:-1]]
    data=''.join(vocab[i] for i in best[keep] if i>=3)
    return bytes(REVERSE[c] for c in data if c in REVERSE).decode('utf8','replace')

def path_ctc(logp,ids):
    # Keep blank states between identical tokens. Backtrace uses one byte/state.
    labels=np.zeros(len(ids)*2+1,dtype=int)
    labels[1::2]=ids
    if not ids or len(ids)>len(logp) or len(labels)*len(logp)>60000000:
        raise ValueError('歌词过密或过长，请按句分段对齐')
    skip=np.zeros(len(labels),bool)
    skip[2:]=(labels[2:]!=0)&(labels[2:]!=labels[:-2])
    prev=np.full(len(labels),-np.inf)
    prev[0]=0
    trace=np.zeros((len(logp),len(labels)),np.uint8)
    for i,row in enumerate(logp):
        choices=np.stack([prev,np.r_[-np.inf,prev[:-1]],np.where(skip,np.roll(prev,2),-np.inf)])
        trace[i]=choices.argmax(0)
        prev=choices.max(0)+row[labels]
    last=len(prev)-1-int(prev[-2]>prev[-1])
    if not np.isfinite(prev[last]):raise ValueError('时间不足，无法对齐目标序列')
    states=np.empty(len(logp),int)
    for i in range(len(logp)-1,-1,-1):
        states[i]=last
        last-=int(trace[i,last])
    return states

def align(logp,words):
    import sentencepiece as sp
    tok=sp.SentencePieceProcessor(model_file=str(root()/'bbpe.model'))
    pieces=[tok.encode(''.join(ALPHABET[b] for b in w.encode('utf8'))) for w in words]
    if any(not a or min(a)<3 for a in pieces):raise ValueError('目标字不在识别词表')
    ids=sum(pieces,[])
    states=path_ctc(logp,ids)
    result=[]
    pos=0
    for w,group in zip(words,pieces):
        ix=np.where((states>=2*pos+1)&(states<2*(pos+len(group))))[0]
        evidence=[float(np.exp(logp[states==2*j+1,ids[j]].max())) for j in range(pos,pos+len(group))]
        score=round(min(evidence),6)
        result.append(dict(text=w,start=round(float(ix[0])*.04,3),end=round(float(ix[-1]+1)*.04,3),
                           min_token_p=score,weak=score<.1))
        pos+=len(group)
    return result
