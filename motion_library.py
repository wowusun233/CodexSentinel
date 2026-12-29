"""Read-only bundled references. No model requests, ledger writes or browser code."""
import json
import zlib
import hashlib
from functools import lru_cache
from pathlib import Path

from motion_report import PROMPT, VERSION, digest, render

ROOT=Path(__file__).resolve().parent
RESOURCE=ROOT/'reference'/'animation-library.bin'
PREVIEWS=ROOT/'reference'/'animation-previews'
EXPECTED='c561a615bf310800863c07acc67600676cc910a0626ba0da0dd261ab5d0803f1'

@lru_cache(maxsize=1)
def library():
    data=RESOURCE.read_bytes()
    if hashlib.sha256(data).hexdigest()!=EXPECTED:
        raise ValueError('内置参考库校验失败，请重新获取完整的程序。')
    packet=json.loads(zlib.decompress(data))
    rows=packet['works']
    if packet['prompt']!=PROMPT or packet['version']!=VERSION or len(rows)!=51 or len(packet['failures'])!=2:
        raise ValueError('参考库版本或作品数量不符。')
    pairs=set()
    for r in rows:
        if r['html_sha256']!=digest(r['svg']) or r['version']!=VERSION or r['initial_entries']!=0:
            raise ValueError('参考作品校验失败。')
        pairs.add((r['model'],r['effort']))
        r['reference']=True
    if len(pairs)!=len(rows): raise ValueError('参考作品重复。')
    return packet

def title(r):
    return r['model']+'  /  '+(r.get('effort') or '默认')

def preview(row):
    return PREVIEWS/(row['html_sha256']+'.png')

def full_gallery():
    data=library()
    return render(data['works'],library=True,failures=data['failures'],planned=53)

def comparison(db,rows):
    # Only explicitly selected, in-memory reference objects are used as references.
    pool=library()['works']
    selected=[row if any(row is ref for ref in pool) else dict(row,svg=db.artwork(row['id']),reference=False)
              for row in rows]
    return render(selected)
