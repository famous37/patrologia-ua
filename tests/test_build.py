import tempfile, unittest, sqlite3, json, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from build import import_archive, build

class TestBuild(unittest.TestCase):
    def test_import_and_public_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); archive=root/'archive'; archive.mkdir()
            prefix='https://parafia.org.ua/biblioteka/svyatoottsivski-tvory/'
            with sqlite3.connect(archive/'archive.sqlite3') as db:
                db.execute('CREATE TABLE jobs(url TEXT,kind TEXT,parent TEXT,label TEXT,status TEXT,final TEXT,file TEXT,title TEXT,note TEXT,bytes INTEGER)')
                for i in range(2):
                    url=prefix+str(i)+'/'; name=f'{i}.txt'; (archive/name).write_text(f'Твір {i}\nДжерело: {url}\n\nТекст {i} </script>',encoding='utf-8'); db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(url,'page',prefix,'','done',url,name,f'Твір {i}','',0))
            meta={prefix+'0/':{'author':'Автор','kind':'work'}}; rights={prefix+'0/':{'status':'permission','evidence':'Synthetic test evidence'}}
            rows,issues=import_archive(archive,metadata=meta,rights=rights); self.assertEqual(len(rows),2); self.assertEqual(issues,[])
            out=root/'reader'; build(rows,issues,out); self.assertEqual(len(json.loads((out/'library.json').read_text())),2)
            build(rows,issues,out,public=True); public=json.loads((out/'library.json').read_text()); self.assertEqual(len(public),1); self.assertFalse((out/'review.csv').exists()); self.assertNotIn('Текст 1',(out/'index.html').read_text()); self.assertNotIn('Текст 0 </script>',(out/'index.html').read_text())
            with sqlite3.connect(out/'library.sqlite3') as db:self.assertEqual(db.execute('SELECT count(*) FROM texts').fetchone()[0],1)
if __name__=='__main__':unittest.main()
