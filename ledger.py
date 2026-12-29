"""Local-only result ledger. Ordinary Codex conversations never go into SQLite."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import csv
import json
import sqlite3
import statistics
import time

DEFAULT = dict(model='', effort='', cli='', mode='智能提醒', interval=180, rounds=1,
               limit=12, quiet=False, start_hour=23, end_hour=8, notify=True, paused=False,
               pin=False, opacity=100, watch=True, samples=True, close_tray=True)
KINDS = {'finger':'指纹', 'bench':'能力', 'token':'分词器', 'review':'重算'}
WARN = ('指纹持续不符', '能力持续下降', '分词器不符')
CHECK = ('建议复测','能力波动','候选交替','版本相近')
def nowstr(ts):
    return datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')

def quiet(settings, hour):
    a, b = settings['start_hour'], settings['end_hour']
    return settings['quiet'] and ((a <= hour < b) if a < b else (hour >= a or hour < b))

def comparable(a, b):
    return all(a.get(k) == b.get(k) for k in ('model','effort','source','version','kind','provider'))

def assess(item, history):
    """Newest first, only independent tests. Rescoring never counts as a repeat."""
    kind = item['kind']
    same = [r for r in history if comparable(item,r) and not r.get('error')]
    if item.get('error'):
        return '检测失败'
    if kind == 'token':
        return {None:'无法判断', True:'分词器匹配', False:'分词器不符'}[item['match']]
    if kind == 'bench':
        # Freeze the baseline during two successive low runs.
        scores = [r['score'] for r in same[:5]]
        if len(scores)<3:
            return '积累基线'
        base = statistics.median(scores)
        old = same[0]
        if old['status'] in ('能力波动','能力持续下降') and old.get('base') is not None:
            base = old['base']
        item.update(base=base, delta=round(item['score']-base,1))
        if item['score'] <= base-15:
            return '能力持续下降' if old['status'] in ('能力波动','能力持续下降') else '能力波动'
        return '基线内' if item['score'] >= base else '轻微波动'
    if not item.get('known'):
        return '未收录'
    if not item.get('reliable'):
        return '无法判断'
    if item.get('near') and not item['agrees']:
        return '版本相近'
    if kind == 'review':
        return '指纹匹配' if item['agrees'] else '建议复测'
    recent = [item] + same[:2]
    valid = [r for r in recent if r.get('known') and r.get('reliable') and not r.get('near')]
    names = Counter(r['prediction'] for r in valid if not r['agrees'])
    if not item['agrees'] and len(recent)==3 and names[item['prediction']]>=2:
        return '指纹持续不符'
    if len(valid)>=2 and len({r['agrees'] for r in valid})>1:
        return '候选交替'
    return '指纹匹配' if item['agrees'] else '建议复测'

class Ledger:
    def __init__(self, folder):
        self.folder=Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db=sqlite3.connect(self.folder/'sentinel.db', timeout=3)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, data TEXT, samples TEXT);
        CREATE TABLE IF NOT EXISTS budget(day TEXT PRIMARY KEY, used INTEGER);
        """)
        row=self.db.execute('SELECT value FROM config WHERE id=1').fetchone()
        self.cfg=DEFAULT.copy()
        if row:
            self.cfg.update(json.loads(row[0]))
        self.rows=[dict(json.loads(data),id=i,stored=bool(samples)) for i,data,samples in
                   self.db.execute("SELECT id,data,length(samples) FROM history ORDER BY id DESC")]

    def save(self):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO config VALUES(1,?)',
                            (json.dumps({k:self.cfg[k] for k in DEFAULT}),))

    def used(self):
        day = datetime.now().date().isoformat()
        r=self.db.execute("SELECT used FROM budget WHERE day=?",(day,)).fetchone()
        return r[0] if r else 0

    def spend(self):
        if self.used() >= self.cfg['limit']:
            raise RuntimeError('已达今日主动检测上限')
        with self.db:
            self.db.execute('INSERT INTO budget VALUES(?,1) ON CONFLICT(day) DO UPDATE SET used=used+1',
                            (datetime.now().date().isoformat(),))

    def add(self, row):
        row=dict(row)
        data=row.pop('samples',None) if 'samples' in row else None
        if not self.cfg['samples']:
            data=None
        row.setdefault('ts',time.time())
        row['status']=assess(row,self.rows)
        with self.db:
            cur=self.db.execute('INSERT INTO history(data,samples) VALUES(?,?)',
                (json.dumps(row,ensure_ascii=False), json.dumps(data) if data else None))
        row.update(id=cur.lastrowid,stored=bool(data))
        self.rows.insert(0,row)
        return row

    def samples(self,i):
        data=self.db.execute('SELECT samples FROM history WHERE id=?',(i,)).fetchone()
        return json.loads(data[0]) if data and data[0] else None

def export_rows(rows, path):
    fields=['time','kind','model','effort','source','reported','version','status','prediction',
            'probability','score','base','delta','tokenizer','seconds','note','error']
    if str(path).lower().endswith('.csv'):
        with open(path,'w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f)
            writer.writerow(fields)
            for r in rows:
                vals=[nowstr(r['ts'])]+[r.get(k,'') for k in fields[1:]]
                writer.writerow(["'"+s if isinstance(s,str) and s.lstrip().startswith(('=','+','-','@')) else s for s in vals])
    else:
        Path(path).write_text(json.dumps([dict(r,time=nowstr(r['ts'])) for r in rows],
                          ensure_ascii=False,indent=2),encoding='utf-8')
