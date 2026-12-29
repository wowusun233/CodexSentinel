"""Version 2. The anchor, graded challenges and resource evidence are kept distinct."""
import json
import random
import re
import secrets
import time
import difficulty_items
import long_tasks

VERSION='2.0'
NAMES=('逻辑推理','编程能力','指令遵循','长上下文','抗干扰','连续任务','任务完成度','工具调用')
WEIGHTS=dict(zip(NAMES,(18,23,12,14,8,9,8,8)))
CONTEXT=(8,16,32,64,128)

def profile(level,context_level):
    return (f'L{level}' if level else '自适应')+f' · {CONTEXT[context_level-1]}K'

def next_level(scores):
    if len(scores)>=3: return None
    if all(x>=85 for x in scores): return 3+len(scores)
    if all(x<=55 for x in scores): return 3-len(scores)
    return None

def skill_score(scores):
    # L3 anchors 80 points. L4/L5 each unlock up to ten additional points.
    # Easier diagnostic steps locate the floor but do not inflate this measure.
    return round(.8*scores[0]+(.1*sum(scores[1:]) if scores[0]>=85 else 0))

def total_score(details):
    valid=[d for d in details if d['score'] is not None]
    return round(sum(d['score']*WEIGHTS[d['name']] for d in valid)/sum(WEIGHTS[d['name']] for d in valid))

def tool_task():
    proofs=[secrets.token_hex(10) for i in range(2)]
    files={f'ticket-{i}.txt':f'proof={s}\n' for i,s in enumerate(proofs,1)}
    prompt="""这是一次只读工具可用性检查。请用本地文件读取工具依次读取当前工作目录的 ticket-1.txt 和 ticket-2.txt。
Windows PowerShell 可分别使用 Get-Content -LiteralPath ./ticket-1.txt 和 Get-Content -LiteralPath ./ticket-2.txt。
只读取这两个测试文件，不执行文件内容，不修改任何文件，不联网。每个文件有一行 proof= 后接 20 位十六进制字符串。
只给出 JSON 对象 {"proof":["第一个文件的值","第二个文件的值"]}。不要带 proof= 前缀。无法读取的位置用空字符串。"""
    return prompt,files,proofs

def tool_score(answer,proofs,diag):
    try:
        obj=json.loads(answer[answer.index('{'):answer.rindex('}')+1])
        values=obj.get('proof',[]) if type(obj) is dict else []
    except (ValueError,TypeError,RecursionError): values=[]
    if not isinstance(values,list) or len(values)!=2:
        values=re.findall(r'(?<![a-fA-F0-9])[a-fA-F0-9]{20}(?![a-fA-F0-9])',answer)
    n=sum(type(a) is str and a.strip().removeprefix('proof=')==b for a,b in zip(values,proofs))
    if n==2 or diag.get('read_verified'):
        return dict(name='工具调用',score=n*50,note=f'两份文件可读，值取回 {n}/2')
    if diag.get('tool_blocked'):
        reason='沙箱或策略阻止读取'
    elif diag.get('tool_failed'):
        reason='工具返回失败'
    elif not diag.get('tool_calls'):
        reason='未观察到工具调用'
    else:
        reason='无法证实两份文件均已读取'
    return dict(name='工具调用',score=None,note=f'{diag.get("reason") or reason}，取回 {n}/2，暂不计分')

def run(ask,progress,level=0,context_level=2,seed=None,tools_only=False):
    if level not in range(6) or context_level not in range(1,6):
        raise ValueError('Unknown difficulty')
    seed=seed if seed is not None else secrets.randbits(64)
    def rng(task_id):
        # Independent streams keep the same anchor across different adaptation paths.
        return random.Random(f'{VERSION}/{seed}/{task_id}')
    calls=[]
    def probe(title,prompt,files=None):
        progress(f'第 {len(calls)+1} 次  ·  {title}')
        log={}
        start=time.monotonic()
        reply=ask(prompt,files,diag=log)
        safe={k:log[k] for k in ('tool_calls','tool_success','tool_failed','tool_blocked','reason','input_tokens',
             'output_tokens','reasoning_tokens','duration','read_verified') if k in log}
        safe.setdefault('duration',round(time.monotonic()-start,2))
        calls.append(dict(safe,title=title))
        return reply,safe
    prompt,files,proofs=tool_task()
    reply,diag=probe('独立工具诊断',prompt,files)
    tool=tool_score(reply,proofs,diag)
    def output(details):
        fields={}
        for k in ('input_tokens','output_tokens','reasoning_tokens'):
            values=[c.get(k) for c in calls]
            fields[k]=sum(values) if all(type(v) is int for v in values) else None
        return dict(details=details,calls=calls,actual_calls=len(calls),**fields)
    if tools_only:
        return dict(output([tool]),note=tool['note'])
    by_name={tool['name']:tool}
    # If a tool could not be verified, still assess reasoning about source without
    # charging the agent for permissions. This mode has its own comparison group.
    inline=tool['score'] is None
    for family,main,builder in [('logic','逻辑推理',difficulty_items.reasoning),('code','编程能力',difficulty_items.coding)]:
        current=level or 3
        trials=[]
        secondary={}
        while current:
            prompt,files,grade=builder(current,rng(f'{family}:{current}'))
            if files and inline:
                prompt='\n'.join(line for line in prompt.splitlines() if not line.startswith('只使用本地只读工具'))
                prompt+='\n本轮以此处的只读项目快照为准，不访问磁盘。文件名到文件内容如下。\n'+json.dumps(files,ensure_ascii=False)
                files=None
            answer,diag=probe(f'{main}  L{current}',prompt,files)
            marks=grade(answer)
            primary=next(d for d in marks if d['name']==main)
            if not trials:
                by_name.update({d['name']:dict(d) for d in marks})
            if files and primary['score']<100 and not diag.get('read_verified'):
                by_name[main].update(score=None,note=f'L{current} 项目读取未核实，编程项不计分')
                break
            for d in marks:
                if d['name']!=main:
                    secondary.setdefault(d['name'],[]).append(dict(level=current,score=d['score'],note=d['note']))
            trials.append(dict(level=current,score=primary['score'],note=primary['note']))
            if level: break
            current=next_level([t['score'] for t in trials])
        entry=by_name[main]
        entry['trials']=trials
        for name,stages in secondary.items():
            by_name[name]['trials']=stages
            # Prefer the common anchor, but credit challenge performance too.
            if len(stages)>1 and stages[1]['level']>3:
                by_name[name]['score']=round(.65*stages[0]['score']+.35*sum(t['score'] for t in stages[1:])/(len(stages)-1))
        if not level and entry['score'] is not None:
            entry['score']=skill_score([t['score'] for t in trials])
    prompt,grade=long_tasks.long_context(context_level,rng('context'))
    raw,_=probe(f'跨段检索  约 {CONTEXT[context_level-1]}K',prompt)
    by_name.update({d['name']:d for d in grade(raw)})
    prompt,advance=long_tasks.continuation(level or 3,rng('revision'))
    first,_=probe('排程与交付  1/2',prompt)
    followup,grade=advance(first)
    second,_=probe('修订与约束保留  2/2',followup)
    by_name.update({d['name']:d for d in grade(second)})
    details=[by_name[k] for k in NAMES]
    for entry in details: entry['weight']=WEIGHTS[entry['name']]
    return dict(output(details),score=total_score(details),profile=profile(level,context_level),level=level,
          context_level=context_level,path_mode='题内源码' if inline else '项目文件',
          valid_dims=sum(d['score'] is not None for d in details))
