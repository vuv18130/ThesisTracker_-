import unittest
from unittest.mock import patch
import pandas as pd
from streamlit.testing.v1 import AppTest
import config as C
import evaluate, views, pdf_store


class Dashboard(unittest.TestCase):
    def start(self):
        app=AppTest.from_file(str(C.ROOT/'app.py'),default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        app.segmented_control('page').set_value('历史回测').run()
        self.assertFalse(app.exception)
        return app

    def test_replay(self):
        app=self.start()
        self.assertEqual(app.selectbox('company').value,'688256')
        self.assertEqual(app.selectbox('run').value,'pro-full')
        self.assertEqual(app.select_slider[0].value,'2026-08-08')
        self.assertIn('63%',str([x.value for x in app.get('html')]))
        self.assertTrue(any('tt-mobile-claim' in item.value and '80.0%' in item.value for item in app.get('html')))
        with patch.object(pd,'read_csv',wraps=pd.read_csv) as csv, patch.object(pdf_store,'evidence_status',wraps=pdf_store.evidence_status) as verify:
            app.select_slider[0].set_value('2026-01-01').run()
            self.assertFalse(app.exception)
            self.assertEqual(csv.call_count,0)
            self.assertEqual(verify.call_count,0)
        self.assertNotIn('108.13%',str([x.value for x in app.get('html')]))
        app.selectbox('run').select('pro-static').run()
        self.assertGreater(len(app.select_slider[0].options),1)
        app.select_slider[0].set_value(app.select_slider[0].options[-1]).run()
        self.assertFalse(app.exception)
        self.assertIn('预测错误',str([x.value for x in app.get('html')]))  # 静态 42%，实际命题成立

    def test_show_in_chart(self):
        app = self.start()
        app.select_slider('day').set_value('2026-01-01').run()
        app.segmented_control('filter').set_value('等待结果').run()
        tid = '688256-F-20260331-GM'

        def jumps():
            return [item.value for item in app.get('html')
                    if item.proto.unsafe_allow_javascript and 'scrollIntoView' in item.value]

        self.assertFalse(jumps())
        self.assertEqual(app.button('show_' + tid).label, '在主图中查看')
        app.button('show_' + tid).click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox('task').value, tid)
        self.assertEqual(app.selectbox('company').value, '688256')
        self.assertEqual(app.selectbox('run').value, 'pro-full')
        self.assertEqual(app.select_slider('day').value, '2026-01-01')
        self.assertEqual(app.segmented_control('filter').value, '等待结果')
        html = [item.value for item in app.get('html')]
        self.assertTrue(any('id="tt-main-chart"' in block for block in html))
        self.assertTrue(any('tt-chart-claim' in block and '2026Q1 累计销售毛利率高于 56.0%' in block for block in html))
        self.assertTrue(any('tt-legend' in block and '62%' in block for block in html))
        first = jumps()
        self.assertEqual(len(first), 1)

        self.assertEqual(app.button('show_' + tid).label, '返回主图')
        app.button('show_' + tid).click().run()
        self.assertEqual(len(jumps()), 1)
        self.assertNotEqual(jumps(), first)
        app.button('next').click().run()
        self.assertFalse(app.exception)
        self.assertFalse(jumps())
        self.assertEqual(app.selectbox('task').value, tid)

    def test_navigation(self):
        app=self.start()
        app.segmented_control('track_view').set_value('完整评测与图表').run()
        self.assertFalse(app.exception)
        app.segmented_control('page').set_value('研究后台').run()
        app.segmented_control('more_sub').set_value('多组实验对比').run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.dataframe[0].value),4)
        self.assertEqual(set(app.dataframe[0].value['任务数']),{80})
        app.segmented_control('more_sub').set_value('历史实验管理').run()
        self.assertFalse(app.exception)
        self.assertTrue(next(b for b in app.button if b.label=='启动实验').disabled)

    def test_dates(self):
        d=evaluate.load_run('pro-full')['688256']
        r=evaluate.resolved(d)
        tid='688256-F-20260930-REV'
        before=views.snapshot(d,r,'2026-08-08');after=views.snapshot(d,r,'2026-12-20')
        self.assertIsNone(before[tid]['outcome'])
        self.assertNotIn('106.76',views.answer('复盘',before,tid,None,d['cited_evidence']))
        self.assertTrue(after[tid]['hit'])
        self.assertIn('106.76',views.review(after[tid]))
        self.assertEqual(sum(c['changed'] for c in before.values()),2)
        self.assertTrue(all(c['hit'] is not None for c in after.values()))

    def test_financial_context(self):
        app = self.start()
        self.assertIn('75.83%', str([item.value for item in app.get('html')]))
        app.button('ask_核对财报数字').click().run()
        self.assertIn('62-63', str([item.value for item in app.get('html')]))
        app.button('prev').click().run()
        self.assertEqual(app.select_slider('day').value, '2026-04-30')
        self.assertNotIn('75.83%', str([item.value for item in app.get('html')]))
        app.button('next').click().run()
        self.assertEqual(app.select_slider('day').value, '2026-08-08')
        app.selectbox('company').select('002230').run()
        self.assertTrue(app.selectbox('task').value.startswith('002230-'))
        self.assertIn(app.select_slider('day').value, app.select_slider('day').options)
        app.segmented_control('filter').set_value('等待结果').run()
        self.assertFalse(app.exception)
        self.assertTrue(any('等待' in item.label for item in app.expander))

    def test_offline_trial(self):
        app = self.start()
        app.segmented_control('page').set_value('研究后台').run()
        app.segmented_control('more_sub').set_value('历史实验管理').run()
        with patch('manager.launch') as launch:
            app.button('trial').click().run()
            self.assertFalse(app.exception)
            scores = app.dataframe[0].value
            self.assertEqual(list(scores['任务数']), [126, 126, 126])
            self.assertEqual(list(scores['最终 Brier']), [.1513, .1701, .1594])
            self.assertEqual(list(scores['翻转次数']), [75, 28, 67])
            with patch.object(pd, 'read_csv', wraps=pd.read_csv) as csv:
                app.slider('hard_weight').set_value(100).run()
                app.slider('soft_weight').set_value(100).run()
                app.button('trial').click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.dataframe[0].value['最终 Brier'].iloc[-1], .1513)
                self.assertEqual(csv.call_count, 0)
            launch.assert_not_called()

    def test_consent_reset(self):
        app = self.start()
        app.segmented_control('page').set_value('研究后台').run()
        app.segmented_control('more_sub').set_value('历史实验管理').run()
        app.checkbox[-1].check().run()
        app.text_input[0].set_value('demo-new-name').run()
        self.assertFalse(app.exception)
        self.assertFalse(app.checkbox[-1].value)

    def test_comparison_filters(self):
        app = self.start()
        app.segmented_control('page').set_value('研究后台').run()
        app.segmented_control('more_sub').set_value('多组实验对比').run()
        app.selectbox('sample').select('各批次全量').run()
        app.selectbox('kind').select('20 日超额收益').run()
        app.selectbox('score_time').select('首次预测').run()
        self.assertFalse(app.exception)
        table = app.dataframe[0].value.set_index('批次')
        self.assertEqual(table.loc['pro-full', '首次 Brier'], .2554)
        self.assertEqual(table.loc['pro-static', '任务数'], 8)
        self.assertEqual(table.loc['pro-stateless', '任务数'], 54)

    def test_stateless_uses_memory_as_comparison(self):
        app = self.start()
        app.selectbox('run').select('pro-stateless').run()
        app.button('ask_与记忆更新对比').click().run()
        self.assertFalse(app.exception)
        self.assertIn('记忆更新为 63%', str([item.value for item in app.get('html')]))

if __name__=='__main__': unittest.main()
