"""Exercise the embedded motion catalogue, offline comparisons and the single paid-job path with a fake CLI."""
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import time,sys

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
import app,visual_ui,motion_library
from check_visual import payload
from design import STYLE

def main():
    output=Path('qa/reference')
    output.mkdir(exist_ok=True,parents=True)
    qt=QApplication([])
    qt.setStyle('Fusion')
    qt.setStyleSheet(STYLE)
    qt.setQuitOnLastWindowClosed(False)
    errors=[]
    def exception(ty,exc,tb):
        errors.append(exc)
        sys.__excepthook__(ty,exc,tb)
        d=qt.activeModalWidget()
        if d:d.reject()
    sys.excepthook=exception
    with TemporaryDirectory() as folder:
        w=app.Window(folder,testing=True)
        w.cfg.update(model='gpt-6.3-astra',effort='medium',notify=False)
        w.show()
        qt.processEvents()
        seen=[]
        def simulate(exe,model,effort,prompt,cancel,on_model,diag):
            assert prompt==motion_library.PROMPT
            seen.append((model,effort))
            diag.update(run_id='sentinel-fixture-'+uuid4().hex,initial_entries=0,artifact_source='reply')
            return '<html><body><svg><circle r="5"><animate attributeName="r" values="5;8;5" dur="3s"/></circle></svg></body></html>'
        with patch('app.note',return_value=True),patch('visual_ui.note',side_effect=AssertionError('UI error')),patch(
            'app.client.find_cli',return_value='offline'),patch('motion_cli.generate',side_effect=simulate),patch(
            'subprocess.Popen',side_effect=AssertionError('unexpected process')),patch('visual_ui.QDesktopServices.openUrl',return_value=True) as browser:
            def read_last():
                return payload(Path(browser.call_args.args[0].toLocalFile()).read_text(encoding='utf8'))
            d=visual_ui.Studio(w,references=True)
            d.show()
            qt.processEvents()
            assert d.ref_list.count()==51 and d.items.count()==0 and len(d.references)==51
            assert d.tabs.currentIndex()==d.ref_index
            d.grab().save(str(output/'references.png'))
            d.ref_all.click()
            g=read_last()
            assert g['library'] and len(g['works'])==51 and len(g['failures'])==2
            d.ref_model.setCurrentText('gpt-5.6-luna')
            d.ref_level.setCurrentText('xhigh')
            assert not d.ref_open.isEnabled() and '未交付' in d.ref_count.text()
            d.ref_model.setCurrentText('gpt-6.3-astra')
            d.ref_level.setCurrentText('persistent')
            assert d.ref_list.count()==1 and d.ref_open.isEnabled()
            d.ref_open.click()
            assert read_last()['works'][0]['effort']=='persistent'
            d.ref_other.setCurrentIndex(1)
            d.ref_open.click()
            assert len(read_last()['works'])==2 and all(r['reference'] for r in read_last()['works'])
            assert not seen and not w.db.rows and not w.db.used()
            d.hide()
            def select():
                picker=qt.activeModalWidget()
                picker.ref_model.setCurrentText('gpt-6.2-sol')
                picker.ref_level.setCurrentText('high')
                picker.ref_test.click()
                assert picker.mode.currentIndex()==2
                picker.levels[1].setCurrentText('low')
                qt.processEvents()
                picker.grab().save(str(output/'paired.png'))
                picker.start.click()
            QTimer.singleShot(120,select)
            w.studio(references=True)
            before=time.monotonic()
            while w.busy and time.monotonic()-before<12:
                qt.processEvents()
                time.sleep(.03)
            assert not errors and not w.busy and seen==[('gpt-6.2-sol','low')]
            assert len(w.db.rows)==w.db.used()==1
            work=w.db.rows[0]
            assert work.get('reference_run_id') and 'svg' not in work
            def verify_pair():
                pair=read_last()['works']
                assert len(pair)==2 and {r['effort'] for r in pair}=={'high','low'}
                assert [r['run_id'] for r in pair if r['reference']]==[work['reference_run_id']]
            verify_pair()
            history=visual_ui.Studio(w,True,work)
            history.show()
            qt.processEvents()
            assert history.tabs.currentIndex()==history.ref_index
            assert history.ref_other.currentData()==('local',0)
            history.ref_open.click()
            verify_pair()
            history.tabs.setCurrentIndex(history.history_index)
            history.compare_local.click()
            history.ref_open.click()
            verify_pair()
            assert len(w.db.rows)==w.db.used()==1
            history.hide()
            assert not errors
        w.hide()
        w.db.db.close()
    print('PASS 51 references, 2 failures, free comparisons, history pairing, one mock call with an unchanged prompt')

if __name__=='__main__':main()
