"""Off-line Qt gallery QA exercises the real callbacks and DB without model requests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import time,sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QDialog
import app,visual_ui,pelican,ledger
from design import STYLE

def main():
    q=QApplication([])
    q.setStyle('Fusion')
    q.setStyleSheet(STYLE)
    q.setQuitOnLastWindowClosed(False)
    out=Path('qa-pelican')
    out.mkdir(exist_ok=True)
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
        def response(exe,m,eff,prompt,files,cancel,report,bench,diag=None):
            assert prompt==pelican.PROMPT and not bench and not files
            used.append((m,eff))
            diag.update(input_tokens=1221,output_tokens=4706,reasoning_tokens=1538)
            return (Path('demo')/('pelican-a.svg' if len(used)%2 else 'pelican-b.svg')).read_text(encoding='utf8')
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
        with patch('app.note',return_value=True),patch('engine.client.ask_cli',side_effect=response),patch(
             'visual_ui.QDesktopServices.openUrl',return_value=True) as browser:
            QTimer.singleShot(200,choose)
            QTimer.singleShot(5000,dismiss)
            w.home.visual.click()
            wait()
            assert used==[('gpt-6.3-astra','low'),('gpt-6.3-astra','ultra')],used
            assert len(w.db.rows)==w.db.used()==2 and browser.call_count==1
            f=Path(browser.call_args.args[0].toLocalFile())
            assert f.exists()
            (out/'pair.html').write_bytes(f.read_bytes())
            d=visual_ui.Studio(w,True,w.db.rows[0])
            d.show()
            q.processEvents()
            assert len(d.selection())==2
            d.grab().save(str(out/'history.png'))
            assert not d.svg.isEnabled()
            d.search.setText('ultra')
            assert d.items.count()==1
            d.items.item(0).setSelected(True)
            assert d.svg.isEnabled() and len(d.selection())==1
            d.open.click()
            single=Path(browser.call_args.args[0].toLocalFile())
            (out/'single.html').write_bytes(single.read_bytes())
            d.hide()
            assert w.db.used()==2
            incoming=out/'test-gallery.html'
            base=w.db.rows[0]
            entries=[dict(base,model=f'demo-{i}',effort='medium',svg=w.db.artwork(base['id'])) for i in range(3)]
            incoming.write_text(pelican.render(entries,library=True),encoding='utf8')
            with patch('visual_ui.QFileDialog.getOpenFileName',return_value=(str(incoming),'HTML')):
                d.import_html()
                d.import_html()
            assert d.items.count()==5 and w.db.used()==2
            d.items.item(0).setSelected(True)
            d.items.item(4).setSelected(True)
            assert len(d.selection())==2
            d.open.click()
            assert browser.call_count==3
            w.switch(1)
            q.processEvents()
            w.grab().save(str(out/'list.png'))
            w.db.db.close()
            w.hide()
            after=ledger.Ledger(home)
            assert after.artwork(after.rows[0]['id']) and after.used()==2 and len(after.rows)==5
            after.db.close()
        assert not errors
        print('PASS pair, same prompt, local HTML launch, gallery filters, selection, single export, quota, persistence')
if __name__=='__main__': main()
