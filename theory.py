"""Local CC0 concept search."""
import gzip
import json
import re
from functools import lru_cache
from pathlib import Path

REV = '355893cfe84a764e2994696218471e5008922804'
SRC = 'https://github.com/music-comp/ai-music-theory/blob/'+REV+'/concept-cards/'
C = '21st-century-classroom/'
O = 'open-music-theory/'
F = 'fundamentals-music-comp/'
TERMS = {
    '和声功能 功能和声':C+'harmonic-function', '属七 属和弦':C+'dominant-seventh-chord',
    '解决 属七 导音':C+'v7-to-i-voice-leading','七音':C+'seventh-chord-resolution',
    '终止式 终止 收束':C+'perfect-authentic-cadence','半终止':O+'half-cadence',
    '阻碍终止':O+'deceptive-cadence','转调':C+'modulation','声部进行 声部连接':O+'voice-leading',
    '平行五度 平行八度 对位':O+'parallel-fifths-octaves','交叉':O+'voice-crossing',
    '经过音 非和弦音':O+'passing-tone','邻音 辅助音':O+'neighbor-tone',
    '动机 主题':C+'motive','碎片 压缩 动机发展':C+'motivic-fragmentation',
    '乐句 乐段 问答':O+'period','乐句 句式 陈述 延续':O+'sentence',
    '模进':F+'pattern-and-sequence-in-elaboration','变奏 重复 发展':F+'variation-methods',
    '伴奏 织体 钢琴':F+'accompaniment-types','音域':C+'voice-ranges',
    '旋律':C+'rules-of-melody','和声 和弦':C+'harmonic-function',
}
@lru_cache(maxsize=1)
def cards():
    return json.loads(gzip.decompress(Path(__file__).with_name('theory.json.gz').read_bytes()))


def card(key):
    title,summary,links = cards()[key]
    return dict(id=key,title=title,definition=summary,related=links[:10],url=SRC+key+'.md')


def search(query,limit=12):
    q = query.lower().strip()
    found = [v for ks,v in TERMS.items() if any(k in q for k in ks.split())]
    words = set(re.findall('[a-z0-9]+',q))
    if words:
        matches = []
        for k,(title,_,tags) in cards().items():
            text = (title+' '+k.split('/')[-1]+' '+' '.join(tags)).lower()
            hits = words.intersection(re.findall('[a-z0-9]+',text))
            if hits:
                matches.append((title.lower()!=q,-len(hits),len(title),k))
        found.extend(x[-1] for x in sorted(matches))
    return [card(k) for k in list(dict.fromkeys(found))[:limit]]
