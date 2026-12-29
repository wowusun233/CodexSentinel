"""Codex Sentinel for Windows. Background work communicates through a GUI-owned queue."""
import os
import sys
import ctypes
import re
import time
import json
import queue
import sqlite3
import secrets
import threading
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QTimer, QRectF, Qt, QSize
from PySide6.QtGui import QIcon, QAction, QPainter, QColor, QCursor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QSystemTrayIcon,
    QApplication, QMenu, QDialog, QButtonGroup)
import telemetry
import engine
import api_probe
import client
import ledger
import benchmark
from session_view import SessionPicker, context_stats
from pages import History,Settings,ApiDialog,detail,note
from dashboard import Dashboard
from design import *

APPNAME='Codex Sentinel '+APP_VERSION
APPICON=engine.ROOT/'sentinel.ico'
class Window(QWidget):
    def __init__(self,folder,testing=False):
        super().__init__()
        self.testing=testing
        self.db=ledger.Ledger(folder)
        self.cfg=self.db.cfg
        self.bank=engine.Bank(folder)
        self.monitor=telemetry.Monitor(Path(folder)/'sessions' if testing else None)
        self.monitor.select(self.cfg['session_id'])
        self.live={}
        self.auto_target=''
        self.defaults=telemetry.defaults()
        self.provider=client.provider()
        self.events=queue.SimpleQueue()
        self.cancel=threading.Event()
        self.busy=False
        self.ismini=False
        self.closing=False
        self.lastwarn=0
        self.had_issue=False
        self.lastalert=None
        self.flash=''
        self.flash_until=0
        self.modal=False
        self.tab=0
        self.batch=[]
        self.tray=None
        self.invocation=None
        self.last_cfg=0
        self.setWindowTitle(APPNAME+' · 模型哨兵')
        self.setWindowIcon(QIcon(str(APPICON)))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlags(Qt.WindowType.Window|Qt.WindowType.FramelessWindowHint)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,self.cfg['pin'])
        self.setWindowOpacity(self.cfg['opacity']/100)
        root=arrange(QVBoxLayout,self)
        self.deck=QStackedWidget()
        root.addWidget(self.deck)
        root.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)
        self.full=QWidget()
        form=arrange(QVBoxLayout,self.full,(17,9,13,10),9)
        logo=label()
        logo.setPixmap(icon('shield',MINT).pixmap(26,26))
        self.pin=tool('pin','窗口置顶',self.toggle_pin)
        self.pin.setCheckable(True)
        self.pin.setChecked(self.cfg['pin'])
        self.set_pin_icon()
        self.topbar=QWidget()
        header=arrange(QHBoxLayout,self.topbar,(0,0,4,0),5)
        pack(header,logo,label('Codex Sentinel',TEXT,17,True),label(' '+APP_VERSION,MINT,11,True),1,self.pin,
             tool('mini','切换到悬浮条',self.toggle_mini),
             tool('min','最小化',self.showMinimized),tool('close','关闭或收至托盘',self.close))
        self.topbar.mousePressEvent=self.drag
        self.topbar.mouseDoubleClickEvent=lambda e:self.toggle_mini()
        form.addWidget(self.topbar)
        tabs,bar=card(3,3,'tabs',True)
        tabs.setFixedHeight(39)
        self.tabs=[]
        group=QButtonGroup(self)
        for i,(name,art) in enumerate([('总览','pulse'),('历史','history'),('设置','sliders')]):
            b=button(' '+name,lambda j=i:self.switch(j),'tab',32)
            b.setCheckable(True)
            b.setIcon(icon(art))
            b.setIconSize(QSize(16,16))
            group.addButton(b,i)
            bar.addWidget(b,1)
            self.tabs.append(b)
        form.addWidget(tabs)
        self.stack=QStackedWidget()
        self.home=Dashboard(self)
        self.history=History(self)
        self.settings=Settings(self)
        for w in (self.home,self.history,self.settings): self.stack.addWidget(scroll(w))
        form.addWidget(self.stack,1)
        self.save_button=button('保存设置',self.settings.save,'go',36)
        form.addWidget(self.save_button)
        form.addWidget(rule())
        self.foot=label('',MUTED,12)
        self.foot.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.stop_btn=button('暂停',self.footer_action,'link',23)
        self.quota=label('',DIM,11)
        pack(form,row((self.foot,1),self.quota,self.stop_btn,space=5))
        self.deck.addWidget(self.full)
        self.mini=QWidget()
        mini=arrange(QHBoxLayout,self.mini,(12,4,8,4),7)
        self.mdot=label('●',MINT,16)
        self.mtitle=label('',TEXT,13,True)
        self.mval=label('',MINT,13,True)
        pack(mini,self.mdot,(self.mtitle,1),self.mval,tool('expand','展开主面板',self.toggle_mini))
        self.mini.mousePressEvent=self.drag
        self.mini.mouseDoubleClickEvent=lambda e:self.toggle_mini()
        self.deck.addWidget(self.mini)
        self.reschedule()
        self.switch(0)
        self.size_app()
        if not testing: self.setup_tray()
        self.tick()
        self.slow=QTimer(self)
        self.slow.timeout.connect(self.tick)
        self.slow.start(2600)
        self.quick=QTimer(self)
        self.quick.timeout.connect(self.drain)
        self.quick.start(180)
    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(BG))
        p.setPen(stroke('#344252',1.3))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.8,.8,-.8,-.8),15,15)
        p.end()

    def size_app(self):
        screen=self.screen().availableGeometry()
        self.setFixedSize(*( (320,47) if self.ismini else (min(screen.width()-8,496),min(screen.height()-12,798)) ))
        self.keep_visible()
    def keep_visible(self):
        area=self.screen().availableGeometry()
        self.move(max(area.left(), min(self.x(),area.right()-self.width()+1)),max(area.top(),min(self.y(),area.bottom()-self.height()+1)))
    def drag(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.windowHandle().startSystemMove()
    def toggle_mini(self):
        self.ismini=not self.ismini
        self.deck.setCurrentIndex(int(self.ismini))
        self.size_app()
    def set_pin_icon(self):
        self.pin.setIcon(icon('pin',MINT if self.cfg['pin'] else MUTED))
    def toggle_pin(self):
        self.cfg['pin']=self.pin.isChecked()
        self.db.save()
        self.set_pin_icon()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,self.cfg['pin'])
        self.show()
        self.keep_visible()
    def switch(self,i):
        self.tab=i
        self.tabs[i].setChecked(True)
        self.stack.setCurrentIndex(i)
        self.save_button.setVisible(i==2)
        if i==1: self.history.refresh()
        if i==2: self.settings.sync()
        self.stack.currentWidget().verticalScrollBar().setValue(0)
        self.home.draw()
    def setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray=QSystemTrayIcon(self.windowIcon(),self)
        self.tray.setToolTip(APPNAME)
        menu=QMenu(self)
        for name,fn in [('显示主面板',self.show_full),('悬浮条',self.show_mini),('指纹检测',lambda:self.request('finger')),
                        ('能力测试',lambda:self.request('bench')),('工具诊断',lambda:self.request('tools')),
                        ('鹈鹕动画测试',self.studio),('选择监测会话',self.pick_session),('暂停或恢复监测',self.pause),('退出',self.quit)]:
            if name=='退出': menu.addSeparator()
            action=menu.addAction(name)
            action.triggered.connect(lambda _,f=fn:f())
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_open)
        self.tray.messageClicked.connect(self.show_alert)
        self.tray.show()
    def tray_open(self,reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_full()
    def show_alert(self):
        self.show_full()
        if self.lastalert is not None: detail(self,self.lastalert)
    def show_full(self):
        if self.ismini: self.toggle_mini()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.keep_visible()
    def show_mini(self):
        if not self.ismini: self.toggle_mini()
        self.showNormal()
        self.keep_visible()
    def notify(self,title,text,record=None):
        if self.cfg['notify'] and self.tray and not ledger.quiet(self.cfg,datetime.now().hour):
            self.lastalert=record
            self.tray.showMessage(title,text,QSystemTrayIcon.MessageIcon.Information,5500)
    def quit(self):
        if self.busy:
            self.show_full()
            if not note(self,'停止检测并退出？','已发出的请求可能仍占用额度。已完成的检测记录会保留。',True): return
            self.closing=True
            self.cancel.set()
            self.batch.clear()
            self.message('正在等待当前操作结束…')
            return
        self.closing=True
        if self.tray: self.tray.hide()
        self.db.db.close()
        QApplication.quit()
    def closeEvent(self,e):
        if self.closing:
            e.accept()
            return
        e.ignore()
        if self.tray and self.cfg['close_tray']:
            self.hide()
        else:
            self.quit()
    def target(self):
        s=self.cfg
        return dict(model=s['model'] or self.defaults.get('model') or self.auto_target,
                    effort=s['effort'] or self.defaults.get('effort') or '',source='Codex',provider=self.provider)
    def update_target(self):
        self.defaults=telemetry.defaults()
        self.provider=client.provider()
        self.last_cfg=time.monotonic()
        self.home.draw()
    def reschedule(self):
        self.due=time.time()+self.cfg['interval']*60
    def pause(self):
        self.cfg['paused']=not self.cfg['paused']
        self.db.save()
        self.reschedule()
        self.tick()
        self.message('已暂停会话监测和定时任务' if self.cfg['paused'] else '监测已恢复')
    def pick_session(self):
        if not self.isVisible() or self.ismini: self.show_full()
        dialog=SessionPicker(self)
        ok=dialog.exec()
        selected=dialog.selected
        dialog.deleteLater()
        if not ok: return
        self.monitor.select(selected)
        self.cfg['session_id']=selected
        self.db.save()
        self.had_issue=False
        self.tick()
        if not self.busy:
            status='已锁定所选主会话' if selected else '已恢复自动跟随'
            if self.cfg['paused']: status+='  ·  监测已暂停'
            elif not self.cfg['watch']: status+='  ·  请在设置中开启只读监测'
            self.message(status)
    def footer_action(self):
        if self.busy:
            self.batch.clear()
            self.cancel.set()
            self.stop_btn.setEnabled(False)
            self.message('正在取消…')
        else: self.pause()
    def message(self,s,tone=MINT,delay=8):
        self.flash=s
        self.flash_until=time.monotonic()+delay
        self.tone=tone
        self.footer()
    def footer(self):
        cfg=self.cfg
        scheduled=cfg['mode'].startswith('定时')
        self.quota.setText(f"今日 {self.db.used()} / {cfg['limit']} 轮" if not self.busy else '')
        self.stop_btn.setText('取消' if self.busy else ('恢复' if cfg['paused'] else '暂停'))
        if self.busy or time.monotonic()<self.flash_until:
            msg,tone=self.flash,self.tone
        elif cfg['paused']:
            msg,tone='Ⅱ  自动监测已暂停',AMBER
        elif scheduled:
            msg,tone='●  '+cfg['mode']+'   ·   下次 '+datetime.fromtimestamp(self.due).strftime('%H:%M'),MINT
        else:
            msg,tone=('●  '+cfg['mode']+'   ·   '+('会话监测中' if cfg['watch'] else '仅手动检测')),MUTED
        tint(self.foot,tone,12)
        clipped(self.foot,msg, 366 if self.busy else 272)
        mini=self.home
        f,b=mini.fp,mini.bt
        fraction=context_stats(self.live)['fraction']
        suffix=f'  ·  窗 {fraction:.0%}' if fraction is not None else ''
        clipped(self.mtitle,self.target()['model'] or '未配置',90 if suffix else 137)
        self.mval.setText('取样中…' if self.busy else (percent(f['probability']) if f else '—')+'  /  '+(str(b['score'])+' 分' if b else '—')+suffix)
        warning=next((r['status'] for r in (f,b) if r and r['status'] in WARN+CHECK),None)
        tint(self.mdot,color(warning) if warning else (MUTED if cfg['paused'] or not f else color(f['status'])),16)
        self.mini.setToolTip(msg+'   ·   指纹置信度 / 能力得分'+(' · 上下文占用' if suffix else ''))
        if self.tray: self.tray.setToolTip((APPNAME+'   '+msg)[:95])
    def tick(self):
        if self.closing: return
        s=self.cfg
        if s['paused'] or not s['watch']:
            self.live=dict(state='已暂停' if s['paused'] else '未开启')
        else:
            self.live=self.monitor.poll()
            if not s['session_id'] and self.live.get('model'):
                self.auto_target=self.live['model']
        self.home.update_live(self.live)
        if time.monotonic()-self.last_cfg>20:
            self.update_target()
        if not s['paused'] and not self.testing:
            if s['mode']=='智能提醒' and self.live.get('last_at',0) and time.time()-self.live['last_at']<600:
                issue=self.live['repeated_errors']>=2 or self.live['retries']>=3 or self.live['failures']>=3
                if issue and not self.had_issue and time.time()-self.lastwarn>1800:
                    self.lastwarn=time.time()
                    self.notify('建议检查会话','近期会话有多次失败或重试，可检查网络与权限后手动复测。')
                    self.message('发现多次重试或失败，建议检查会话',AMBER,20)
                self.had_issue=issue
            if (not self.busy and s['mode'].startswith('定时') and time.time()>=self.due
                and not QApplication.activeModalWidget()):
                self.reschedule()
                if not ledger.quiet(s,datetime.now().hour):
                    self.request('deep' if s['mode']=='定时深度' else 'finger',automatic=True)
        self.footer()

    def valid_model(self,m,auto=False):
        if re.fullmatch(r'[a-zA-Z0-9][\w.:@/+_-]{0,95}',m) and not m.startswith('sk-'): return True
        if not auto: note(self,'请选择目标模型','在设置里选择模型或手动填写模型 ID。')
        else: self.message('没有可用的目标模型',AMBER)
        return False
    def api(self):
        if self.busy: return self.message('请等待当前任务完成',AMBER)
        d=ApiDialog(self)
        if not d.exec():
            d.key.clear()
            d.deleteLater()
            return
        kind,target,api=d.values()
        d.key.clear()
        d.deleteLater()
        try: api_probe._endpoint(api['url'],api['protocol'])
        except api_probe.ProbeError as exc: return note(self,'无法使用此接口',str(exc))
        self.request(kind,target,api)
    def review(self,r):
        if self.busy: return
        samples=self.db.samples(r['id'])
        if not samples: return note(self,'无法重算','没有保留该轮数字样本。')
        target={k:r[k] for k in ['model','effort','source','provider']}
        self.begin(['review'],target,review=dict(samples=samples,ts=r['ts']))
    def compare(self):
        from views_v2 import choose_efforts
        if self.busy: return
        pair=choose_efforts(self)
        if pair:
            self.request('bench',pair=pair)

    def studio(self,history=False,focus=None,references=False):
        from visual_ui import open_studio
        open_studio(self,history,focus,references)
    def request(self,kind,target=None,api=None,automatic=False,pair=None,artists=None,reference=None):
        if self.busy or self.closing or self.modal: return
        if not automatic and (not self.isVisible() or self.ismini): self.show_full()
        target=target or self.target()
        if not self.valid_model(target['model'],automatic): return
        if not api and not client.find_cli(self.cfg['cli']):
            if automatic: return self.message('未找到 Codex CLI，已跳过',AMBER)
            self.switch(2)
            return note(self,'需要 Codex CLI','请选择已登录的本机 codex.exe，或使用自定义 API 取样。')
        kinds=(['finger']*(api.get('rounds',1) if api else self.cfg['rounds'])) if kind in ('finger','deep') else [kind]
        if kind=='deep': kinds.append('bench')
        if pair: kinds=['bench','bench']
        if artists: kinds=[kind]*len(artists)
        if len(kinds)>self.cfg['limit']-self.db.used():
            if automatic: return self.message('今日剩余轮数不足，计划已跳过',AMBER)
            return note(self,'今日剩余轮数不足','请减少检测轮数，或在设置中更改上限。')
        if not automatic:
            self.modal=True
            from urllib.parse import urlsplit
            host=urlsplit(api['url']).netloc if api else '本机 Codex CLI'
            calls={'tools':'1 次独立 CLI 会话','token':f'最多 {api_probe.MAX_CALLS} 次 API 请求',
                   'bench':('12 次' if pair else ('6 次' if self.cfg['level'] else '6 至 10 次'))+'独立 CLI 会话'}.get(kind)
            calls=calls or f"{len(kinds)*3} 次"+(' API 请求' if api else '独立 CLI 会话')
            eff=' 与 '.join(pair) if pair else target['effort'] or '默认'
            text=f"{target['model']}   /   {eff}\n{host}\n\n将启动 {calls}，计入今日 {len(kinds)} 轮。实际用量按服务商计费或扣减订阅额度。"
            if artists:
                text='\n'.join(f"第{i}组    {a['model']}  /  {a['effort'] or '默认'}" for i,a in enumerate(artists,1))
                text+=f'\n\n使用本机 Codex CLI，启动 {len(artists)} 次独立会话，计入 {len(artists)} 轮，消耗账号额度。作品和来源存入本机历史。'
                if kind=='motion':
                    text+='\n\n每次从独立空目录开始，只发送同一句题面。使用 CLI 登录和内置指令，不加载当前项目和个人配置。完整回复保存在本机。'
                    text+='完成后浏览器打开'+('对照报告。' if len(artists)>1 or reference else '原作 HTML。')
                    if reference:
                        text+=f"\n\n内置参考    {reference['model']} / {reference['effort']}\n仅生成上面一份新作。参考作品只用于本地对比，不会发给模型。"
            if kind=='finger' and not engine.model_key(target['model'],self.bank.models):
                text+='\n\n此模型未收录，只能比较近似候选，无法核实一致性。'
            if kind=='tools': text+='\n\n只读两份临时文件，单独检查工具是否可用，不计入能力基线。'
            if kind=='bench':
                level=self.cfg['level'] or (3 if pair else 0)
                text+='\n\n难度与长文本目标   '+benchmark.profile(level,self.cfg['context_level'])+' token。CLI 自身指令和推理还会产生额外用量。'
                if pair: text+='\n两组使用相同题目，单独保存，不计入预警基线。'
            if not api and kind!='motion': text+='\n\n使用现有 CLI 配置。采样与当前聊天相互独立。'
            ok=note(self,'开始'+ledger.KINDS[kind]+'检测？',text,True)
            self.modal=False
            if not ok: return
        self.begin(kinds,target,api=api,automatic=automatic,pair=pair,artists=artists,reference=reference)

    def maintenance(self,kind):
        if self.busy: return
        self.begin([kind],self.target())

    def begin(self,kinds,target,api=None,automatic=False,review=None,pair=None,artists=None,reference=None):
        self.cancel=threading.Event()
        self.batch=kinds.copy()
        self.total=len(kinds)
        self.pair=pair
        self.artists=artists
        self.drawings=[]
        self.text_only=[]
        self.compare_reference=reference if kinds==['motion'] else None
        self.options=dict(level=self.cfg['level'],context_level=self.cfg['context_level'])
        if pair:
            self.options.update(pair=secrets.token_hex(8),seed=secrets.randbits(64),level=self.cfg['level'] or 3)
        if artists and len(artists)==2:
            self.options['pair']=secrets.token_hex(8)
        self.automatic=automatic
        self.invocation=(target,api,review)
        self.busy=True
        self.quick.setInterval(70)
        self.set_controls(False)
        self.next_job()
    def set_controls(self,on):
        for b in (self.home.start,self.home.ability,self.home.test_tools,self.home.compare,self.home.visual,self.settings,self.save_button): b.setEnabled(on)
        self.stop_btn.setEnabled(True)
    def next_job(self):
        kind=self.batch.pop(0)
        target,api,review=self.invocation
        self.current=kind
        self.index=self.total-len(self.batch)
        if self.pair: target=dict(target,effort=self.pair[self.index-1])
        if self.artists: target=self.artists[self.index-1]
        if kind in ('finger','bench','token','tools','visual','motion'):
            try: self.db.spend()
            except RuntimeError as e:
                return self.finish(str(e),AMBER)
        self.message('正在准备检测…')
        cancel=self.cancel
        exe=client.find_cli(self.cfg['cli']) if not api else ''
        def progress(msg):
            prefix=f'{self.index}/{self.total}  ·  ' if self.total>1 else ''
            self.events.put(('progress',prefix+msg))
        def worker():
            try:
                if kind=='update':
                    progress('正在下载并校验 Dubias 参考库…')
                    self.events.put(('updated',self.bank.update(cancel)))
                elif kind=='check':
                    progress('正在回放 Dubias 公开样本…')
                    self.events.put(('checked',self.bank.check_builtin()))
                else:
                    result=engine.run(kind,target,self.bank,exe,api,cancel,progress,review,self.options)
                    self.events.put(('record',result))
            except client.Stopped:
                self.events.put(('stopped',None))
            except Exception as exc:
                msg=str(exc) if kind=='update' and isinstance(exc,RuntimeError) else '操作未完成，请检查本机配置。'
                self.events.put(('failed',msg))
        threading.Thread(target=worker,daemon=True).start()
    def drain(self):
        if self.closing and not self.busy: return
        if self.busy and self.current=='finger':
            self.home.finger.phase=time.monotonic()*3
            self.home.finger.update()
        while not self.events.empty():
            event,data=self.events.get()
            if event=='progress':
                if not self.cancel.is_set(): self.message(data)
                continue
            delivered=event=='record' and data.get('kind')=='motion' and 'reply' in data
            if (self.cancel.is_set() and not delivered) or event=='stopped':
                return self.finish('已取消，已完成的轮次保留',AMBER)
            if event=='failed':
                self.finish(data,RED)
                if not self.automatic: note(self,'操作失败',data)
                return
            if event=='updated':
                self.settings.sync()
                self.finish(data)
                note(self,'参考库检查完成',data)
                return
            if event=='checked':
                self.finish('离线自检完成')
                note(self,'离线自检完成',f"Dubias {self.bank.version[:10]}  ·  {len(self.bank.models)} 个模型\n有效样本 {data['valid']} / 3\n\n公开样本标签    gpt-5.4\n排名第一    {data['prediction']}\n库内置信度    {percent(data['probability'])}\n\n只使用本地的公开样本，不代表你的在线模型。")
                return
            if self.compare_reference and data['kind']=='motion':
                data['reference_run_id']=self.compare_reference['run_id']
            try:
                r=self.db.add(data)
            except sqlite3.Error as exc:
                reason=f'本地历史写入失败（{exc}）。'
                self.finish(reason,RED)
                if delivered:
                    import source_view
                    source_view.show_source(self,dict(data,error=reason+' 请在关闭前导出原文。'),data['reply'])
                elif not self.closing: note(self,'未能保存记录',reason)
                return
            self.home.draw()
            if self.tab==1: self.history.refresh()
            if self.cancel.is_set(): return self.finish('已取消，已收到的回复已保存',AMBER)
            if r.get('error') and r.get('has_original'):
                self.text_only.append(r)
            elif r.get('error'):
                msg=r['error']
                if self.drawings or self.text_only: msg+='\n第一组已保存，可在「历史作品」中打开。'
                self.finish(msg,RED)
                if self.automatic or not self.isVisible():
                    self.notify('检测未完成',msg,r)
                else: note(self,'检测失败',msg)
                return
            elif r['kind'] in ('visual','motion'): self.drawings.append(r)
            if r['status'] in WARN+CHECK:
                reason='、'.join(r.get('signals',[])) or r.get('note') or '测试项缺少读取证据，本轮未纳入基线。'
                self.notify(r['status'],r['model']+'  ·  '+reason,r)
            if self.batch:
                if self.automatic and (self.cfg['paused'] or ledger.quiet(self.cfg,datetime.now().hour)):
                    return self.finish('后续计划已暂停',AMBER)
                return self.next_job()
            if self.text_only:
                first=self.text_only[0]
                msg=f'已保存 {self.total} 份原文，提取到 {len(self.drawings)} 份 HTML'
                self.finish(msg,AMBER)
                if self.isVisible() and not self.ismini:
                    import source_view
                    summary=first['error']
                    if self.total>1: summary+=f' {msg}。可在「历史作品」中查看各组结果。'
                    source_view.show_source(self,dict(first,error=summary),self.db.original(first['id']))
                else: self.notify('原文已保存',msg,first)
                return
            summary=f"已完成 {self.total} 轮   ·   {r['status']}"
            self.finish(summary,color(r['status']))
            if r['kind'] in ('visual','motion'):
                if self.isVisible() and not self.ismini:
                    from visual_ui import shown,open_original
                    if r['kind']=='motion' and self.total==1 and not self.compare_reference:
                        return open_original(self,r)
                    shown(self,([self.compare_reference] if self.compare_reference else [])+self.drawings)
                else: self.notify('作品已保存','在「历史 → 历史作品」查看 HTML 报告。',r)
                return
            if not self.automatic and self.isVisible() and not self.ismini:
                if r['source']=='API' or self.total>1 or r['kind']=='review': self.switch(1)
                if self.total==1 or self.pair: detail(self,r)
            elif r['status'] not in WARN+CHECK and not self.automatic:
                self.notify('检测完成',summary,r)
            return
    def finish(self,msg,tone=MINT):
        self.busy=False
        self.batch=[]
        self.invocation=None
        self.quick.setInterval(180)
        self.home.finger.phase=None
        self.set_controls(True)
        self.home.draw()
        self.message(msg,tone,14)
        if self.closing: self.quit()

class SingleInstance:
    def __init__(self,test=False):
        dll=ctypes.windll.kernel32
        dll.CreateEventW.restype=ctypes.c_void_p
        name='Local\\CodexSentinel.Window.2.2'
        if test: name+='.'+str(os.getpid())
        self.handle=ctypes.c_void_p(dll.CreateEventW(None,False,False,name))
        self.duplicate=dll.GetLastError()==183
        self.version_handle=ctypes.c_void_p(dll.CreateEventW(None,False,False,name+'.'+APP_VERSION))
        self.old_instance=self.duplicate and dll.GetLastError()!=183
        if self.duplicate: dll.SetEvent(self.handle)
    def watch(self,w):
        self.timer=QTimer(w)
        def poll():
            if ctypes.windll.kernel32.WaitForSingleObject(self.handle,0)==0: w.show_full()
        self.timer.timeout.connect(poll)
        self.timer.start(500)

def offline_test(folder):
    """Smoke-test the packaged Qt window and local bank in a throwaway profile."""
    import tempfile
    folder=Path(folder)
    folder.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=folder,ignore_cleanup_errors=True) as tmp:
        first=SingleInstance(test=True)
        second=SingleInstance(test=True)
        assert not first.duplicate and second.duplicate
        sessions=Path(tmp)/'sessions'
        sessions.mkdir()
        records=[dict(type='session_meta',payload=dict(id='demo-a',thread_name='示例会话 · 离线自检')),
                 dict(type='turn_context',payload=dict(model='gpt-5.4',effort='high')),
                 dict(type='event_msg',payload=dict(type='token_count',info=dict(
                     last_token_usage=dict(total_tokens=103360),model_context_window=258400)))]
        (sessions/'demo.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records),encoding='utf8')
        win=Window(tmp,testing=True)
        assert win.monitor.sessions()[0]['id']=='demo-a'
        win.monitor.select('demo-a')
        for _ in range(4):
            win.tick()
            if win.home.meter.bar.value()==400: break
        assert win.live.get('session_id')=='demo-a' and win.home.meter.bar.value()==400
        win.monitor.select()
        win.tick()
        win.setup_tray()
        if win.tray: assert win.tray.isVisible()
        win.show()
        app=QApplication.instance()
        app.processEvents()
        win.grab().save(str(folder/'overview.png'))
        result=win.bank.check_builtin()
        assert result['valid']==3 and result['prediction']=='gpt-5.4' and result['probability']>.9
        import lmfpd
        assert len(lmfpd.generate_challenges(3))==3
        assert api_probe._bank()['classes']
        import views_v2
        def local_probe(prompt,files,diag):
            if files and 'ticket-1.txt' in files:
                return json.dumps({'proof':[v.strip().split('=')[1] for v in files.values()]})
            return '{}'
        probe=benchmark.run(local_probe,lambda _: None,seed=35,context_level=1)
        assert len(probe['details'])==8 and probe['details'][-1]['score']==100
        assert 6<=probe['actual_calls']<=10 and views_v2.text_score(None)=='—'
        import motion_report,motion_safety,visual_ui
        report=motion_report.sample()
        assert 'PAYLOAD64' not in report and '下载原作' in report and 'frame.srcdoc' in report
        (folder/'offline-demo.html').write_text(report,encoding='utf8')
        # Only the disposable QA database contains the demo. Deliberately omit
        # model samples, credentials and CLI-generated provenance.
        animation=motion_safety.extract((engine.ROOT/'animation-preview'/'index.html').read_text(encoding='utf8'))
        assert motion_safety.detect_animation(animation)
        win.db.add(dict(kind='motion',model='离线演示',source='本机示例',reported='',
              provider='offline',seconds=0,version=motion_report.VERSION,svg=animation,
              effort='',demo=True))
        picker=visual_ui.Studio(win,True,win.db.rows[0])
        assert len(picker.selection())==1 and not picker.items.item(0).icon().isNull()
        assert not picker.svg.isEnabled() and picker.selection()[0]['animated']
        picker.show()
        app.processEvents()
        picker.grab().save(str(folder/'gallery.png'))
        import motion_library
        picker.tabs.setCurrentIndex(picker.ref_index)
        app.processEvents()
        assert picker.ref_list.count()==len(picker.references)==51
        assert len({x['model'] for x in picker.references})==9
        assert all(motion_library.preview(x).is_file() and not picker.ref_icons[i].isNull()
                   for i,x in enumerate(picker.references))
        picker.grab().save(str(folder/'references.png'))
        assert len(win.db.rows)==1 and win.db.used()==0
        assert 'PAYLOAD64' not in motion_library.full_gallery()
        picker.hide()
        from source_view import SourceDialog
        def submission(text,level):
            return win.db.add(dict(kind='motion',model='离线演示',effort=level,source='本机示例',
                    provider='offline',seconds=0,version=motion_report.VERSION,reply=text,
                    run_id='sentinel-fixture-'+secrets.token_hex(16),initial_entries=0,artifact_source='reply'))
        doc=('<!doctype html>\r\n<html lang="zh"><meta charset="utf-8">\r\n'
             '<body onload="draw()">\r\n<svg viewBox="0 0 120 120"></svg>\r\n'
             '<script>\r\nfunction draw(){\r\n  const svg = document.querySelector("svg");\r\n'
             '  svg.innerHTML = "<circle cx=\'60\' cy=\'60\' r=\'48\'/>";\r\n'
             '  svg.animate([{opacity:0},{opacity:1}], {duration:900, iterations:Infinity});\r\n'
             '}\r\n</script>\r\n</body></html>')
        raw='这是一份 HTML。\r\n'+chr(96)*3+'html\r\n'+doc+'\r\n'+chr(96)*3
        saved=submission(raw,'low')
        assert win.db.original(saved['id'])==raw and win.db.artwork(saved['id'])==doc
        assert motion_report.save_original(tmp,doc,saved).read_bytes()==doc.encode('utf8')
        missed=submission('只返回了说明文字。','ultra')
        assert missed['status']=='仅存原文' and win.db.original(missed['id'])=='只返回了说明文字。'
        archive=visual_ui.Studio(win,True,saved)
        archive.show()
        app.processEvents()
        assert archive.original.isVisible() and archive.source.isVisible()
        archive.grab().save(str(folder/'originals.png'))
        viewer=SourceDialog(archive,saved,win.db.original(saved['id']))
        viewer.show()
        app.processEvents()
        viewer.grab().save(str(folder/'source.png'))
        viewer.hide()
        archive.hide()
        row=dict(kind='finger',model='gpt-5.4',effort='low',source='Codex',provider='offline',seconds=0,**result)
        entry=win.db.add(row)
        assert entry['status']=='指纹匹配' and len(win.db.samples(entry['id']))==3
        win.switch(1)
        app.processEvents()
        win.grab().save(str(folder/'history.png'))
        win.switch(2)
        app.processEvents()
        win.grab().save(str(folder/'settings.png'))
        win.toggle_mini()
        app.processEvents()
        win.grab().save(str(folder/'mini.png'))
        win.toggle_mini()
        assert win.size().width()>320 and win.db.used()==0
        if win.tray:
            win.close()
            assert win.isHidden()
            win.show_full()
            assert win.isVisible()
            win.tray.hide()
        win.hide()
        win.db.db.close()
        (folder/'smoke.json').write_text(json.dumps(dict(models=len(win.bank.models),version=win.bank.version,
            prediction=result['prediction'],confidence=result['probability'],tray=QSystemTrayIcon.isSystemTrayAvailable(),
            cli=bool(client.find_cli()),single_instance=second.duplicate,quota=0,
            dimensions=len(probe['details']),adaptive_calls=probe['actual_calls'],
            context_percent=win.home.meter.bar.value()/10,motion_demo=picker.items.count(),
            original_html=True,original_text=True,
            references=picker.ref_list.count(),reference_models=picker.ref_model.count()-1),indent=2),encoding='utf8')
    return 0

def main():
    qa=len(sys.argv)==3 and sys.argv[1]=='--self-test'
    app=QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APPNAME)
    app.setWindowIcon(QIcon(str(APPICON)))
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    if qa: return offline_test(sys.argv[2])
    instance=SingleInstance()
    if instance.duplicate:
        if instance.old_instance and '--tray' not in sys.argv:
            note(None,'请先退出正在运行的旧版本',f'请右击托盘中的 Codex Sentinel 图标，选择「退出」，再启动 {APP_VERSION}。新版与旧版共用历史和设置。')
        return 0
    folder=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local')/'CodexSentinel'
    window=Window(folder)
    instance.watch(window)
    area=app.primaryScreen().availableGeometry()
    window.move(area.right()-window.width()-25,area.top()+max(5,(area.height()-window.height())//2))
    if not window.tray or '--tray' not in sys.argv: window.show()
    return app.exec()

if __name__=='__main__':
    sys.exit(main())

