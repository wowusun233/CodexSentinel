from design import *
from pages import live_detail,detail,measure
from PySide6.QtWidgets import QProgressBar
from ledger import CHECK,WARN

class Dashboard(QWidget):
    def __init__(self,app):
        super().__init__()
        self.app=app
        v=arrange(QVBoxLayout,self,(0,0,4,1),9)
        intro,k=card((17,11,15,13),8)
        self.target=label('',TEXT,19,True)
        self.status=label('',MINT,12,True)
        self.sub=label('',MUTED,12)
        self.guess=label('',TEXT,16,True)
        self.percent=label('',MINT,23,True)
        self.finger=Fingerprint()
        self.link=button('查看详情',self.finger_detail,'link',24)
        self.start=tagged(' 指纹检测',lambda:app.request('finger'),'go','scan')
        self.ability=tagged(' 能力测试',lambda:app.request('bench'),'','pulse')
        self.remarks=label('',DIM,12)
        self.evidence=label('',MUTED,12)
        upper=col(row(self.status,1,self.link),self.guess,row(self.percent,self.evidence,1),self.remarks,space=3)
        pack(k,row(label('目标',MUTED,12),self.target,1,self.sub),rule(),
             row(self.finger,upper,space=17),
             row((self.start,1),(self.ability,1),space=10))
        v.addWidget(intro)
        ratings,k=card((16,9,16,12),8)
        self.score=label('—',VIOLET,17,True)
        self.base=label('',MUTED,12)
        self.openbench=button('明细',self.bench_detail,'link',23)
        self.metrics=[]
        grid=arrange(QGridLayout,space=7)
        grid.setHorizontalSpacing(20)
        for i,name in enumerate(('逻辑推理','指令遵循','编程能力','长上下文','工具调用','任务完成度')):
            bar=QProgressBar()
            bar.setFixedHeight(5)
            bar.setTextVisible(False)
            bar.setValue(0)
            bar.setStyleSheet('QProgressBar::chunk {background:#b3a3fc;border-radius:2px;}')
            num=label('—',MUTED,12,True,RIGHT)
            num.setFixedWidth(27)
            title=label(name,MUTED,12)
            title.setFixedWidth(62)
            self.metrics.append((num,bar))
            grid.addLayout(row(title,(bar,1),num,space=4),i//2,i%2)
        pack(k,row(label('能力评测',TEXT,14,True),self.score,1,self.base,self.openbench),grid)
        v.addWidget(ratings)
        info,k=card((16,9,16,11),6)
        self.live_status=label('',DIM,12)
        self.live_title=label('',MUTED,12)
        self.live_values=[]
        stats=arrange(QGridLayout,space=8)
        for i,name in enumerate(('首 Token','回合耗时','失败 / 重试','压缩次数','输入 Token','输出 Token','推理 Token','工具失败')):
            value=label('—',TEXT,14,True)
            self.live_values.append(value)
            stats.addLayout(col(label(name,DIM,11),value,space=1),i//4,i%4)
            stats.setColumnStretch(i%4,1)
        pack(k,row(label('会话监测',TEXT,14,True),self.live_status,1,button('详情  ›',lambda:live_detail(app),'link',24)),
             self.live_title,rule(),stats)
        v.addWidget(info)
        self.diagnosis=label('',MUTED,12,False,wrap=True)
        self.diagnosis.setContentsMargins(3,0,1,0)
        v.addWidget(self.diagnosis)
        v.addStretch()
        self.fp=self.bt=None

    def finger_detail(self):
        if self.fp: detail(self.app,self.fp)

    def bench_detail(self):
        if self.bt: detail(self.app,self.bt)

    def draw(self):
        app=self.app
        target=app.target()
        def recent(kind):
            return next((r for r in app.db.rows if r['kind']==kind and not r.get('error')
                        and all(target[k]==r.get(k) for k in target)),None)
        self.fp=f=recent('finger')
        self.bt=b=recent('bench')
        clipped(self.target,target['model'] or '请在设置中选择模型',224)
        self.sub.setText('Codex   /   '+(target['effort'] or '默认').upper())
        self.link.setVisible(bool(f))
        self.openbench.setVisible(bool(b))
        status=f['status'] if f else '尚未取样'
        accent=color(status) if f else MINT
        self.finger.accent=accent
        self.finger.update()
        tint(self.status,accent,12,True).setText('●  '+status)
        if f:
            clipped(self.guess,f.get('prediction') or '没有有效候选',236)
            tint(self.percent,accent,22,True).setText(percent(f['probability']))
            self.evidence.setText('库内置信度')
            self.remarks.setText(f"{f['valid']} / 3 份有效   ·   "+when(f['ts']))
        else:
            self.guess.setText('模型指纹')
            tint(self.percent,MUTED,12).setText('由 Dubias 在本机比对')
            self.evidence.setText('')
            self.remarks.setText(f"{len(app.bank.models)} 个参考模型   ·   每轮 3 份样本")
        self.score.setText(f"{b['score']} / 100" if b else '—')
        if b:
            self.base.setText(f"基线 {b['base']:g}  ·  {b['delta']:+g}" if b.get('base') is not None else '积累基线中')
        else:
            self.base.setText('等待首次测试')
        for i,(num,bar) in enumerate(self.metrics):
            score=b['details'][i]['score'] if b else None
            num.setText(str(score) if b else '—')
            bar.setValue(score or 0)
        bad=f and status in WARN+CHECK
        low=b and b['status'] in WARN+CHECK
        if f and f['version']!=app.bank.version:
            msg='指纹库已更新。可在历史记录中选择原始样本，用新库离线重算。'
        elif bad and low:
            msg='指纹与能力同时出现波动。请核对模型配置，并在相同条件下复测。'
        elif low:
            msg=b['status']+'。建议检查工具权限与推理强度，再进行一次独立测试。'
        elif bad:
            msg='指纹需要复核。请用相同设置换题复测，结合能力测试判读。'
        elif f and (not f['reliable'] or not f['known']):
            msg=f['note']
        elif f and b:
            msg='指纹与预期相符。能力'+b['status']+'。抽样不能证明其他对话的模型身份。'
        elif f:
            msg='指纹与预期相符。运行能力测试可分别核对代码表现与指令遵循情况。'
        else:
            msg='会话监测不消耗额度。主动检测会在独立临时目录取样，不修改项目。'
        tint(self.diagnosis,AMBER if bad or low else MUTED,12).setText(msg)
    def update_live(self,d):
        self.live_status.setText('·  '+(d.get('state') or '已暂停'))
        current=d.get('model') or '等待模型信息'
        desc=current+'  /  '+(d.get('effort') or '默认')+'    ·    '+when(d.get('last_at'))
        if '片段' in d.get('scope',''): desc+='    ·    部分记录'
        clipped(self.live_title,desc,391)
        seen=d.get('last_at')
        vals=[measure(d.get('ttft')),measure(d.get('duration')),
              str(d.get('failures',0))+' / '+str(d.get('retries',0)),str(d.get('compactions',0)),
              *[number(d.get(k)) for k in ('input_tokens','output_tokens','reasoning_tokens')],
              f"{d.get('tool_errors',0)} / {d.get('tools_checked',0)}"]
        for l,val in zip(self.live_values,vals):
            l.setText(val if seen else '—')
        self.live_status.setToolTip(d.get('scope',''))
