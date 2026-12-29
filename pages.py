import time
import json
import os
import sys
import winreg
from datetime import datetime
from functools import partial
from PySide6.QtCore import QUrl,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox,QLineEdit,QSpinBox,QFileDialog,QMessageBox,QPlainTextEdit,
    QFormLayout,QSizePolicy,QTabWidget,QButtonGroup)
from design import *
from ledger import nowstr,KINDS,export_rows
import engine
import client
import telemetry
import benchmark
from session_view import ContextMeter,session_title,context_stats,exact

EFFORTS=['默认','none','minimal','low','medium','high','xhigh','max','ultra','persistent']
def effort_box(current):
    w=combo(EFFORTS)
    if current and current not in EFFORTS: w.addItem(current)
    w.setCurrentText(current or '默认')
    w.setMinimumWidth(90)
    return w
def effort(w):
    return w.currentText() if w.currentIndex()!=0 else ''
def model_box(bank,selected,auto=False):
    names=sorted(bank.models,key=lambda n:(not n.startswith('gpt'),n))
    w=combo((['跟随 Codex 配置'] if auto else [])+names)
    w.setEditable(True)
    w.lineEdit().setMaxLength(96)
    w.setCurrentText(selected or ('跟随 Codex 配置' if auto else ''))
    w.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    return w
def checkbox(s,checked):
    c=QCheckBox(s)
    c.setChecked(checked)
    return c
def spin(a,b,v):
    s=QSpinBox()
    s.setRange(a,b)
    s.setValue(v)
    return s
def field(title,control):
    lbl=label(title,MUTED,12)
    lbl.setFixedWidth(82)
    return row(lbl,(control,1))
def wipe(layout):
    while layout.count():
        it=layout.takeAt(0)
        if it.widget(): it.widget().deleteLater()
        elif it.layout(): wipe(it.layout())

def note(owner,title,details,confirm=False):
    d=QDialog(owner)
    d.setWindowTitle('Codex Sentinel')
    d.setFixedWidth(386)
    layout=arrange(QVBoxLayout,d,21,16)
    desc=label(details,MUTED,13,False,wrap=True)
    desc.setFixedWidth(342)
    pack(layout,label(title,TEXT,17,True,wrap=True),desc,
         row(1,button('取消',d.reject) if confirm else None,button('确认' if confirm else '知道了',d.accept,'go')))
    return d.exec()==QDialog.DialogCode.Accepted

def measure(v):
    if v is None: return '—'
    if v>=60: return f'{int(v)//60} 分 {int(v)%60} 秒'
    return f'{v:.1f} 秒'
def live_detail(app):
    d=QDialog(app)
    d.setWindowTitle('会话监测 · 实时详情')
    screen=app.screen().availableGeometry()
    d.setFixedSize(min(444,screen.width()-12),min(673,screen.height()-65))
    body=QWidget()
    box=arrange(QVBoxLayout,body,(0,1,9,3),7)
    title=label('',TEXT,16,True)
    desc=label('',MUTED,12,wrap=True)
    identity=label('',DIM,11)
    identity.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    meter=ContextMeter()
    usage=label('',MUTED,12,wrap=True)
    source=label('',DIM,11,wrap=True)
    panel,inside=card(13,8)
    pack(inside,meter,usage,source)
    pack(box,title,identity,desc,panel,label('会话统计',TEXT,14,True))
    fields={}
    for k,key in [('会话模型','model'),('推理强度','effort'),('已完成回合','turns'),('最近回合耗时','duration'),
                  ('最近回合首 Token','ttft'),('输入 Token','input_tokens'),('其中缓存命中','cache_tokens'),
                  ('输出 Token','output_tokens'),('其中推理 Token','reasoning_tokens'),('上下文压缩','compactions'),
                  ('请求失败 / 重试','failures'),('工具失败 / 可判定调用','tool_errors'),('重复失败','repeated_errors')]:
        text=label('',TEXT,13,True,RIGHT)
        fields[key]=text
        box.addLayout(row(label(k,MUTED),1,text))
    pack(box,rule(),label('输入、输出和推理 Token 是会话累计值。日志可能有延迟，仅读到片段时，回合、压缩和失败次数可能偏少。',DIM,12,wrap=True),1)
    pack(arrange(QVBoxLayout,d,17,8),(scroll(body),1),row(1,button('关闭',d.accept)))
    def refresh():
        info=app.live
        clipped(title,session_title(info),361)
        identity.setText('ID   '+(info.get('session_id') or '—'))
        locked='锁定' if app.cfg['session_id'] else '自动跟随'
        stamp=nowstr(info['last_at']) if info.get('last_at') else '暂无记录'
        desc.setText('  ·  '.join(filter(None,[locked,info.get('project'),info.get('scope') or info.get('state')]))+'\n最近写入  '+stamp)
        meter.refresh(info)
        x=context_stats(info)
        usage.setText(f"已用约 {exact(x['used'])}   /   窗口 {exact(x['limit'])} token     余量约 {exact(x['remaining'])}")
        source.setText(info.get('context_source') or '等待上下文用量记录')
        for key,text in fields.items():
            v=info.get(key)
            if v is None or not info.get('last_at'): val='—'
            elif key in ('duration','ttft'): val=measure(v)
            elif key in ('failures','tool_errors'):
                val=f'{v} / {info.get("retries" if key=="failures" else "tools_checked",0)}'
                if key=='tool_errors' and info.get('tools_checked'): val+=f"  ({v/info['tools_checked']:.0%})"
            else: val=f'{v:,}' if isinstance(v,int) else str(v or '—')
            clipped(text,val,200)
    refresh()
    timer=QTimer(d)
    timer.timeout.connect(refresh)
    timer.start(1500)
    d.exec()
    timer.stop()
    d.deleteLater()

class ApiDialog(QDialog):
    def __init__(self,app):
        super().__init__(app)
        self.setWindowTitle('自定义 API 检测')
        self.setFixedWidth(425)
        v=arrange(QVBoxLayout,self,21,11)
        self.url=QLineEdit()
        self.url.setPlaceholderText('https://api.example.com/v1')
        self.key=QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText('仅用于本次检测，不写入磁盘')
        self.model=model_box(app.bank,app.target()['model'])
        self.eff=effort_box('')
        self.protocol=combo(['Responses','Chat Completions'])
        self.kind=combo(['数字指纹 · 每轮 3 次请求','分词器 · 最多 22 次请求'])
        self.rounds=combo(['1 轮','3 轮','5 轮','10 轮'])
        self.kind.currentIndexChanged.connect(lambda i:self.rounds.setEnabled(i==0))
        pack(v,label('独立 API 取样',TEXT,18,True),
             label('请只使用你信任的服务。密钥和测试题会直接发往下方地址。支持非流式 JSON，HTTP 仅限本机回环。',MUTED,12,wrap=True),
             field('接口地址',self.url),field('API Key',self.key),field('协议',self.protocol),
             field('目标模型',self.model),field('推理强度',self.eff),field('检测项目',self.kind),field('指纹轮数',self.rounds),
             label('API 结果单独保存在历史记录中。分词器一致只能辅助识别模型家族。',DIM,12,wrap=True),
             row(1,button('取消',self.reject),button('检查并继续',self.accept,'go')))
    def values(self):
        api=dict(url=self.url.text().strip(),key=self.key.text().strip(),rounds=int(self.rounds.currentText().split()[0]),protocol=['responses','chat_completions'][self.protocol.currentIndex()])
        target=engine.context(self.model.currentText().strip(),effort(self.eff),api)
        return ['finger','token'][self.kind.currentIndex()],target,api

def detail(app,r):
    if r['kind']=='motion' and r.get('error') and (r.get('has_original') or r.get('artifact_source')=='reply'):
        import source_view
        return source_view.show_source(app,r,app.db.original(r['id']))
    if r['kind'] in ('visual','motion') and not r.get('error'):
        return app.studio(True,r)
    if r.get('version')==benchmark.VERSION and r.get('kind') in ('bench','tools') and not r.get('error'):
        from views_v2 import show_report
        return show_report(app,r)
    d=QDialog(app)
    d.setWindowTitle('检测报告')
    d.setFixedWidth(440)
    box=arrange(QVBoxLayout,d,18,10)
    title=label('',TEXT,17,True)
    clipped(title,r['model'],242)
    pack(box,row(title,1,label(r['status'],color(r['status']),14,True)),
         label(f"{nowstr(r['ts'])}   ·   {r['source']} / {r['provider']}   ·   {r['effort'] or '默认'}",MUTED,12,wrap=True),
         label(f"{KINDS[r['kind']]}   ·   版本 {r['version']}   ·   耗时 {r['seconds']} 秒",DIM,12,wrap=True),rule())
    if r.get('error'):
        box.addWidget(label(r['error'],RED,13,wrap=True))
    elif r['kind']=='bench':
        base=r.get('base')
        pack(box,label('旧版评测，仅保留历史，不参与 2.0 基线。',AMBER,12),row(label(f"{r['score']} / 100",VIOLET,21,True),1,
                     label(f"基线 {base:g}   {r['delta']:+g} 分" if base is not None else '积累 3 轮后可比较',MUTED,12)))
        for line in r['details']:
            pack(box,row(label(line['name']),1,label(line['note'],MUTED,12),label(str(line['score']),VIOLET,14,True)))
        box.addWidget(label('基线取同配置下最近 3 至 5 轮的中位数。连续两轮低于基线至少 15 分才预警。工具项也受本机权限影响。',MUTED,12,wrap=True))
    elif r['kind']=='token':
        pack(box,label(r.get('tokenizer') or '未识别',MINT,16,True),label(f"已尝试 {r.get('count',0)} 次请求",MUTED))
    else:
        pack(box,row(label('候选模型',MUTED,12),1,label('库内置信度',MUTED,12)))
        for i,t in enumerate(r['top']):
            name=label('',MINT if i==0 else TEXT,14,i==0)
            clipped(name,f"{i+1}   {t['model']}",280)
            pack(box,row(name,1,label(percent(t['probability']),MINT if i==0 else MUTED,14,True)))
        pack(box,rule(),label(f"有效样本 {r['valid']}/3   ·   数字个数  "+' / '.join(map(str,r['counts'])),MUTED,12),
             label('接口返回的模型名   '+(r.get('reported') or '未提供'),MUTED,12,wrap=True))
        if 'original' in r: pack(box,label('原始采样   '+nowstr(r['original']),MUTED,12))
    if r.get('note'): box.addWidget(label(r['note'],TEXT,13,wrap=True))
    if r['kind'] in ('finger','review'):
        box.addWidget(label('独立样本只反映本次请求的统计特征。置信度以模型已收录为前提，无法证明当前对话实际使用的模型。',DIM,12,wrap=True))
    def review():
        d.accept()
        app.review(r)
    def capture():
        path,_=QFileDialog.getSaveFileName(d,'保存当前报告','Sentinel-report.png','PNG 图片 (*.png)')
        if path and not d.grab().save(path,'PNG'): note(d,'保存失败','请检查路径或文件权限。')
    pack(box,row(button('保存图片',capture),button('离线重算',review) if r.get('stored') else None,1,button('完成',d.accept,'go')))
    d.exec()

class History(QWidget):
    def __init__(self,app):
        super().__init__()
        self.app=app
        self.period=combo(['24 小时','7 天','30 天'])
        self.period.setCurrentIndex(1)
        self.period.setFixedWidth(99)
        self.filter=combo(['全部配置'])
        self.filter.setMinimumWidth(116)
        self.filter.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.filter.setMinimumWidth(140)
        self.chart=Trend()
        self.total=label('',MUTED,12,wrap=True)
        self.hint=label('',MUTED,12,wrap=True)
        self.items=arrange(QVBoxLayout,space=6)
        self.export=button('导出记录',self.save,'link',28)
        self.more=button('查看更多',self.extend)
        self.count=20
        panel,v=card(13,6)
        pack(v,row(label('●  指纹置信度',MINT,12),label('●  能力得分',VIOLET,12),1,label('单位  % / 分',DIM,11)),
             self.chart,label('下方色块按本地小时汇总待复测与告警次数，颜色越亮次数越多。',DIM,11,wrap=True),rule(),self.total)
        pack(arrange(QVBoxLayout,self,(0,0,4,10),12),row((self.filter,1),self.period),panel,
             self.hint,row(label('检测记录',TEXT,15,True),1,button('参考模型',lambda:app.studio(references=True),'link',28),button('历史作品',lambda:app.studio(True),'link',28),self.export),self.items,self.more,1)
        self.period.currentIndexChanged.connect(self.draw)
        self.filter.currentIndexChanged.connect(self.draw)
        self.filtered=[]
    @staticmethod
    def key(r):
        return f"{r['model']} · {r['effort'] or '默认'} · {r['source']} / {r['provider']}"
    def refresh(self):
        current=self.filter.currentText()
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItems(['全部配置']+sorted({self.key(r) for r in self.app.db.rows}))
        self.filter.setCurrentText(current)
        self.filter.blockSignals(False)
        self.count=20
        self.draw()
    def extend(self):
        self.count+=20
        self.draw()
    def draw(self):
        hours=[24,168,720][self.period.currentIndex()]
        since=time.time()-hours*3600
        self.filtered=items=[r for r in self.app.db.rows if r['ts']>=since and (self.filter.currentIndex()==0 or self.key(r)==self.filter.currentText())]
        graph=[r for r in items if not r.get('error') and (r['kind']=='finger' or
               (r['kind']=='bench' and r['version']==benchmark.VERSION and not r.get('pair') and r.get('valid_dims')==8))]
        self.chart.load(graph,hours)
        tests=[r for r in graph if r['kind']=='finger' and r.get('known') and r.get('reliable')]
        scores=[r['score'] for r in graph if r['kind']=='bench']
        self.total.setText('可判定指纹匹配   '+(f"{sum(int(r['agrees']) for r in tests)} / {len(tests)}" if tests else '—')+
            '     ·     能力均分   '+(f'{sum(scores)/len(scores):.1f}' if scores else '—')+f"     ·     告警   {sum(r['status'] in WARN for r in items)}")
        self.hint.setText('曲线仅含指纹与完整的 2.0 常规测试。点击记录查看各级得分和工具诊断。' if items else '运行指纹或能力检测后，这里会显示每一轮的结果。')
        self.more.setVisible(len(items)>self.count)
        self.export.setEnabled(bool(items))
        wipe(self.items)
        for r in items[:self.count]:
            w,v=card((13,10,10,10),3)
            nm=label('',TEXT,13,True)
            clipped(nm,r['model']+'  ·  '+(r['effort'] or '默认'),202)
            stat=r['status']
            val=r.get('prediction') or r.get('tokenizer') or ''
            if r['kind']=='visual': val='鹈鹕骑自行车'
            if r['kind']=='motion' and r.get('error') and r.get('has_original'): val='查看原文'
            if r['kind']=='motion' and not r.get('error'):
                val='动画 HTML' if r.get('animated') else '无明显动画'
                if r.get('imported'): val+='  ·  导入'
            if 'score' in r: val=f"{r['score']} 分"
            if r['kind']=='bench': val+='  ·  '+r.get('profile','旧版')
            if r.get('probability') is not None: val+='  '+percent(r['probability'])
            line=label('',MUTED,11)
            clipped(line,nowstr(r['ts'])[5:16]+'  ·  '+r['source']+'  ·  '+KINDS[r['kind']]+'    '+val,343)
            pack(v,row(nm,1,label(stat,color(stat),12,True)),line)
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            w.mouseReleaseEvent=lambda e,rr=r: detail(self.app,rr)
            self.items.addWidget(w)
    def save(self):
        name,fmt=QFileDialog.getSaveFileName(self,'导出已筛选记录','Sentinel-'+datetime.now().strftime('%Y%m%d'),'JSON (*.json);;CSV (*.csv);;PNG 趋势图 (*.png)')
        if not name: return
        try:
            if name.lower().endswith('.png'):
                if not self.chart.parentWidget().grab().save(name,'PNG'): raise OSError()
            else: export_rows(self.filtered,name)
        except OSError: note(self,'导出失败','请检查文件路径、权限和占用情况。')

RUN_KEY=r"Software\Microsoft\Windows\CurrentVersion\Run"
def autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as k:
            return winreg.QueryValueEx(k,'CodexSentinel2.2')[0]
    except OSError: return ''
def set_start(value):
    if not getattr(sys,'frozen',False): return
    existing=autostart()
    if bool(existing)==value and (not value or sys.executable in existing): return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,RUN_KEY,0,winreg.KEY_SET_VALUE) as k:
        if value: winreg.SetValueEx(k,'CodexSentinel2.2',0,winreg.REG_SZ,f'"{sys.executable}" --tray')
        elif existing: winreg.DeleteValue(k,'CodexSentinel2.2')

class Settings(QWidget):
    def __init__(self,app):
        super().__init__()
        self.app=app
        self.cfg=s=app.db.cfg
        form=arrange(QVBoxLayout,self,(0,0,5,10),12)
        self.model=model_box(app.bank,s['model'],True)
        self.effort=effort_box(s['effort'])
        self.rounds=combo(['1 轮','3 轮','5 轮','10 轮'])
        self.rounds.setCurrentText(f"{s['rounds']} 轮")
        self.cli=QLineEdit(s['cli'])
        self.cli.setPlaceholderText('自动查找 codex.exe')
        self.cliLabel=label('',MUTED,12,wrap=True)
        self.bankLabel=label('',DIM,12,wrap=True)
        a,v=card()
        pack(v,row(label('检测配置',TEXT,15,True),1,button('自定义 API',app.api,'link',27)),
            field('目标模型',self.model),field('推理强度',self.effort),field('指纹轮数',self.rounds),
            row(self.cli,button('浏览',self.browse)),self.cliLabel,
            label('默认使用本机 CLI 的配置与登录。指纹每轮取样 3 次，工具诊断单独启动 1 次会话。',DIM,12,wrap=True))
        self.level=combo(['自适应 · L3 起步','L1 · 入门','L2 · 基础','L3 · 进阶','L4 · 困难','L5 · 挑战'])
        self.level.setCurrentIndex(s['level'])
        self.context_level=combo([f'约 {n}K token' for n in benchmark.CONTEXT])
        self.context_level.setCurrentIndex(s['context_level']-1)
        tests,v=card()
        self.cost=label('',AMBER,12,wrap=True)
        def show_cost():
            c=self.context_level.currentIndex()+1
            n='6 至 10' if self.level.currentIndex()==0 else '6'
            self.cost.setText(f"每轮 {n} 次 CLI 会话。"+('长文本消耗较大，请先确认可用窗口和余量。' if c>=3 else '长文本仅为估算，额外输入与推理另计。'))
        self.level.currentIndexChanged.connect(show_cost)
        self.context_level.currentIndexChanged.connect(show_cost)
        show_cost()
        pack(v,label('能力评测  2.0',TEXT,15,True),field('试题难度',self.level),field('长文本目标',self.context_level),
             self.cost,label('自适应分别调整推理与编程难度。达到 85 分升一级，55 分及以下降一级，最多追加两级。切换难度或长文本长度会使用独立基线。',MUTED,12,wrap=True))
        b,v=card()
        self.mode=combo(['节省模式','智能提醒','定时指纹','定时深度'])
        self.mode.setCurrentText(s['mode'])
        self.interval=combo(['30 分钟','1 小时','3 小时','6 小时','12 小时','24 小时'])
        self.interval.setCurrentIndex([30,60,180,360,720,1440].index(s['interval']))
        self.limit=spin(1,200,s['limit'])
        self.quiet=checkbox('免打扰',s['quiet'])
        self.start=spin(0,23,s['start_hour'])
        self.end=spin(0,23,s['end_hour'])
        self.modehint=label('',MUTED,12,wrap=True)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self.mode_changed()
        self.notify=checkbox('桌面通知',s['notify'])
        self.watch=checkbox('只读会话监测',s['watch'])
        pack(v,label('自动监测与额度',TEXT,15,True),field('检测方式',self.mode),self.modehint,
            field('定时间隔',self.interval),field('每日轮数上限',self.limit),
            label('每天零点重置。强度对照占 2 轮，其余每项 1 轮，失败或取消也计入当轮。',DIM,12,wrap=True),
            row(self.quiet,1,self.start,label('时 至',MUTED),self.end,label('时',MUTED)),
            label('免打扰期间暂停计划任务与弹窗。起止相同表示全天。',DIM,12,wrap=True),row(self.notify,1,self.watch))
        c,v=card()
        self.tray=checkbox('关闭到托盘',s['close_tray'])
        self.boot=checkbox('开机自启',bool(autostart()))
        self.boot.setEnabled(bool(getattr(sys,'frozen',False)))
        self.opacity=spin(70,100,s['opacity'])
        self.opacity.setSuffix('%')
        self.samples=checkbox('保留数字样本，允许离线重算',s['samples'])
        pack(v,label('窗口与数据',TEXT,15,True),row(self.tray,1,self.boot),field('窗口不透明度',self.opacity),self.samples,
             label('历史保存在本机。不会记录日常对话、项目文件内容或 API 密钥。关闭保留选项只影响新检测。',DIM,12,wrap=True),
             row(button('数据目录',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(app.db.folder)))),
                 button('第三方许可',self.licenses),1))
        e,v=card()
        pack(v,label('Dubias 参考库',TEXT,15,True),self.bankLabel,
             row(button('离线自检',lambda:app.maintenance('check')),button('检查更新',lambda:app.maintenance('update')),
                 1,button('判读说明',lambda:QDesktopServices.openUrl(QUrl('https://lm.ikale.io/docs/results/')),'link',30)),
             label('离线自检只使用公开样本，不计入历史。检查更新会联系 Dubias 数据源，下载并在本机验证新版参考库。',DIM,12,wrap=True))
        pack(form,a,tests,b,c,e,1)
        self._wheel_box=None
        for box in self.findChildren(QSpinBox)+self.findChildren(QComboBox):
            box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            box.installEventFilter(self)
            # Clicks in the text area go to the embedded editor first.
            if box.lineEdit() is not None:
                box.lineEdit().installEventFilter(self)
        self.sync()

    def eventFilter(self,widget,event):
        box=widget.parentWidget() if isinstance(widget,QLineEdit) else widget
        kind=event.type()
        if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            self._wheel_box=box
        elif kind==QEvent.Type.Wheel and (box is not self._wheel_box or not box.hasFocus()):
            # Let Qt propagate to the scroll area, including high-resolution wheels.
            event.ignore()
            return True
        elif kind==QEvent.Type.FocusOut and box is self._wheel_box:
            # Opening the list transfers focus twice, once to the popup and once to its view.
            if not (isinstance(box,QComboBox) and box.view().isVisible()):
                self._wheel_box=None
        elif kind==QEvent.Type.Hide and box is self._wheel_box:
            self._wheel_box=None
        return super().eventFilter(widget,event)

    def mousePressEvent(self,event):
        # A click on a label or blank card normally leaves keyboard focus unchanged.
        if self._wheel_box is not None:
            self._wheel_box.clearFocus()
            self._wheel_box=None
        super().mousePressEvent(event)

    def mode_changed(self):
        i=self.mode.currentIndex()
        self.interval.setEnabled(i>=2)
        self.modehint.setText(['仅手动检测。被动监测不启动模型请求。','发现连续失败或重试时提醒你复测，不自动使用额度。',
            '程序运行时按间隔自动执行所选轮数的指纹检测。','程序运行时按间隔自动执行指纹检测，再进行一轮八项能力测试。'][i])
    def sync(self):
        path=client.find_cli(self.cfg['cli'])
        self.cliLabel.setText('已找到 Codex CLI  ·  '+self.app.target()['model'] if path else '未找到 CLI，请指定 codex.exe。')
        self.cliLabel.setToolTip(path)
        self.bankLabel.setText(f"版本 {self.app.bank.version[:10]}    ·    {len(self.app.bank.models)} 个模型    ·    SDK 0.4.0")
    def browse(self):
        file,_=QFileDialog.getOpenFileName(self,'选择本机 Codex CLI','','Codex (codex.exe)')
        if file: self.cli.setText(file)
    def licenses(self):
        d=QDialog(self)
        d.setWindowTitle('开源软件许可')
        d.resize(490,470)
        base=engine.ROOT/'licenses'
        files=sorted(x for x in base.rglob('*') if x.is_file())+[engine.ROOT/'LICENSE-Dubias.txt']
        sel=combo([f.name for f in files])
        view=QPlainTextEdit()
        view.setReadOnly(True)
        sel.currentIndexChanged.connect(lambda i:view.setPlainText(files[i].read_text(encoding='utf8',errors='replace')))
        idx=sel.findText('NOTICE.txt')
        sel.setCurrentIndex(-1 if idx!=0 else len(files)-1)
        sel.setCurrentIndex(max(idx,0))
        pack(arrange(QVBoxLayout,d,16),sel,view,button('关闭',d.accept))
        d.exec()
    def save(self):
        app=self.app
        if app.busy: return note(app,'任务正在运行','请等待任务完成后再修改检测配置。')
        model=self.model.currentText().strip()
        if model=='跟随 Codex 配置': model=''
        if model and not app.valid_model(model): return
        cli=self.cli.text().strip().strip('"')
        if cli and (not client.find_cli(cli) or os.path.basename(cli).lower()!='codex.exe'):
            return note(app,'路径无效','请选择本机的 codex.exe 文件。')
        mode=self.mode.currentText()
        n=int(self.rounds.currentText().split()[0])
        if self.mode.currentIndex()>=2:
            total=n+int(mode=='定时深度')
            if total>self.limit.value(): return note(app,'轮数超出上限','请调高每日上限，或减少指纹轮数。')
            calls=3*n+((6 if self.level.currentIndex() else 10) if mode=='定时深度' else 0)
            extra=(' 每轮还包含约 '+str(benchmark.CONTEXT[self.context_level.currentIndex()])+'K token 的长文本题。' if mode=='定时深度' else '')
            if not note(app,'启用定时取样',f'在程序运行期间，每隔 {self.interval.currentText()} 将自动启动最多 {calls} 次 Codex 测试会话，使用你的额度。首次执行在一个间隔后。'+extra,True): return
        try: set_start(self.boot.isChecked())
        except OSError: return note(app,'无法更改开机启动','请检查系统权限。')
        self.cfg.update(model=model,effort=effort(self.effort),rounds=n,cli=cli,mode=mode,level=self.level.currentIndex(),context_level=self.context_level.currentIndex()+1,
            interval=[30,60,180,360,720,1440][self.interval.currentIndex()],limit=self.limit.value(),
            quiet=self.quiet.isChecked(),start_hour=self.start.value(),end_hour=self.end.value(),notify=self.notify.isChecked(),
            watch=self.watch.isChecked(),close_tray=self.tray.isChecked(),opacity=self.opacity.value(),samples=self.samples.isChecked())
        app.db.save()
        app.setWindowOpacity(self.cfg['opacity']/100)
        app.reschedule()
        app.update_target()
        self.sync()
        app.tick()
        app.switch(0)
        app.message('设置已保存')
