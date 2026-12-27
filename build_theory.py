"""Build compact offline index from a pinned ai-music-theory source archive."""
import gzip, json, re, sys, zipfile
from pathlib import Path

REV = '355893cfe84a764e2994696218471e5008922804'


def build(archive):
    cards = {}
    with zipfile.ZipFile(archive) as z:
        for name in sorted(z.namelist()):
            if not name.startswith('ai-music-theory-'+REV+'/concept-cards/') or not name.endswith('.md'):
                continue
            key = name.split('/concept-cards/')[1][:-3]
            body = z.read(name).decode('utf-8-sig').replace('\r','')
            parts = body.split('---\n',2)
            meta, content = parts[1:] if len(parts)==3 and not parts[0].strip() else ('',body)
            title = re.search(r'^concept: *(.+)',meta,re.M)
            title = title[1].strip('" ') if title else key.split('/')[-1].replace('-',' ')
            links = re.findall(r'^  - "?([^"\n]+)',meta.split('answers_questions:')[0],re.M)
            content = re.sub(r"(?m)^#+ .*?$", "", content)
            paragraphs = [p.strip() for p in re.split(r'\n\s*\n|\n(?=#)',content) if p.strip() and not p.strip().startswith(('#','---','!['))]
            summary = ' '.join(paragraphs[0].split())[:700] if paragraphs else ''
            if summary:
                cards[key] = [title, summary, links]
    if len(cards)<4000:
        raise ValueError('wrong revision or archive')
    Path('theory.json.gz').write_bytes(gzip.compress(json.dumps(cards,ensure_ascii=False).encode(),mtime=0))
    print(len(cards))


if __name__=='__main__':
    build(sys.argv[1])
