"""Resolve written lyrics against observed aliases. Explicit readings always win."""
import re

# Deliberately small, auditable approximations for a Japanese bank.
KANA=dict(zip('哈基米曼波叮咚鸡哦马吉里啦拉啊咩路多我那西', 'はきみまぼでどじおまじりららあめるどおなし'))
ROMA={}
for consonant,group in zip(['','k','g','s','z','t','d','n','h','b','p','m','r'],
                            ['あいうえお','かきくけこ','がぎぐげご','さしすせそ','ざじずぜぞ',
                             'たちつてと','だぢづでど','なにぬねの','はひふへほ','ばびぶべぼ',
                             'ぱぴぷぺぽ','まみむめも','らりるれろ']):
    ROMA.update({consonant+v:k for v,k in zip('aiueo',group)})
ROMA.update(shi='し',chi='ち',tsu='つ',fu='ふ',ji='じ',ya='や',yu='ゆ',yo='よ',wa='わ',n='ん')

def pinyin(text):
    try:
        from pypinyin import lazy_pinyin
    except ImportError:
        return text
    if all(re.fullmatch('[一-鿿]',t) for t in text):
        result=lazy_pinyin(''.join(text))
        if len(result)==len(text):return result
    return [lazy_pinyin(t)[0] if re.fullmatch('[一-鿿]',t) else t for t in text]

def resolve(text,aliases,explicit=None):
    known=set(aliases)
    if explicit is not None:
        return list(explicit),[]
    if all(t in known for t in text):return list(text),[]
    result=[];changes=[];missing=[]
    for i,(token,roman) in enumerate(zip(text,pinyin(text))):
        kana=''.join(chr(ord(c)-96) if 'ァ'<=c<='ヶ' else c for c in token)
        opts=[(token,'exact'),(kana,'kana'),(roman,'pinyin'),(ROMA.get(token.lower()),'romaji'),
              (KANA.get(token),'approx-ja')]
        match=next(((name,mode) for name,mode in opts if name in known),None)
        if not match:
            missing.append(token)
            continue
        name,mode=match
        result.append(name)
        if mode!='exact':changes.append(dict(index=i,source=token,target=name,method=mode))
    if missing:raise ValueError('音源未覆盖这些字，需补充读音或切片：'+' '.join(dict.fromkeys(missing)))
    return result,changes

def classic_aliases(rows):
    return {re.sub(r'^[-aiueon] ','',k) for k in rows}
