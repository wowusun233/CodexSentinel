"""Opt-in UI regression. Run on the development machine only. No account requests."""
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
from threading import Event
import time
import traceback
import sys
import json
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QDialog
import app
import pages
import engine
import client
from test_v2 import fake_cli as fixture
from design import STYLE
q=QApplication([])
q.setQuitOnLastWindowClosed(False)
q.setStyle('Fusion')
q.setStyleSheet(STYLE)
errors=[]
def record_error(ty,ex,tb):
    errors.append(''.join(traceback.format_exception(ty,ex,tb)))
    sys.__excepthook__(ty,ex,tb)
sys.excepthook=record_error
dest=Path('qa-ui-v2')
dest.mkdir(exist_ok=True)
def shot(name):
    q.processEvents()
    w.grab().save(str(dest/(name+'.png')))
    print(name,w.stack.currentWidget().verticalScrollBar().maximum())
def dialog(name):
    def close():
        d=q.activeModalWidget()
        d.grab().save(str(dest/(name+'.png')))
        d.reject()
    QTimer.singleShot(150,close)
def wait():
    limit=time.monotonic()+10
    while w.busy and time.monotonic()<limit:
        q.processEvents()
        time.sleep(.04)
    assert not w.busy,errors
with TemporaryDirectory() as temp:
    sessions=Path(temp)/'sessions'
    sessions.mkdir()
    for n,title in enumerate(['排查工具调用零分问题','整理测试结果','排程边界用例','升级模型监测插件']):
        rows=[
            dict(type='session_meta',payload=dict(id='demo-session-00'+str(n),thread_name=title,cwd='C:/Projects/Sentinel')),
            dict(type='turn_context',payload=dict(model='gpt-5.4',effort='high')),
            dict(type='event_msg',payload=dict(type='token_count',info=dict(
                last_token_usage=dict(total_tokens=206720-n*33000),model_context_window=258400,
                total_token_usage=dict(input_tokens=3200012,output_tokens=125612,reasoning_output_tokens=15325))))]
        (sessions/f'test-{n}.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf8')
    w=app.Window(temp,testing=True)
    w.setup_tray()
    if w.tray: assert w.tray.isVisible()
    w.show()
    w.cfg.update(model='gpt-5.4',effort='low',notify=False)
    w.home.draw()
    assert len(w.home.metrics)==8
    assert w.settings.level.currentIndex()==0
    shot('initial')
    def pick():
        d=q.activeModalWidget()
        if not d: return
        if d.timer.isActive():
            QTimer.singleShot(60,pick)
            return
        d.grab().save(str(dest/'sessions.png'))
        d.search.setText('工具调用')
        if d.items.count()==1: d.lock.click()
        else: d.reject()
    QTimer.singleShot(100,pick)
    w.home.choose.click()
    assert w.cfg['session_id']=='demo-session-000',w.cfg['session_id']
    w.tick()
    assert w.home.meter.bar.value()==800
    assert '80%' in w.home.meter.usage.text()
    assert '工具调用' in w.home.live_title.text()
    shot('locked')
    QTimer.singleShot(100,lambda:q.activeModalWidget().follow.click())
    w.pick_session()
    assert w.cfg['session_id']==''
    w.pin.click()
    assert w.cfg['pin']
    w.pin.click()
    w.close()
    if w.tray: assert w.isHidden()
    w.show_mini()
    assert w.width()==320
    shot('mini')
    w.show_full()
    shot('reopen')
    ctx=w.target()
    with patch('app.detail'),patch('app.note',return_value=True),patch('engine.client.ask_cli',side_effect=fixture):
        w.request('bench')
        wait()
        assert w.db.rows[0]['score']==100,w.db.rows[0]
        bench=w.db.rows[0]
        assert len(bench['details'])==8 and bench['actual_calls']==10
        answers=json.loads((engine.ROOT/'bank/check.json').read_bytes())
        with patch('engine.client.ask_cli',side_effect=[a['text'] for a in answers]):
            w.request('finger')
            wait()
            finger=w.db.rows[0]
            assert finger['status']=='指纹匹配'
            w.review(finger)
            wait()
            assert w.db.rows[0]['kind']=='review'
            assert w.db.used()==2
        w.switch(0)
        shot('result')
        with patch('engine.client.ask_cli',side_effect=lambda *args:time.sleep(.2)):
            w.request('finger')
            w.footer_action()
            wait()
        assert len(w.db.rows)==3 and w.db.used()==3
        w.request('tools')
        wait()
        tools=w.db.rows[0]
        assert tools['status']=='工具正常'
        w.begin(['bench','bench'],ctx,pair=('low','high'))
        wait()
        left,right=w.db.rows[1],w.db.rows[0]
        assert left['pair']==right['pair'] and left['score']==right['score']==100
        assert left['effort']=='low' and right['effort']=='high'
        assert w.home.bt['id']==bench['id']
        w.pause()
        assert w.cfg['paused']
        w.pause()
        assert not w.cfg['paused']
        w.switch(1)
        shot('list')
    dialog('finger')
    pages.detail(w,finger)
    dialog('bench')
    pages.detail(w,bench)
    dialog('tools')
    pages.detail(w,tools)
    dialog('pair')
    pages.detail(w,right)
    dialog('paired_question')
    w.compare()
    dialog('live')
    pages.live_detail(w)
    dialog('api')
    w.api()
    dialog('quota')
    with patch('engine.client.ask_cli',side_effect=fixture):
        w.request('bench')
    assert not w.busy
    if w.tray: w.tray.hide()
    w.hide()
    w.db.db.close()
    assert not errors,errors
    print('PASS')
