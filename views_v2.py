"""Scorecards, per-step audit trail and controlled comparisons."""
from design import *
from PySide6.QtWidgets import (QStackedWidget,QButtonGroup,QFileDialog)
from ledger import nowstr
from benchmark import CONTEXT
from pages import measure, note, effort_box

def choose_efforts(app):
    dlg=QDialog(app)
    dlg.setWindowTitle('同题对照')
    dlg.setFixedWidth(418)
    s=app.cfg
    left=effort_box('low')
    right=effort_box(app.target()['effort'] if app.target()['effort'] not in ('','low') else 'high')
    for control in (left,right): control.removeItem(0)
    left.setCurrentText('low')
    right.setCurrentText(app.target()['effort'] if app.target()['effort'] not in ('','low') else 'high')
    # No 'default' here, both values should be explicit.
    start=button('核对用量',dlg.accept,'go')
    def update():
        start.setEnabled(left.currentText()!=right.currentText())
    for control in (left,right):
        control.currentIndexChanged.connect(update)
    update()
    pack(arrange(QVBoxLayout,dlg,21,13),label('推理强度对照',TEXT,18,True),
         label(app.target()['model']+f"   ·   固定 L{s['level'] or 3}   ·   约 {CONTEXT[s['context_level']-1]}K",MINT,13,True,wrap=True),
         row((col(label('第一组',MUTED,12),left)),(col(label('第二组',MUTED,12),right))),
         label('两组共用推理题、微型项目、长文本与修订任务。每组的工具验证值独立生成。选择当前模型支持的两种强度。',MUTED,13,wrap=True),
         label('共 12 次独立会话，占 2 轮。结果单列，用于检查题目能否区分不同强度。',AMBER,12,wrap=True),
         row(1,button('取消',dlg.reject),start))
    if dlg.exec()==QDialog.DialogCode.Accepted:
        return (left.currentText(),right.currentText())

def text_score(s):
    return '—' if s is None else str(s)

def short_name(name,n=205):
    w=label('',TEXT,15,True)
    clipped(w,name,n)
    return w

def _section(name):
    w=QWidget()
    v=arrange(QVBoxLayout,w,(0,1,7,5),10)
    return name,scroll(w),v

def _summary(r):
    name,area,v=_section('分项')
    status=r['status']
    if r['kind']=='tools':
        unit=r['details'][0]
        wrap,k=card()
        pack(k,label('文件读取诊断',TEXT,16,True),label(text_score(unit['score'])+(' / 100' if unit['score'] is not None else '  未计分'),MINT if unit['score']==100 else AMBER,24,True),
             label(unit['note'],TEXT,13,wrap=True),rule(),label('此检查不计入能力基线。文件中的随机值每轮更新，未确认可读时不会把失败归为模型退步。',MUTED,12,wrap=True))
        v.addWidget(wrap)
        _add_call(v,r['calls'][0])
        v.addStretch()
        return name,area
    wrap,k=card(13,7)
    val=f"{r['score']} / 100" if r['valid_dims']==8 else f"{r['score']} 参考分"
    pack(k,row(label(val,VIOLET,22,True),1,label(status,color(status),14,True)))
    if r['valid_dims']<8:
        desc=f"有效 {r['valid_dims']}/8 项。缺失项不按 0 分处理，按有效权重折算。这轮不进入日常基线。"
    elif r.get('pair'):
        desc='相同题目、两种推理强度。对照轮单独保留，不纳入常规基线。'
    elif 'base' in r:
        desc=f"参考 {r['baseline_n']} 轮   ·   基线 {r['base']:g}   ·   变化 {r['delta']:+g}   ·   总分预警线 −{r['threshold']:g}"
        if r.get('signals'):
            desc+='\n本轮越线  '+'、'.join(r['signals'])
        if r.get('confirmed'): desc+='\n连续两轮  '+'、'.join(r['confirmed'])
    else:
        desc=f"已积累 {min(r.get('baseline_n',0)+1,3)}/3 轮。第四轮开始和同一配置的历史成绩比较。"
    pack(k,label(desc,MUTED,12,wrap=True))
    v.addWidget(wrap)
    box,g=card(13,8)
    for dim in r['details']:
        score=dim['score']
        name0=dim['name']
        tone=RED if name0 in r.get('confirmed',[]) else (AMBER if score is None or name0 in r.get('signals',[]) else TEXT)
        change=f"{dim['delta']:+g}" if 'delta' in dim else ''
        title=label(name0,tone,13,True)
        title.setFixedWidth(85)
        result=label(text_score(score),tone,14,True,RIGHT)
        result.setFixedWidth(35)
        dx=label(change,tone if tone!=TEXT else DIM,12,False,RIGHT)
        dx.setFixedWidth(35)
        middle='  →  '.join(f"L{s['level']}  {s['score']}" for s in dim.get('trials',[])) or dim['note']
        info=label(middle,MUTED,11,wrap=True)
        info.setMinimumWidth(0)
        pack(g,row(title,(info,1),result,dx,space=5))
    pack(v,box,label('中间为原始成绩或判分依据，右侧为分项得分及较基线的变化。各级明细见「题目」页。',DIM,12,wrap=True),1)
    return name,area

def _trials(r):
    name,area,v=_section('题目')
    for dim in r['details']:
        box,k=card(12,6)
        meta=f"权重 {dim['weight']}%"
        if 'base' in dim: meta+=f"   ·  基线 {dim['base']:g}   ·  预警线 −{dim['threshold']:g}"
        pack(k,row(label(dim['name'],TEXT,13,True),1,label(meta,DIM,11)))
        if dim.get('trials'):
            for t in dim['trials']:
                pack(k,row(label(f"L{t['level']}",VIOLET,12,True),(label(t['note'],MUTED,12,wrap=True),1),label(str(t['score']),TEXT,13,True)))
        if not dim.get('trials') or dim['score'] is None:
            pack(k,label(dim['note'],MUTED,12,wrap=True))
        v.addWidget(box)
    v.addStretch()
    return name,area

def _add_call(v,c):
    box,k=card(12,6)
    pack(k,row(label(c['title'],TEXT,13,True),1,label(measure(c.get('duration')),MINT,12)),
         label('输入 '+number(c.get('input_tokens'))+'    输出 '+number(c.get('output_tokens'))+'    其中推理 '+number(c.get('reasoning_tokens')),MUTED,12,wrap=True))
    if c.get('tool_calls') or c['title'].startswith(('独立工具','编程能力')):
        pack(k,label(f"调用 {c.get('tool_calls',0)}    成功 {c.get('tool_success',0)}    失败 {c.get('tool_failed',0)}",MUTED,12))
        if c.get('read_verified'): pack(k,label('工具输出包含全部测试文件内容',MINT,12))
        elif c.get('reason'): pack(k,label(c['reason'],AMBER,12,wrap=True))
    v.addWidget(box)

def _trace(r):
    name,area,v=_section('用量与工具')
    pack(v,label('各次会话的用量来自 CLI。未返回的字段显示为横线。累计输入可能包含缓存和多次工具往返。',DIM,12,wrap=True),
          label('合计   '+number(r['input_tokens'])+' 输入    '+number(r['output_tokens'])+' 输出    '+number(r['reasoning_tokens'])+' 推理',TEXT,13,True,wrap=True))
    for c in r['calls']: _add_call(v,c)
    v.addStretch()
    return name,area

def _rules():
    name,area,v=_section('规则')
    for title,desc in [
      ('自适应与固定难度','推理、编程分别从 L3 起测。85 分及以上升级，55 分及以下降级。连续同方向最多两级。达到中间区间或方向改变即停止。固定模式只考选定的一级。'),
      ('为何不是直接取平均','自适应推理和编程的 L3 占 80 分，L4、L5 各最多加 10 分。较容易的追测用于定位薄弱点，不额外加分。指令和抗干扰遇到加难题时，L3 占 65%，高阶平均占 35%，其他情况只看起始题。'),
      ('测量范围','编程检查只读多文件项目的修复方案和隐藏用例。连续任务把初稿及首轮数据带到第二次请求，不测会话记忆。长文本按近似长度生成，实际分词可能不同。'),
      ('如何判定下降','同模型、提供方、强度、题库、难度与文本长度下，选最近 3 至 7 轮完整、未越线的常规记录。分项和总分分别取中位数。波动阈值取约 4.45 倍绝对中位差，总分限制在 8 至 16 分，单项限制在 18 至 35 分。'),
      ('连续两轮复核','同一项或总分连续两轮越线才发持续下降提醒。越线成绩不参与更新基线。耗时、Token 和指纹不直接加减分。测试用于监测相对表现，阈值属于经验规则。')]:
        pack(v,label(title,TEXT,14,True),label(desc,MUTED,12,wrap=True))
    v.addStretch()
    return name,area

def _pair(app,r):
    name,area,v=_section('对照')
    rows=[t for t in reversed(app.db.rows) if t.get('pair')==r['pair'] and not t.get('error')]
    if len(rows)<2:
        pack(v,label('另一组未完成，请在历史里查看状态。',AMBER,13,wrap=True),1)
        return name,area
    a,b=rows[:2]
    box,k=card(14,9)
    def add(name,x,y,hue=TEXT):
        one=label(str(x),hue,13,True,RIGHT)
        two=label(str(y),hue,13,True,RIGHT)
        one.setFixedWidth(100)
        two.setFixedWidth(100)
        k.addLayout(row(label(name,MUTED),1,one,two))
    add('推理强度',a['effort'],b['effort'],MINT)
    add('综合分',a['score'],b['score'],VIOLET)
    k.addWidget(rule())
    for x,y in zip(a['details'],b['details']): add(x['name'],text_score(x['score']),text_score(y['score']))
    k.addWidget(rule())
    add('用时',measure(a['seconds']),measure(b['seconds']))
    for field,title in [('input_tokens','输入'),('output_tokens','输出'),('reasoning_tokens','推理 Token')]:
        add(title,number(a[field]),number(b[field]))
    if min(a['valid_dims'],b['valid_dims'])<8 or a['path_mode']!=b['path_mode']:
        hint='两组的工具状态或项目读取条件不完整，不宜直接比较总分。'
    else:
        hint=f"第二组较第一组 {b['score']-a['score']:+g} 分。单次对照不能证明强度差异稳定，建议结合分项和多组结果判断。"
    pack(v,box,label(hint,MUTED,12,wrap=True),1)
    return name,area

def show_report(app,r):
    d=QDialog(app)
    d.setWindowTitle('Codex Sentinel 2  ·  '+('工具诊断' if r['kind']=='tools' else '能力报告'))
    screen=app.screen().availableGeometry()
    d.setFixedSize(min(screen.width()-20,475),min(screen.height()-60,636 if r['kind']=='bench' else 484))
    body=arrange(QVBoxLayout,d,16,10)
    pages=[]
    if r.get('pair'): pages.append(_pair(app,r))
    pages.append(_summary(r))
    if r['kind']=='bench': pages.extend([_trials(r),_trace(r),_rules()])
    pack(body,row(short_name(r['model']),label(r['effort'] or '默认',MUTED,12),1,label(r.get('profile','只读测试'),MINT,12,True)),
         label(f"{nowstr(r['ts'])}    ·    {r['actual_calls']} 次会话    ·    {measure(r['seconds'])}    ·    "+r.get('path_mode','临时目录'),MUTED,12,wrap=True))
    stack=QStackedWidget()
    group=QButtonGroup(d)
    frame,tabs=card(3,2,'tabs',True)
    for index,(name,widget) in enumerate(pages):
        stack.addWidget(widget)
        btn=button(name,lambda i=index:stack.setCurrentIndex(i),'tab',29)
        btn.setCheckable(True)
        group.addButton(btn,index)
        if not index: btn.setChecked(True)
        tabs.addWidget(btn)
    if len(pages)>1: body.addWidget(frame)
    body.addWidget(stack,1)
    def save():
        path,_=QFileDialog.getSaveFileName(d,'保存当前视图','Sentinel-v2.png','PNG 图片 (*.png)')
        if path and not d.grab().save(path,'PNG'): note(d,'保存失败','请检查目标文件是否可写。')
    pack(body,row(button('保存当前视图',save),1,button('完成',d.accept,'go')))
    d.exec()
