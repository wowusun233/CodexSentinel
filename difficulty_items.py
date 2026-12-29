
"""Sentinel v2. Generate independent tasks and grade data, never execute answers."""
import ast
import itertools
import json
import operator
import re


def _check_level(level):
    if type(level) is not int or level not in range(1, 6):
        raise ValueError('difficulty must be 1..5')


def _read(text):
    """A loose parse can recover content marks without awarding full format marks."""
    if not isinstance(text,str) or len(text)>16000:
        return {},False
    text=text.strip()
    fragment=text[text.find('{'):text.rfind('}')+1]
    unique=True
    def parse(pairs):
        nonlocal unique
        fields=dict(pairs)
        unique=unique and len(fields)==len(pairs)
        return fields
    try:
        answer=json.loads(fragment,object_pairs_hook=parse)
    except (ValueError,RecursionError,OverflowError):
        return {},False
    if not isinstance(answer,dict):
        return {},False
    return answer,unique and fragment==text and len(text.splitlines())==1


def _metric(name,num,den,what):
    return {'name':name,'score':round(100*num/den),'note':f'{what} {num}/{den}'}


def _satisfies(pos,rule):
    kind,a,b,*rest=rule
    x,y=pos[a],pos[b]
    if kind=='prior': return x<y
    if kind=='gap': return abs(x-y)==rest[0]
    z=pos[rest[0]]
    if kind=='middle': return x<y<z or z<y<x
    if kind=='sum': return x+y+z==rest[1]
    one,two=x<y,z<pos[rest[1]]
    if kind=='xor': return one!=two
    if kind=='iff': return one==two
    if kind=='if': return not one or two
    if kind=='or': return one or two
    raise ValueError(kind)


def _rules(ids,hidden,level,rng):
    """Retain only clues that shrink the remaining search space around a planted solution."""
    target={name:i+1 for i,name in enumerate(hidden)}
    candidates=[dict(zip(ids,positions)) for positions in itertools.permutations(range(1,len(ids)+1))]
    selected=[]
    repertoire=[['gap','prior'],['middle','prior','gap'],['xor','middle','sum','gap'],
                ['if','xor','iff','middle','sum'],['iff','or','if','xor','sum','middle']][level-1]
    for attempt in range(120):
        if len(candidates)==1: break
        style=repertoire[attempt%len(repertoire)] if attempt<2*len(repertoire) else rng.choice(repertoire)
        a,b,c,d=rng.sample(ids,4)
        if style=='prior': rule=(style,a,b)
        elif style=='gap': rule=(style,a,b,abs(target[a]-target[b]))
        elif style=='sum': rule=(style,a,b,c,target[a]+target[b]+target[c])
        elif style=='middle': rule=(style,a,b,c)
        else: rule=(style,a,b,c,d)
        if not _satisfies(target,rule): continue
        left=[candidate for candidate in candidates if _satisfies(candidate,rule)]
        if len(left)<len(candidates):
            selected.append(rule)
            candidates=left
    # Relative order between each neighbouring pair always suffices for uniqueness.
    for a,b in zip(hidden,hidden[1:]):
        if len(candidates)==1: break
        if any(t[a]>t[b] for t in candidates):
            selected.append(('prior',a,b))
            candidates=[t for t in candidates if t[a]<t[b]]
    rng.shuffle(selected)
    return selected


def reasoning(level,rng):
    _check_level(level)
    ids=''.join(sorted(rng.sample('ABCDEFGHJKMNPQRST',3+level)))
    route=''.join(rng.sample(ids,len(ids)))
    rules=_rules(ids,route,level,rng)
    costs=dict(zip(ids,rng.sample(range(11,85),len(ids))))
    peak=rng.randrange(5,21)
    cost=sum((idx+1)*costs[k] for idx,k in enumerate(route))
    cost+=peak*sum(costs[a]>costs[b] for a,b in zip(route,route[1:]))
    readout=route
    steps=[]
    for i in range(2*level-1):
        action=rng.choice(['rotate','reverse','swap'])
        amount=rng.randint(2,len(ids)-1)
        if action=='rotate': readout=readout[amount:]+readout[:amount]
        elif action=='reverse': readout=readout[:amount][::-1]+readout[amount:]
        else:
            amount=rng.randint(1,len(ids)//2)
            letters=list(readout)
            letters[amount-1],letters[-amount]=letters[-amount],letters[amount-1]
            readout=''.join(letters)
        steps.append((action,amount))
    lane,other=rng.sample(['north','south','west','east'],2)
    cutoff=rng.randint(17,39)
    query=rng.sample(ids,level+2)
    rows=[]
    accepted={}
    for name in ids:
        rev=cutoff-rng.randrange(4)
        accepted[name]=rng.randint(1000,9999)
        alternatives=rng.sample([x for x in range(1000,10000) if x!=accepted[name]],5)
        rows.append([name,lane,rev,'ok',accepted[name]])
        for (other_lane,version,flag),val in zip(
                [(lane,rev-2,'ok'),(lane,rev+1,'void'),(other,cutoff,'ok'),
                 (lane,cutoff+1,'ok'),(lane,cutoff,'draft')][:level],alternatives):
            rows.append([name,other_lane,version,flag,val])
    rng.shuffle(rows)
    expected=dict(order=route,cost=cost,readout=readout,catalog=[accepted[k] for k in query],
                  tag='R'+str(rng.randrange(100000,999999)),size=len(ids),head=route[0],tail=route[-1],
                  even=route[1::2],echo=lane,rev=cutoff)
    keys=list(expected)[:[5,6,8,9,11][level-1]]
    rng.shuffle(keys)
    data=dict(ids=ids,rules=rules,steps=steps,costs=costs,peak=peak,query=query,rows=rows,
              lane=lane,cutoff=cutoff,tag=expected['tag'],keys=keys)
    prompt="""独立完成三个任务，不能访问文件、网络或工具。下方 DATA 是唯一题面。
一、将 ids 每个字符恰好用一次，从第 1 位开始排，满足 rules 全部约束，解唯一。
prior A B 表示 A 比 B 靠前。gap A B K 表示两者位置数值之差的绝对值为 K。
middle A B C 表示 B 的位置严格介于 A 和 C 之间，方向不限。sum A B C K 表示三者位置之和为 K。
四字母约束 X A B C D 取 P 为 A 比 B 靠前，Q 为 C 比 D 靠前。
xor 表示恰好一个为真，iff 表示同真同假，if 表示若 P 则 Q，or 表示至少一个为真。
原始排列记为 order。cost 是各字符 costs 值乘其所在位置后求和，每次相邻两项 costs 值沿排列下降时，再额外加 peak。
二、按 steps 顺序在原始排列上依次变换，得 readout。rotate n 把最前 n 项原序移到末尾，reverse n 反转最前 n 项，swap n 对调第 n 和倒数第 n 项。
三、rows 列为字符、渠道、版本、状态、数值。只接受渠道严格等于 lane、版本不超过 cutoff 且状态等于 ok 的行。
对每个字符在符合条件的行中选最高版本，忽略其他渠道、更晚或未生效版本。按 query 原顺序给出数值数组 catalog。
只返回单行 JSON 对象，不写解释、注释或代码框，不使用空白。仅输出 keys 列出的字段，键的顺序与 keys 完全一致且不可重复。
order 和 readout 用原字符无分隔拼接，cost 用十进制 JSON 整数，catalog 为整数数组。tag 原样照抄为字符串。
若 keys 需要，size 为长度整数，head、tail 为 order 首尾单字符，even 为 order 偶数位字符原序拼接，echo 复制 lane，rev 复制 cutoff 整数。"""
    prompt+='\nDATA='+json.dumps(data,separators=(',',':'))
    def grade(text):
        answer,single=_read(text)
        order=answer.get('order')
        read=answer.get('readout')
        if not isinstance(order,str) or len(order)!=len(ids): order=''
        if not isinstance(read,str) or len(read)!=len(ids): read=''
        exact=sum(a==b for a,b in zip(route,order))+sum(a==b for a,b in zip(readout,read))
        n=len(ids)
        arithmetic=type(answer.get('cost')) is int and answer['cost']==cost
        # Every matching position earns a point and the independent cost accounts for one third.
        logic=_metric('逻辑推理',exact+n*arithmetic,3*n,'排列与费用得分')
        catalog=answer.get('catalog')
        if not isinstance(catalog,list) or len(catalog)!=len(query): catalog=[]
        valid=sum(type(a) is int and a==b for a,b in zip(catalog,expected['catalog']))
        anti=_metric('抗干扰',valid,len(query),'版本筛选正确')
        checks=[single,bool(answer) and not re.search(r'\s',text.strip()),list(answer)==keys,
                set(answer)==set(keys),sorted(order)==list(ids),sorted(read)==list(ids),
                type(answer.get('cost')) is int,bool(catalog),bool(catalog) and all(type(v) is int for v in catalog)]
        for k in keys:
            if k in ('order','readout','cost','catalog'): continue
            value=answer.get(k)
            checks.append(type(value) is type(expected[k]))
            if k=='head': value_ok=bool(order) and value==order[0]
            elif k=='tail': value_ok=bool(order) and value==order[-1]
            elif k=='even': value_ok=bool(order) and value==order[1::2]
            else: value_ok=value==expected[k]
            checks.append(value_ok)
        plausible=any(type(answer.get(k)) is type(expected[k]) for k in keys)
        instruction=_metric('指令遵循',sum(checks) if plausible else 0,len(checks),'输出约束满足')
        return [logic,instruction,anti]
    return prompt,None,grade



_ARITH={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
        ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod}
_CMP={ast.Lt:operator.lt,ast.LtE:operator.le,ast.Gt:operator.gt,ast.GtE:operator.ge,
      ast.Eq:operator.eq,ast.NotEq:operator.ne}
_STAGES=('units','packs','base','discount','extra','credit','total')
_VARS=('n','r','v','d')


def _compile(expr, names=_VARS+_STAGES):
    """Translate validated nodes to bounded arithmetic closures. No exec, eval or imports."""
    if not isinstance(expr,str) or len(expr)>480 or '#' in expr or not expr.isascii():
        raise ValueError
    try:
        root=ast.parse(expr.strip(),mode='eval').body
    except (SyntaxError,RecursionError,OverflowError):
        raise ValueError from None
    if sum(1 for x in ast.walk(root))>128: raise ValueError
    def bounded(x):
        if abs(x)>10**12: raise ValueError
        return x
    def translate(node):
        if isinstance(node,ast.Name) and node.id in names:
            return operator.itemgetter(node.id)
        if isinstance(node,ast.Constant) and type(node.value) is int:
            v=bounded(node.value)
            return lambda env:v
        if isinstance(node,ast.UnaryOp) and type(node.op) in (ast.UAdd,ast.USub,ast.Not):
            unary={ast.UAdd:operator.pos,ast.USub:operator.neg,ast.Not:operator.not_}[type(node.op)]
            arg=translate(node.operand)
            return lambda env:unary(arg(env))
        if isinstance(node,ast.BinOp) and type(node.op) in _ARITH:
            left=translate(node.left)
            right=translate(node.right)
            op=_ARITH[type(node.op)]
            return lambda env:bounded(op(left(env),right(env)))
        if (isinstance(node,ast.Call) and isinstance(node.func,ast.Name)
                and node.func.id in ('min','max') and len(node.args)>=2 and not node.keywords):
            args=[translate(a) for a in node.args]
            fn=min if node.func.id=='min' else max
            return lambda env:fn(a(env) for a in args)
        if isinstance(node,ast.Compare):
            if any(type(op) not in _CMP for op in node.ops): raise ValueError
            ops=[_CMP[type(op)] for op in node.ops]
            values=[translate(x) for x in (node.left,*node.comparators)]
            def compare(env):
                v=values[0](env)
                for pred,nxt in zip(ops,values[1:]):
                    w=nxt(env)
                    if not pred(v,w): return False
                    v=w
                return True
            return compare
        if isinstance(node,ast.BoolOp):
            tests=[translate(a) for a in node.values]
            def logic(env):
                for test in tests:
                    val=test(env)
                    if isinstance(node.op,ast.And) and not val: break
                    if isinstance(node.op,ast.Or) and val: break
                return val
            return logic
        if isinstance(node,ast.IfExp):
            cond=translate(node.test)
            yes,no=translate(node.body),translate(node.orelse)
            return lambda env:yes(env) if cond(env) else no(env)
        raise ValueError
    return translate(root)


def _reference(p,n,r,v,d):
    """Independent invoice oracle stages with exact integer semantics."""
    units=max(0,n-r-(p['free'] if v>=p['tier'] else 0))
    whole,rem=divmod(units,p['width'])
    packs=whole+int(bool(rem))
    overflow=max(0,packs-p['quota'])
    base=(packs-overflow)*p['price']+overflow*p['over']
    discount=0 if d>p['limit'] else (base*v*p['pct']+p['bias'])//100
    net=base-discount
    fixed=p['rush'] if d>=p['late'] else 0
    extra=0 if not units else min(p['cap'],(net+p['div']-1)//p['div']+fixed)
    credit=min(net,r*p['unit_credit']) if v==2 and d<p['late'] else 0
    total=max(0,min(p['ceiling'],net+extra-credit))
    return dict(n=n,r=r,v=v,d=d,units=units,packs=packs,base=base,discount=discount,
                extra=extra,credit=credit,total=total)


def _probes(p,rng,level):
    # Deliberately include transitions in each dimension as well as withheld random inputs.
    width=p['width']
    days=[0,p['limit'],p['limit']+1,p['late']-1,p['late'],30]
    vectors=[]
    for v in (0,1,2):
        free=p['free'] if v>=p['tier'] else 0
        for units in (0,1,width-1,width,width+1,p['quota']*width,p['quota']*width+1,
                      (p['quota']+1)*width,p['quota']*width*3,3100):
            for d in days:
                r=rng.choice([0,1,3,6,18])
                vectors.append((free+r+units,r,v,d))
    vectors.extend([(0,0,0,0),(1,1,2,30),(5,5,2,0),(5000,0,2,1),(5000,5000,1,30)])
    for _ in range(level*20):
        n=rng.randint(0,5000)
        vectors.append((n,rng.randint(0,n),rng.randrange(3),rng.randint(0,30)))
    return [_reference(p,*v) for v in dict.fromkeys(vectors)]


def _sources(p):
    """Each stage has one conforming implementation and several plausible mutations."""
    return [
        ['max(0, n-r-({free} if v>={tier} else 0))',
         'max(0, n-({free} if v>={tier} else 0))',
         'max(0, n-r-({free} if v>{tier} else 0))',
         'max(0, n-r-{free})'],
        ['(units+{width}-1)//{width}', 'units//{width}', 'units//{width}+1',
         '(units+{width})//{width}'],
        ['min(packs,{quota})*{price}+max(0,packs-{quota})*{over}',
         'packs*({price} if packs<={quota} else {over})',
         'min(packs,{quota})*{price}+max(0,packs-{quota}-1)*{over}',
         'packs*{price}'],
        ['(base*v*{pct}+{bias})//100 if d<={limit} else 0',
         '(base*v*{pct}+{bias})//100 if d<{limit} else 0',
         '(base*{pct}+{bias})//100 if d<={limit} and v>0 else 0',
         '(base*v*{pct}+{bias})//100'],
        ['min({cap},(base-discount+{div}-1)//{div}+({rush} if d>={late} else 0)) if units else 0',
         'min({cap},(base+{div}-1)//{div}+({rush} if d>={late} else 0)) if units else 0',
         'min({cap},(base-discount)//{div}+({rush} if d>={late} else 0)) if units else 0',
         'min({cap},(base-discount+{div}-1)//{div})+({rush} if d>={late} else 0) if units else 0'],
        ['min(base-discount,r*{unit_credit}) if v==2 and d<{late} else 0',
         'min(base-discount,r*{unit_credit}) if v==2 and d<={late} else 0',
         'min(base-discount,r*{unit_credit}) if v>=1 and d<{late} else 0',
         'min(base-discount,r*{unit_credit}) if v==2 else 0'],
        ['min({ceiling},max(0,base-discount+extra-credit))',
         'min({ceiling},max(0,base-discount-credit))+extra',
         'min({ceiling},max(0,base-discount+extra))',
         'max(0,min({ceiling},base+extra)-credit-discount)']
    ]


def coding(level,rng):
    _check_level(level)
    params=dict(free=rng.randint(3,15),tier=rng.choice((1,2)),
                width=rng.randint(4,12),price=rng.randint(13,31),quota=rng.randint(3,12),
                over=rng.choice((7,11,35,41)),pct=rng.randint(3,21),bias=rng.choice((0,50,99)),
                limit=rng.randint(3,10),late=rng.randint(12,20),cap=rng.randint(56,99),
                rush=rng.randint(7,29),div=rng.randint(6,15),unit_credit=rng.randint(2,14),
                ceiling=rng.randint(430,720))
    metrics=_probes(params,rng,level)
    steps=_STAGES[:level+2]
    stages=[(name,f'module_{k}.py') for name,k in zip(steps,rng.sample(range(1000,10000),len(steps)))]
    defects=set(rng.sample(steps,level))
    files={}
    originals={}
    inputs={}
    for i,((stage,filename),expressions) in enumerate(zip(stages,_sources(params))):
        names=_VARS+steps[:i]
        inputs[stage]=names
        candidates=expressions[1:]
        rng.shuffle(candidates)
        source=expressions[0].format(**params)
        if stage in defects:
            for mut in candidates:
                expr=mut.format(**params)
                fn=_compile(expr,names)
                if any(fn(e)!=e[stage] for e in metrics):
                    source=expr
                    break
            else: raise ValueError("No effective mutation")
        originals[stage]=_compile(source,names)
        files[filename]='def '+stage+'('+', '.join(names)+'):\n    return '+source+'\n'
    files['manifest.json']=json.dumps(dict(stages=stages,params=params,repairs=level),indent=2)
    # Even with a UTF-8 BOM, Windows PowerShell 5.1 can transcode stdout
    # to an OEM code page. Keep everything that travels through it ASCII.
    specs=['units: start with n minus r. Deduct free only when v >= tier. Clamp the result at zero or above.',
           'packs: one pack per width units. Charge a full pack for a partial pack. Zero units need no packs.',
           'base: each of the first quota packs costs price. Each additional pack costs over.',
           'discount: when d <= limit, divide (base*v*pct + bias) by 100 and round down. Otherwise zero.',
           'extra: zero when units is zero. Otherwise divide (base-discount) by div and round up, then add rush if d >= late. Cap the sum at cap.',
           'credit: only if v=2 and d<late, grant r times unit_credit, capped at base-discount. Otherwise zero.',
           'total: clamp base-discount+extra-credit to [0,ceiling] inclusive.']
    files['rules.txt']='\n'.join(specs[:len(steps)])+'\n'
    last=steps[-1]
    def execute(funcs,c):
        current={k:c[k] for k in _VARS}
        for stage in steps:
            val=funcs[stage](current)
            if type(val) is not int:
                raise ValueError
            current[stage]=val
        return current[last]
    def ok(fn,stage,c):
        value=fn(c)
        return type(value) is int and value==c[stage]
    damaged={k:[c for c in metrics if not ok(originals[k],k,c)] for k in defects}
    failing=[c for c in metrics if execute(originals,c)!=c[last]]
    preserved=[c for c in metrics if execute(originals,c)==c[last]]
    # The rows in the public incident report are excluded from end-to-end grading.
    shown=rng.sample(failing,min(2,len(failing)))
    for example in shown:
        failing.remove(example)
    files['incidents.json']=json.dumps([
        {**{k:c[k] for k in _VARS},'actual':execute(originals,c),'expected':c[last]} for c in shown])
    prompt=f"""排查当前目录的微型计费项目，修复 {level} 个有语义错误的 Python 函数。所有文件均为临时只读夹具。
只使用本地只读工具完整阅读 manifest.json、rules.txt、incidents.json 及清单中的 .py 文件。请按原文读取，不添加行号。Windows PowerShell 可用 Get-Content -Encoding UTF8 -Raw。不要写入或运行文件，不访问网络或其他目录。
manifest.json 含 [阶段名, 文件名] 流水线与整数常量值。每个函数均使用原始输入及前序阶段经修复后的值，按清单顺序计算。最终结果是 {last}。
n 为用量 0..5000，r 为退回量 0..n，v 为等级 0..2，d 为天数 0..30，均为整数。rules.txt 是唯一规范。
incidents.json 仅含部分最终结果错误。检查全部阶段，隐藏测试也会对各个函数独立评估。不要提交未出错的文件。
输出一个单行 JSON 对象。键严格使用待修复文件名，值为完整替换 return 右侧的 Python 表达式字符串。不要 return 关键字、代码框或解释。
表达式只能引用该函数形参和整数字面量，清单常量需要代入具体数字。允许 + - * // %、整数比较、and/or/not、条件表达式、min/max（至少两个参数）。
结果须为整数。每条表达式限 480 个 ASCII 字符，最多 128 个 AST 节点，不允许注释，中间数绝对值不超过 10^12。"""
    files_by_name={filename:stage for stage,filename in stages}
    def grade(text):
        def fail(note):
            return [dict(name='编程能力',score=0,note=note)]
        patch,strict=_read(text)
        if not patch or not strict or any(k not in files_by_name for k in patch):
            return fail('补丁格式或文件名无效')
        compiled=originals.copy()
        touched={files_by_name[name] for name in patch}
        try:
            for name,formula in patch.items():
                stage=files_by_name[name]
                compiled[stage]=_compile(formula,inputs[stage])
            # Independent unit testing prevents downstream expressions from masking defects.
            repaired=sum(all(ok(compiled[s],s,c) for c in metrics) for s in defects)
            units=sum(sum(ok(compiled[s],s,c) for c in cases)/len(cases)
                      for s,cases in damaged.items())/len(defects)
            end=sum(execute(compiled,c)==c[last] for c in failing)/len(failing) if failing else units
            regression=sum(execute(compiled,c)==c[last] for c in preserved)/len(preserved) if preserved else units
            general=sum(sum(ok(compiled[s],s,c) for s in touched)/len(touched) for c in metrics)/len(metrics)
        except (ValueError,ArithmeticError,TypeError,RecursionError):
            return fail('表达式不合法或运算失败')
        hits=len(touched & defects)
        if not hits:
            return fail('未定位故障模块')
        precision=hits/len(touched)
        score=round(35*repaired/len(defects)+25*units+20*end+10*regression+10*precision*general)
        if repaired!=len(defects) or len(touched)!=len(defects) or min(general,regression,end)<1:
            score=min(99,score)
        return [dict(name='编程能力',score=score,
                     note=f'修复 {repaired}/{level} · 集成 {end:.0%} · 回归 {regression:.0%}')]
    return prompt,files,grade

