#!/usr/bin/env python3
"""Archive the public Parafia library. Python 3.9+, requests, beautifulsoup4."""
import argparse, csv, hashlib, mimetypes, re, sqlite3, sys, time
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote, parse_qsl, urlencode
from urllib.robotparser import RobotFileParser
from email.message import Message
import requests
from bs4 import BeautifulSoup

ROOT = 'https://parafia.org.ua/biblioteka/'
HOST = 'parafia.org.ua'
UA = 'ParafiaLibraryArchive/1.0 (personal offline reading)'
EXT = set('pdf djvu djv epub mobi fb2 txt rtf doc docx odt xls xlsx ppt pptx zip rar 7z tar gz bz2 xz jpg jpeg png gif webp tif tiff svg avif bmp mp3 ogg wav m4a flac mp4 webm avi mov m4v'.split())
SHORT = {'bit.ly', 'tinyurl.com', 'goo.gl', 't.co'}
REMOVE = 'script, style, noscript, iframe, form, nav, .navigation, .post-navigation, .post-footer, .postfooter, .comments, .commentlist, #comments, #respond, #commentform, .sidebar, #sidebar, .widget, .sharedaddy, .share, .social, .edit-link, .screen-reader-text, header, footer'

def norm(raw, base=ROOT):
    try:
        p = urlsplit(urljoin(base, raw.strip()))
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password: return None
        host = p.hostname.lower()
        internal = host in (HOST, 'www.'+HOST)
        if internal:
            host = HOST
            scheme = 'https'
        else:
            scheme = p.scheme
            host = p.netloc.lower()
        q = [(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not (k.startswith('utm_') or k in ('fbclid','gclid'))]
        if internal and any(k in ('replytocom','preview','action','share') for k,v in q): return None
        path = p.path or '/'
        return urlunsplit((scheme,host,path,urlencode(q) if internal else p.query,''))
    except (ValueError, AttributeError): return None

def library(u):
    p=urlsplit(u)
    return p.hostname==HOST and (p.path.rstrip('/')=='/biblioteka' or p.path.startswith('/biblioteka/')) and not re.search(r'/(?:feed|trackback|embed)/?$',p.path)

def suffix(u): return Path(unquote(urlsplit(u).path)).suffix.lower().lstrip('.')

def safe(s, limit=90):
    s=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', unquote(s)).strip(' .') or '_'
    if s.upper() in {'CON','PRN','AUX','NUL',*[f'{k}{i}' for k in ('COM','LPT') for i in range(1,10)]}: s='_'+s
    if len(s.encode('utf-8'))>limit:
        s=s.encode('utf-8')[:limit-13].decode('utf-8','ignore')+'_'+hashlib.sha1(s.encode()).hexdigest()[:10]
    return s

def digest(u): return hashlib.sha256(u.encode()).hexdigest()[:12]

def page_dir(u):
    p=urlsplit(u); parts=[safe(x) for x in p.path.strip('/').split('/') if x]
    if p.query: parts.append('_query_'+digest(u))
    if not library(u): parts=['_other',digest(u)]
    return Path('pages',*parts)

def content(soup):
    # Common WordPress / Atahualpa article-body selectors, with conservative fallback.
    for sel in ('.post-bodycopy','.post-body','.entry-content','.post-content','article .content','article','main','#middle','#content'):
        candidates=soup.select(sel)
        if candidates:
            node=max(candidates,key=lambda n:len(n.get_text(strip=True)))
            if node.get_text(strip=True) or node.find('img'): return node,sel
    return soup.body or soup,'body-fallback'

def cleaned(node):
    c=BeautifulSoup(str(node),'html.parser')
    for t in c.select(REMOVE): t.decompose()
    return c

def plain(node):
    c=BeautifulSoup(str(node),'html.parser')
    for br in c.find_all('br'): br.replace_with('\n')
    for tag in c.find_all(['p','div','h1','h2','h3','h4','h5','h6','li','blockquote','tr','pre','section']):
        tag.insert_after('\n\n')
    for img in c.find_all('img'):
        if img.get('alt'): img.replace_with('[Зображення: '+img['alt']+']')
    txt=c.get_text(separator='')
    txt=re.sub(r'[^\S\n]+',' ',txt)
    txt='\n'.join(x.strip() for x in txt.splitlines())
    return re.sub(r'\n{3,}','\n\n',txt).strip()

class Archive:
    def __init__(self,args):
        self.a=args; self.out=Path(args.output).expanduser().resolve(); self.out.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.out/'archive.sqlite3')
        self.db.execute('''CREATE TABLE IF NOT EXISTS jobs (url TEXT PRIMARY KEY, kind TEXT, parent TEXT, label TEXT, status TEXT DEFAULT 'pending', final TEXT DEFAULT '', file TEXT DEFAULT '', title TEXT DEFAULT '', note TEXT DEFAULT '', bytes INTEGER DEFAULT 0)''')
        self.db.execute("UPDATE jobs SET status='pending' WHERE status='working'")
        if args.retry_failed: self.db.execute("UPDATE jobs SET status='pending' WHERE status='failed'")
        self.db.commit()
        self.s=requests.Session(); self.s.headers.update({'User-Agent':UA,'Accept':'*/*'})
        self.robots={}; self.last={}; self.enqueue(ROOT,'page','','Бібліотека'); self.db.commit()
    def enqueue(self,u,kind,parent,label):
        self.db.execute('INSERT OR IGNORE INTO jobs(url,kind,parent,label,status) VALUES (?,?,?,?,?)',(u,kind,parent,label[:500],'reference' if kind=='reference' else 'pending'))
    def update(self,u,status,final='',file='',title='',note='',size=0):
        self.db.execute('UPDATE jobs SET status=?,final=?,file=?,title=?,note=?,bytes=? WHERE url=?',(status,final,file,title,note,size,u)); self.db.commit()
    def pace(self,u,delay=None):
        h=urlsplit(u).netloc; d=self.a.delay if delay is None else max(self.a.delay,delay)
        time.sleep(max(0,d-(time.monotonic()-self.last.get(h,0)))); self.last[h]=time.monotonic()
    def allowed(self,u):
        p=urlsplit(u); origin=p.scheme+'://'+p.netloc
        if origin not in self.robots:
            self.pace(origin)
            with self.s.get(origin+'/robots.txt',timeout=(15,45),allow_redirects=True) as r:
                if r.status_code in (401,403): self.robots[origin]=False
                elif r.status_code in (404,410): self.robots[origin]=True
                elif r.status_code>=400: raise RuntimeError('robots.txt HTTP '+str(r.status_code))
                else:
                    rp=RobotFileParser(); rp.parse(r.text.splitlines()); self.robots[origin]=rp
        rp=self.robots[origin]
        if isinstance(rp,bool): return rp,0
        rate=rp.request_rate(UA); delay=rp.crawl_delay(UA) or 0
        if rate and rate.requests: delay=max(delay,rate.seconds/rate.requests)
        return rp.can_fetch(UA,u),delay
    def get(self,u):
        for i in range(11):
            ok,delay=self.allowed(u)
            if not ok: raise PermissionError('robots.txt disallows '+u)
            self.pace(u,delay)
            r=self.s.get(u,stream=True,timeout=(20,90),allow_redirects=False)
            if r.is_redirect:
                new=norm(r.headers.get('Location',''),u); r.close()
                if not new: raise RuntimeError('Invalid redirect')
                u=new; continue
            if r.status_code==429 or r.status_code>=500:
                status=r.status_code; retry=r.headers.get('Retry-After',''); r.close()
                if retry.isdigit(): time.sleep(min(300,int(retry)))
                elif status==429: time.sleep(30)
                raise RuntimeError('HTTP '+str(status))
            try: r.raise_for_status()
            except Exception: r.close(); raise
            return r,u
        raise RuntimeError('Too many redirects')
    def discover(self,soup,node,base):
        # Internal library links anywhere, including chapter-navigation controls.
        for a in soup.select('a[href], link[rel=next][href], link[rel=prev][href]'):
            u=norm(a.get('href',''),base)
            if u and library(u) and not suffix(u) in EXT:
                self.enqueue(u,'page',base,a.get_text(' ',strip=True))
        # Download media and attachments only from the article, not sidebar decorations.
        c=BeautifulSoup(str(node),'html.parser')
        for t in c.select('a[href], img, source, audio, video, object[data], embed[src], iframe[src]'):
            attrs=[]
            for name in ('href','src','data-src','data-original','data','poster'):
                if t.get(name): attrs.append(t[name])
            for name in ('srcset','data-srcset'):
                if t.get(name): attrs.extend(x.strip().split()[0] for x in t[name].split(',') if x.strip())
            for raw in attrs:
                u=norm(raw,base)
                if not u: continue
                h=urlsplit(u).hostname; label=t.get_text(' ',strip=True) or t.get('alt','')
                if library(u) and suffix(u) not in EXT: self.enqueue(u,'page',base,label)
                elif suffix(u) in EXT or t.name!='a' or h in SHORT or t.has_attr('download'):
                    self.enqueue(u,'asset',base,label)
                elif h==HOST and (urlsplit(u).path.startswith('/wp-content/uploads/') or any(k in ('attachment_id','download') for k,v in parse_qsl(urlsplit(u).query))):
                    self.enqueue(u,'asset',base,label)
                elif h!=HOST or not library(u):
                    self.enqueue(u,'reference',base,label)
    def process(self,u,kind):
        r,final=self.get(u)
        with r:
            ct=r.headers.get('Content-Type','').split(';')[0].lower()
            disp=r.headers.get('Content-Disposition','')
            html=ct in ('text/html','application/xhtml+xml') or (not ct and kind=='page')
            if html and (kind=='page' and library(final)):
                raw=r.content; soup=BeautifulSoup(raw,'html.parser'); node,selector=content(soup)
                title_node=soup.select_one('.post-title, .post-headline h2, h2.entry-title, h1.entry-title, article h1, article h2') or soup.title
                title=title_node.get_text(' ',strip=True) if title_node else final
                title=re.sub(r'\s*\|\s*«Наша Парафія»\s*$','',title)
                d=page_dir(u); folder=self.out/d; folder.mkdir(parents=True,exist_ok=True)
                (folder/'original.html').write_bytes(raw)
                text=plain(cleaned(node)); (folder/'text.txt').write_text(title+'\nДжерело: '+final+'\n\n'+text+'\n',encoding='utf-8')
                self.discover(soup,node,final)
                self.update(u,'done',final,str(d/'text.txt'),title,selector+(' | REVIEW: short text' if len(text)<100 else '')+(' | REVIEW: fallback' if selector=='body-fallback' else ''),len(raw)); return
            if html or ct=='application/json' or (ct.startswith('text/') and kind=='asset' and suffix(final) not in EXT and not disp):
                self.update(u,'external',final,note='Landing page / no direct downloadable file; inspect manually'); return
            if kind=='page' and self.a.texts_only:
                self.update(u,'skipped',final,note='Non-HTML resource in texts-only mode'); return
            msg=Message(); msg['Content-Disposition']=disp
            name=msg.get_filename() or Path(unquote(urlsplit(final).path)).name or 'download'
            if not Path(name).suffix: name+=(mimetypes.guess_extension(ct) or ('.'+suffix(u) if suffix(u) else '.bin'))
            ext=Path(name).suffix
            filename=safe(Path(name).stem,70)+'_'+digest(u)+('.'+safe(ext.lstrip('.'),20) if ext else '')
            folder=self.out/'files'/safe(urlsplit(final).hostname or 'unknown'); folder.mkdir(parents=True,exist_ok=True)
            target=folder/filename; part=target.with_name(target.name+'.part'); n=0
            with part.open('wb') as f:
                for chunk in r.iter_content(256*1024):
                    if chunk: f.write(chunk); n+=len(chunk)
            expected=r.headers.get('Content-Length','')
            if expected.isdigit() and not r.headers.get('Content-Encoding') and n!=int(expected): raise IOError(f'Incomplete download: {n}/{expected}')
            part.replace(target); self.update(u,'done',final,str(target.relative_to(self.out)),name,ct,n)
    def reports(self):
        self.db.commit(); cur=self.db.execute('SELECT * FROM jobs ORDER BY kind,url'); names=[x[0] for x in cur.description]; rows=cur.fetchall()
        for name,subset in [('manifest.csv',rows),('needs_review.csv',[r for r in rows if r[4] not in ('done',) or 'REVIEW:' in r[8]])]:
            with (self.out/name).open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f); w.writerow(names); w.writerows(subset)
        print('\nАрхів:',self.out,flush=True)
        for kind,status,count in self.db.execute('SELECT kind,status,count(*) FROM jobs GROUP BY kind,status'):
            print(f'{kind:10} {status:10} {count}',flush=True)
    def run(self):
        try:
            n=0
            while True:
                # Finish the HTML crawl before large downloads.
                query="SELECT url,kind FROM jobs WHERE status='pending' AND kind IN ('page','asset')"
                if self.a.texts_only: query+=" AND kind='page'"
                row=self.db.execute(query+" ORDER BY CASE kind WHEN 'page' THEN 0 ELSE 1 END,rowid LIMIT 1").fetchone()
                if not row: break
                u,kind=row; self.update(u,'working'); print(f'[{kind}] {u}',flush=True)
                for attempt in range(3):
                    try: self.process(u,kind); break
                    except PermissionError as e: self.update(u,'blocked',note=str(e)); break
                    except Exception as e:
                        print('  Помилка:',e,flush=True)
                        if attempt==2: self.update(u,'failed',note=str(e))
                        else: time.sleep(5*(attempt+1))
                n+=1
                if n%25==0: self.reports()
                if self.a.limit and n>=self.a.limit: break
        except KeyboardInterrupt: print('\nЗупинено. Запустіть ту саму команду для продовження.',flush=True)
        finally: self.reports(); self.db.close(); self.s.close()

def main():
    p=argparse.ArgumentParser(description='Parafia.org.ua library archival downloader')
    p.add_argument('--output',default='Parafia_Library'); p.add_argument('--delay',type=float,default=1.5,help='Seconds between requests to each host (minimum 1)')
    p.add_argument('--texts-only',action='store_true'); p.add_argument('--retry-failed',action='store_true'); p.add_argument('--limit',type=int,default=0,help='Limit jobs in this run, 0=unlimited')
    a=p.parse_args(); a.delay=max(1,a.delay); Archive(a).run()
if __name__=='__main__': main()
