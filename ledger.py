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
               pin=False, opacity=100, watch=True, samples=True, close_tray=True,
               level=0, context_level=2, session_id='')
KINDS = {'finger':'指纹', 'bench':'能力', 'token':'分词器', 'review':'重算','tools':'工具诊断',
         'visual':'鹈鹕静态图','motion':'鹈鹕动画'}
WARN = ('指纹持续不符', '能力持续下降', '单项持续下降','分词器不符')
CHECK = ('建议复测','能力波动','单项波动','工具待核验','工具回答有误','候选交替','版本相近')
def nowstr(ts):
    return datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')

def quiet(settings, hour):
    a, b = settings['start_hour'], settings['end_hour']
    return settings['quiet'] and ((a <= hour < b) if a < b else (hour >= a or hour < b))

def comparable(a, b):
    return all(a.get(k) == b.get(k) for k in ('model','effort','source','version','kind','provider','profile','path_mode','pair'))

def _band(values,lo,hi):
    center=statistics.median(values)
    mad=statistics.median(abs(v-center) for v in values)
    return center, max(lo,min(hi,round(3*1.4826*mad)))

def assess_v2(item,same):
    # Keep paired calibration and incomplete runs out of ordinary baselines.
    if item.get('pair'):
        return '强度对照'
    if any(d['score'] is None for d in item['details']):
        return '工具待核验'
    good=[r for r in same if r['status']!='工具待核验']
    ref=[r for r in good if not r.get('signals')][:7]
    item['baseline_n']=len(ref)
    if len(ref)<3:
        return '积累基线'
    base,cut=_band([r['score'] for r in ref],8,16)
    item.update(base=base,delta=round(item['score']-base,1),threshold=cut)
    signals=['综合'] if item['delta']<=-cut else []
    for dim in item['details']:
        values=[v['score'] for r in ref for v in r['details'] if v['name']==dim['name'] and v['score'] is not None]
        if len(values)<3: continue
        avg,limit=_band(values,18,35)
        dim.update(base=avg,delta=round(dim['score']-avg,1),threshold=limit)
        if dim['delta']<=-limit: signals.append(dim['name'])
    item['signals']=signals
    prior=good[0].get('signals') or []
    item['confirmed']=[s for s in signals if s in prior]
    if len([s for s in signals if s!='综合'])==1:
        if any(s!='综合' for s in item['confirmed']): return '单项持续下降'
        if not item['confirmed']: return '单项波动'
    if '综合' in item['confirmed']: return '能力持续下降'
    if item['confirmed']: return '单项持续下降'
    if '综合' in signals: return '能力波动'
    if signals: return '单项波动'
    return '基线内' if item['delta']>=0 else '轻微波动'

def assess(item, history):
    """Newest first, only independent tests. Rescoring never counts as a repeat."""
    kind = item['kind']
    same = [r for r in history if comparable(item,r) and not r.get('error')]
    if item.get('error'):
        if kind=='motion' and item.get('has_original'): return '仅存原文'
        return '检测失败'
    if kind=='motion':
        if item.get('playback') and item['playback']!=['moving']: return '播放待核验'
        return '动画已保存' if item.get('animated') else '未检测到动画'
    if kind=='visual':
        return '作品已保存'
    if kind == 'token':
        return {None:'无法判断', True:'分词器匹配', False:'分词器不符'}[item['match']]
    if kind == 'tools':
        score=item['details'][0]['score']
        return '工具待核验' if score is None else ('工具正常' if score==100 else '工具回答有误')
    if kind == 'bench':
        if item.get('version')=='2.0':
            return assess_v2(item,same)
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
        # Older releases may still be running. Copy only the newest schema once.
        legacy=self.folder/'sentinel-v2.1.db'
        if not legacy.is_file(): legacy=self.folder/'sentinel-v2.db'
        if not legacy.is_file(): legacy=self.folder/'sentinel.db'
        path=self.folder/'sentinel-v2.2.db'
        first=not path.exists() and legacy.is_file()
        if first:
            import uuid
            pending=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
            src=sqlite3.connect(legacy.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)
            dest=sqlite3.connect(pending)
            try:
                src.backup(dest)
                with dest:
                    config=dest.execute('SELECT value FROM config WHERE id=1').fetchone()
                    if config:
                        old=json.loads(config[0])
                        old.update(mode='智能提醒')
                        dest.execute('UPDATE config SET value=? WHERE id=1',(json.dumps(old),))
            finally:
                src.close()
                dest.close()
            pending.replace(path)
        self.db=sqlite3.connect(path, timeout=3)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, data TEXT, samples TEXT);
        CREATE TABLE IF NOT EXISTS budget(day TEXT PRIMARY KEY, used INTEGER);
        CREATE TABLE IF NOT EXISTS artwork(id INTEGER PRIMARY KEY, svg TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS motion_original(id INTEGER PRIMARY KEY, body BLOB NOT NULL);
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
        art=row.pop('svg',None)
        raw=row.pop('reply',None)
        row.pop('has_original',None)
        row.setdefault('ts',time.time())
        if row['kind']=='motion':
            if isinstance(raw,str):
                row.pop('samples',None)
                return self._add_motion(row,raw)
            # Bundled, imported and older works already contain extracted HTML.
            if not row.get('error'):
                import motion_safety
                if isinstance(art,str) and art:
                    row['animated']=motion_safety.detect_animation(art)
                else: row['error']='没有收到作品内容。'
        data=row.pop('samples',None) if 'samples' in row else None
        if not self.cfg['samples']:
            data=None
        row['status']=assess(row,self.rows)
        with self.db:
            cur=self.db.execute('INSERT INTO history(data,samples) VALUES(?,?)',
                (json.dumps(row,ensure_ascii=False), json.dumps(data) if data else None))
            if art and row['kind'] in ('visual','motion') and not row.get('error'):
                self.db.execute('INSERT INTO artwork(id,svg) VALUES(?,?)',(cur.lastrowid,art))
        row.update(id=cur.lastrowid,stored=bool(data))
        self.rows.insert(0,row)
        return row

    def _add_motion(self,row,raw):
        import motion_report
        row['has_original']=True
        pending=dict(row,status='仅存原文',error='原始回复已保存，HTML 提取尚未完成。')
        # Commit independently. Even an interrupted extraction leaves a usable
        # entry. The reply is never copied into history JSON, samples or CSV.
        with self.db:
            i=self.db.execute('INSERT INTO history(data) VALUES(?)',(json.dumps(pending),)).lastrowid
            self.db.execute('INSERT INTO motion_original(id,body) VALUES(?,?)',
                            (i,raw.encode('utf8','surrogatepass')))
        pending.update(id=i,stored=False)
        self.rows.insert(0,pending)
        art=None
        try:
            row=motion_report.validate(dict(row,reply=raw))
            art=row.pop('svg')
        except ValueError as exc:
            row['error']=str(exc)
        except Exception as exc:
            row['error']=f'提取 HTML 时出错（{type(exc).__name__}），可查看完整回复。'
        row['status']=assess(row,self.rows)
        try:
            with self.db:
                if art is not None:
                    self.db.execute('INSERT INTO artwork(id,svg) VALUES(?,?)',(i,art))
                self.db.execute('UPDATE history SET data=? WHERE id=?',(json.dumps(row),i))
        except sqlite3.Error as exc:
            pending['error']=f'原始回复已保存，写入 HTML 时出错（{exc}）。'
            return pending
        row.update(id=i,stored=False)
        self.rows[0]=row
        return row

    def original(self,i):
        record=self.db.execute('SELECT body FROM motion_original WHERE id=?',(i,)).fetchone()
        return record[0].decode('utf8','surrogatepass') if record else None

    def artwork(self,i):
        r=self.db.execute('SELECT svg FROM artwork WHERE id=?',(i,)).fetchone()
        if not r: raise ValueError('找不到该作品的本地内容。')
        return r[0]

    def samples(self,i):
        data=self.db.execute('SELECT samples FROM history WHERE id=?',(i,)).fetchone()
        return json.loads(data[0]) if data and data[0] else None

def export_rows(rows, path):
    fields=['time','kind','model','effort','source','reported','reported_effort','version','status','prediction',
            'probability','score','base','delta','profile','path_mode','baseline_n','threshold','signals','confirmed',
            'pair','actual_calls','input_tokens','output_tokens','reasoning_tokens','tokenizer','seconds',
            'animated','run_id','initial_entries','artifact_source','note','error']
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
