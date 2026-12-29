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
import test_benchmark
from design import STYLE
q=QApplication([])
q.setQuitOnLastWindowClosed(False)
q.setStyle('Fusion')
q.setStyleSheet(STYLE)
errors=[]
sys.excepthook=lambda ty,ex,tb: errors.append(''.join(traceback.format_exception(ty,ex,tb)))
dest=Path('qa-ui')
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
def fixture(exe,model,effort,prompt,files,*args):
    if files: return json.dumps(test_benchmark.solve_records(prompt,files))
    if '表达式' in prompt: return test_benchmark.solve_program(prompt)
    return json.dumps(test_benchmark.solve_puzzle(prompt))
with TemporaryDirectory() as temp:
    w=app.Window(temp,testing=True)
    w.setup_tray()
    if w.tray: assert w.tray.isVisible()
    w.show()
    w.cfg.update(model='gpt-5.4',effort='low',notify=False)
    w.home.draw()
    shot('initial')
    w.pin.click()
    assert w.cfg['pin']
    w.pin.click()
    w.close()
    if w.tray: assert w.isHidden()
    w.show_mini()
    assert w.width()==320
    w.show_full()
    shot('reopen')
    ctx=w.target()
    with patch('app.detail'),patch('app.note',return_value=True),patch('engine.client.ask_cli',side_effect=fixture):
        w.request('bench')
        wait()
        assert w.db.rows[0]['score']==100,w.db.rows[0]
        bench=w.db.rows[0]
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
