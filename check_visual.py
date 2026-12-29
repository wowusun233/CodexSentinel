"""Off-line Qt gallery QA exercises the real callbacks and DB without model requests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import base64,json,re
import time,sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QDialog
import app,visual_ui,pelican,ledger,motion_report
from design import STYLE

def payload(html):
    text=re.search('<meta id="payload" content="([^"]+)">',html)[1]
    return json.loads(base64.b64decode(text))

def main():
    q=QApplication([])
    q.setStyle('Fusion')
    q.setStyleSheet(STYLE)
    q.setQuitOnLastWindowClosed(False)
    out=Path(sys.argv[1] if len(sys.argv)>1 else 'qa/visual')
    out.mkdir(exist_ok=True,parents=True)
    errors=[]
    def fail(ty,exc,tb):
        errors.append(exc)
        sys.__excepthook__(ty,exc,tb)
    sys.excepthook=fail
    with TemporaryDirectory() as home:
        w=app.Window(home,testing=True)
        w.cfg.update(model='gpt-6.3-astra',effort='ultra',notify=False)
        w.home.draw()
        w.show()
        q.processEvents()
        w.grab().save(str(out/'home.png'))
        used=[]
        def response(exe,m,eff,prompt,cancel,on_model,diag):
            assert prompt=='创建一个 HTML，内容是: SVG 绘制一个鹈鹕骑自行车的 2D 动画。'
            used.append((m,eff))
            diag.update(input_tokens=1221,output_tokens=4706,reasoning_tokens=1538,
                        reported_effort=eff,run_id='sentinel-fixture-'+uuid4().hex,
                        initial_entries=0,artifact_source='reply')
            on_model('offline-response')
            return ('<html><body><svg><circle r="5"><animate attributeName="r" dur="2s" '
                    f'values="5;{len(used)+5};5"/></circle></svg></body></html>')
        def wait():
            limit=time.monotonic()+16
            while w.busy and time.monotonic()<limit:
                q.processEvents()
                time.sleep(.03)
            assert not errors and not w.busy
        def choose():
            d=q.activeModalWidget()
            d.grab().save(str(out/'new.png'))
            d.start.click()
        def dismiss():
            d=q.activeModalWidget()
            if isinstance(d,QDialog): d.reject()
        with patch('app.note',return_value=True),patch('app.client.find_cli',return_value='mock-only'),patch(
             'engine.client.ask_cli',side_effect=AssertionError('Called legacy client')),patch(
             'motion_cli.generate',side_effect=response),patch('subprocess.Popen',side_effect=AssertionError('Live CLI forbidden')),patch(
             'visual_ui.QDesktopServices.openUrl',return_value=True) as browser:
            QTimer.singleShot(200,choose)
            QTimer.singleShot(5000,dismiss)
            w.home.visual.click()
            wait()
            assert used==[('gpt-6.3-astra','low'),('gpt-6.3-astra','ultra')],used
            assert len(w.db.rows)==w.db.used()==2 and browser.call_count==1
            assert len(set(t['run_id'] for t in w.db.rows))==2
            assert all(t['kind']=='motion' and t['reported']=='offline-response' and
                       t['reported_effort']==t['effort'] and t['animated'] and 'svg' not in t for t in w.db.rows)
            f=Path(browser.call_args.args[0].toLocalFile())
            assert f.exists()
            pair=f.read_text(encoding='utf8')
            assert '下载原作' in pair and len(payload(pair)['works'])==2
            assert '<circle r="5"><animate' not in pair
            d=visual_ui.Studio(w,True,w.db.rows[0])
            d.show()
            q.processEvents()
            assert len(d.selection())==2
            d.grab().save(str(out/'history.png'))
            assert not d.svg.isEnabled() and not d.items.item(0).icon().isNull()
            d.search.setText('ultra')
            assert d.items.count()==1
            d.items.item(0).setSelected(True)
            assert not d.svg.isEnabled() and len(d.selection())==1
            d.open.click()
            single=Path(browser.call_args.args[0].toLocalFile())
            assert len(payload(single.read_text(encoding='utf8'))['works'])==1
            exported=Path(home)/'export.html'
            with patch('visual_ui.QFileDialog.getSaveFileName',return_value=(str(exported),'HTML')):
                d.export.click()
                assert exported.is_file() and '下载原作' in exported.read_text(encoding='utf8')
            d.hide()
            assert w.db.used()==2
            incoming=Path(home)/'test-gallery.html'
            base=w.db.rows[0]
            entries=[dict(base,model=f'demo-{i}',effort='medium',run_id='sentinel-fixture-'+uuid4().hex,
                          svg=w.db.artwork(base['id'])) for i in range(3)]
            incoming.write_text(motion_report.render(entries,library=True),encoding='utf8')
            with patch('visual_ui.QFileDialog.getOpenFileName',return_value=(str(incoming),'HTML')):
                d.import_html()
                d.import_html()
            assert d.items.count()==5 and w.db.used()==2
            d.items.item(0).setSelected(True)
            d.items.item(4).setSelected(True)
            assert len(d.selection())==2
            d.open.click()
            assert browser.call_count==3
            static=dict(base,version=pelican.VERSION,kind='visual',model='legacy-svg',
                        svg=(pelican.ROOT/'demo/pelican-a.svg').read_text(encoding='utf8'))
            incoming.write_text(pelican.render([static]),encoding='utf8')
            with patch('visual_ui.QFileDialog.getOpenFileName',return_value=(str(incoming),'HTML')):
                d.import_html()
            assert d.items.count()==6
            d.items.item(0).setSelected(True)
            assert d.svg.isEnabled() and d.open.isEnabled()
            d.items.item(1).setSelected(True)
            assert not d.svg.isEnabled() and not d.open.isEnabled() and not d.export.isEnabled()
            d.items.item(1).setSelected(False)
            d.open.click()
            older=Path(browser.call_args.args[0].toLocalFile())
            assert payload(older.read_text(encoding='utf8'))['prompt']==pelican.PROMPT
            d.mode.setCurrentIndex(1)
            d.prepare()
            assert len(d.targets)==1 and d.targets[0]['effort']=='ultra'
            w.switch(1)
            q.processEvents()
            w.grab().save(str(out/'list.png'))
            w.db.db.close()
            w.hide()
            after=ledger.Ledger(home)
            assert after.artwork(after.rows[0]['id']) and after.used()==2 and len(after.rows)==6
            assert after.rows[-1]['animated'] and after.rows[0]['kind']=='visual'
            after.db.close()
        assert not errors
        print('PASS motion pair, same prompt, blank projects, local report launch, selection, single export, quota, persistence, legacy gallery')
if __name__=='__main__': main()
