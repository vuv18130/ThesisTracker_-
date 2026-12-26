import json
import unittest
import hashlib
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
import config as C
import v3_ui_data as ui


class Integration(unittest.TestCase):
    def start(self):
        app=AppTest.from_file(str(C.ROOT/'app.py'),default_timeout=60).run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        return app

    def test_public_source_and_frozen_isolation(self):
        self.assertEqual(C.PDF,ui.ROOT/'data/pdf')
        files=list(C.PDF.glob('*.pdf'))
        if len(files) != 100:
            self.skipTest('完整公告原件不随公开协作分支发布')
        self.assertEqual(len(files),100)
        for line in (C.DATA/'frozen.sha256').read_text('utf8').splitlines():
            expected,name=line.split('  ',1)
            path=C.PDF/name.split('/')[-1] if name.startswith('data/pdf/') else C.ROOT/name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),expected,name)
        self.assertNotEqual(C.DATA,ui.ROOT/'data')
        self.assertNotEqual(C.RUNS,ui.ROOT/'runs')
        self.assertEqual(len(json.loads((C.DATA/'forward_2027.json').read_text('utf-8-sig'))),128)

    def test_single_navigation_to_source_and_controlled(self):
        with patch('v3_ui_data.subprocess.Popen') as spawn, patch('v3_ui_data.subprocess.run') as run:
            app=self.start()
            next(b for b in app.button if b.label=='核验公告原文 →').click().run()
            self.assertEqual(app.segmented_control('page').value,'研究后台')
            self.assertEqual(app.segmented_control('more_sub').value,'受控研究与证据核查')
            self.assertEqual(app.segmented_control('v4_research_section').value,'原文证据核查')
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value,str(len(list(C.PDF.glob('*.pdf')))))
            self.assertEqual(app.metric[1].value,'246/246')
            app.segmented_control('v4_research_section').set_value('五臂实验与结果').run()
            self.assertFalse(app.exception)
            self.assertTrue(any(b.label=='生成计划（不执行）' for b in app.button))
            app.segmented_control('v4_research_section').set_value('证据驱动跟踪').run()
            self.assertFalse(app.exception)
            self.assertTrue(any(b.label=='启动公开披露自动跟踪' for b in app.button))
            spawn.assert_not_called()
            run.assert_not_called()

    def test_archive_combined_report(self):
        p=ui.ROOT/'evaluation/legacy_v4_combined/evaluation.json'
        report=json.loads(p.read_text('utf-8'))
        self.assertEqual(len(report['runs']),5)
        self.assertEqual(report['data_version'],'legacy_v1_historical_audit')
        self.assertFalse(report['synthetic_only'])
        self.assertEqual(sum(x['execution_kind']=='archived_model' for x in report['runs']),3)
        self.assertEqual(sum(x['execution_kind']=='legacy_v1_shadow_no_new_model' for x in report['runs']),2)
        group=next(x for x in report['common_comparisons'] if x['category']=='all' and x['horizon']=='final')
        self.assertEqual(group['n_common'],80)
        self.assertAlmostEqual(group['scores']['pro-stateless']['brier'],.1115,places=4)
        self.assertAlmostEqual(group['scores']['sim-adaptive']['brier'],.1228,places=4)
        self.assertEqual(len(group['scores']),5)


if __name__=='__main__':unittest.main()
