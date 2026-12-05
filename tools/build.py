#!/usr/bin/env python3
"""Import the Parafia crawler archive and generate a local or rights-cleared static library."""
import argparse, csv, hashlib, html, json, sqlite3, re, shutil
from pathlib import Path
from urllib.parse import urlsplit, unquote
ROOT=Path(__file__).resolve().parents[1]
SCOPE='/biblioteka/svyatoottsivski-tvory/'

def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))

def uid(url): return hashlib.sha256(url.encode()).hexdigest()[:24]

def within(root, rel):
    p=(root/rel).resolve()
    if not p.is_relative_to(root.resolve()): raise ValueError('Invalid archive path: '+rel)
    return p

def import_archive(archive, all_library=False, metadata=None, rights=None):
    metadata=metadata or {}; rights=rights or {}; records=[]; issues=[]
    with sqlite3.connect(archive/'archive.sqlite3') as db:
        db.row_factory=sqlite3.Row
        rows=db.execute('SELECT * FROM jobs ORDER BY url').fetchall()
    for row in rows:
        u=row['final'] or row['url']; path=urlsplit(u).path.rstrip('/')+'/'
        if row['kind']!='page' or not (path.startswith(SCOPE) or all_library and path.startswith('/biblioteka/')): continue
        if row['status']!='done': issues.append({'url':u,'issue':row['status']}); continue
        p=within(archive,row['file'])
        if not p.is_file() or p.suffix!='.txt': issues.append({'url':u,'issue':'missing text'}); continue
        raw=p.read_text(encoding='utf-8-sig'); lines=raw.splitlines(); body=raw
        if len(lines)>=2 and lines[1].startswith('Джерело: '): body='\n'.join(lines[2:]).strip()
        if not body: issues.append({'url':u,'issue':'empty text'}); continue
        if 'REVIEW:' in row['note']: issues.append({'url':u,'issue':row['note']})
        m=metadata.get(u,{}); r=rights.get(u,{})
        status=r.get('status','unreviewed'); evidence=r.get('evidence','')
        cleared=status in ('public_domain','licensed','permission') and bool(evidence.strip())
        if status=='licensed' and not r.get('license','').strip(): cleared=False
        parts=[unquote(x) for x in urlsplit(u).path.strip('/').split('/')]
        records.append(dict(id=uid(u),url=u,parent=row['parent'],title=m.get('title') or row['title'] or parts[-1],author=m.get('author',''),work=m.get('work',''),century=m.get('century',''),translator=m.get('translator',''),edition=m.get('edition',''),kind=m.get('kind','unclassified'),attribution=m.get('attribution','unreviewed'),rights=status,rights_evidence=evidence,license=r.get('license',''),cleared=cleared,body=body,section='/'.join(parts[2:]),sha256=hashlib.sha256(body.encode()).hexdigest()))
    unique={r['url']:r for r in records}; records=list(unique.values())
    return records,issues

def build(records,issues,out,public=False):
    out.mkdir(parents=True,exist_ok=True)
    marker=out/'.patrologia-build'
    if any(out.iterdir()) and not marker.exists(): raise ValueError('Output folder is not a Patrologia build; choose an empty folder.')
    marker.write_text('generated\n')
    if public: records=[r for r in records if r['cleared'] and r['kind'] in ('work','chapter','volume') and r['author']]
    for name in ('library.json','library.sqlite3','review.csv','index.html'):
        (out/name).unlink(missing_ok=True)
    (out/'library.json').write_text(json.dumps(records,ensure_ascii=False),encoding='utf-8')
    with sqlite3.connect(out/'library.sqlite3') as db:
        db.execute('CREATE TABLE texts (id TEXT PRIMARY KEY, title TEXT, author TEXT, work TEXT, url TEXT, body TEXT, metadata TEXT)')
        db.executemany('INSERT INTO texts VALUES (?,?,?,?,?,?,?)',[(r['id'],r['title'],r['author'],r['work'],r['url'],r['body'],json.dumps({k:v for k,v in r.items() if k!='body'},ensure_ascii=False)) for r in records])
        try:
            db.execute('CREATE VIRTUAL TABLE search USING fts5(id UNINDEXED,title,author,work,body)')
            db.execute('INSERT INTO search SELECT id,title,author,work,body FROM texts')
        except sqlite3.OperationalError: print('SQLite FTS5 unavailable; browser search still works.')
    if not public:
        with (out/'review.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=['url','issue']); w.writeheader(); w.writerows(issues)
            w.writerows({'url':r['url'],'issue':'metadata or rights review needed'} for r in records if not r['cleared'] or r['kind']=='unclassified' or not r['author'])
    template=(ROOT/'tools'/'reader.html').read_text(encoding='utf-8')
    data=json.dumps(records,ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    (out/'index.html').write_text(template.replace('__LIBRARY_DATA__',data).replace('__MODE__','Публічне видання' if public else 'Локальний робочий архів'),encoding='utf-8')
    print(f'{len(records)} records, {len(issues)} archive issues. Output: {out}')

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('archive',type=Path); p.add_argument('--output',type=Path); p.add_argument('--all-library',action='store_true'); p.add_argument('--public',action='store_true'); a=p.parse_args()
    out=a.output or ROOT/('build/public' if a.public else 'private/reader')
    if a.archive.resolve()==out.resolve() or a.archive.resolve().is_relative_to(out.resolve()): p.error('Choose output outside archive ancestors')
    records,issues=import_archive(a.archive,a.all_library,read_json(ROOT/'catalog/metadata.json'),read_json(ROOT/'catalog/rights.json'))
    build(records,issues,out,a.public)
if __name__=='__main__': main()
