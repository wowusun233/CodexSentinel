"""Recreate the compact bank from the upstream GitHub snapshot, offline once cached."""
import json
import struct
import hashlib
from pathlib import Path
from urllib.request import urlopen
import lmfpd

REV = '8256f190c9cccb72e16ad0d2827e057644f657df'
def main():
    p=Path('reference')
    p.mkdir(exist_ok=True)
    for f in ['holdout/samples.jsonl','data/shared_detector.bin','data/unified_bank.json']:
        dest=p/Path(f).name
        if not dest.is_file():
            with urlopen(f'https://raw.githubusercontent.com/Ikaleio/dubias/{REV}/{f}',timeout=180) as r:
                dest.write_bytes(r.read())
    bank=json.loads((p/'unified_bank.json').read_bytes())
    binary=(p/'shared_detector.bin').read_bytes()
    metadata=dict(schema='lmfpd-data-v1',detector_schema='shared-detector-v2',built_at=bank['built_at'],
        models=[{k:m[k] for k in ('id','display_name','family','family_name','response_count')} for m in bank['models']],
        files={'shared_detector.bin':{'sha256':hashlib.sha256(binary).hexdigest()}})
    header=json.dumps(metadata,separators=(',',':')).encode()
    dest=Path('bank')
    dest.mkdir(exist_ok=True)
    (dest/'data.bin').write_bytes(struct.pack('<I',len(header))+header+binary)
    check=[]
    with (p/'samples.jsonl').open(encoding='utf8') as f:
        for j in map(json.loads,f):
            if j['model']=='gpt-5.4' and j['group_id']=='group-1' and j.get('text'):
                check.append({k:j[k] for k in ('expected_count','text')})
    assert len(check)==3
    (dest/'check.json').write_text(json.dumps(check,ensure_ascii=False),encoding='utf-8')
    d=lmfpd.load(source=[],cache=dest/'data.bin',ttl=float('inf'))
    a=d.analyze(check)
    assert a['prediction']=='gpt-5.4'
    print(len(metadata['models']),d.built_at,a['prediction'],a['probability'])
if __name__=='__main__':
    main()
