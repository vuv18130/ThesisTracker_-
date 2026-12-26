"""Acceptance tests for dated research, multi-turn follow-ups and page handoff."""
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
import config as C
import research as r


class Research(unittest.TestCase):
    def setUp(self):
        self.ctx = r.start('pro-full', '688256', '2026-08-08')

    def ask(self, text):
        return r.respond(self.ctx, text)['answer']

    def test_bounded_dialogue(self):
        self.assertIn('63%', self.ask('为什么上调？'))
        self.assertIn('75.83%', self.ask('核对原始财报'))
        self.assertIn('第 8 页', self.ask('依据呢'))
        self.assertIn('55%', self.ask('上次呢'))
        self.assertIn('2026-04-30', self.ask('那当时为什么？'))
        self.assertIn('1199.93', self.ask('股价呢'))
        self.ask('结果怎么样了？')
        self.assertNotIn('106.76', str(self.ctx))
        self.assertNotIn('2026-10-24', str(self.ctx['turns']))
        self.assertIn('106.76%', self.ask('下一次披露'))
        self.assertIn('预测正确', self.ask('预测对了吗？'))
        self.assertIn('106.76%', self.ask('核对原始财报'))
        self.assertIn('940.00', self.ask('查看最终结果') + self.ask('最新股价'))
        r.change(self.ctx, day='2026-01-01')
        self.assertEqual(self.ctx['turns'], [])
        self.assertNotIn('106.76', self.ask('实际结果'))

    def test_actual_pdf_search(self):
        text = self.ask('搜索公告：营业收入')
        self.assertIn('营业收入', text)
        sources = self.ctx['turns'][-1]['sources']
        self.assertTrue(sources)
        self.assertTrue(all(x['publish_date'] <= self.ctx['day'] for x in sources))
        self.assertNotIn('三季报', text)

    def test_calculation_uses_available_data_not_outcome(self):
        self.assertIn('22.98', self.ask('还差多少营收？'))
        self.assertIn('不成立', self.ask('如果第三季度营收只有 20 亿元呢？'))
        self.assertIn('命题成立', self.ask('那25亿呢？'))
        self.assertNotIn('106.76', str(self.ctx['turns']))
        self.assertNotIn('35.308', str(self.ctx['turns']))
        r.change(self.ctx, day='2026-04-30')
        self.assertIn('54.09', self.ask('还差多少营收？'))
        self.assertNotIn('59.96', str(self.ctx))

    def test_personal_forecast_and_result_source(self):
        self.ask('我预测 70%')
        self.assertEqual(self.ctx['bet']['prob'], .7)
        text = self.ask('下一次披露')
        self.assertIn('0.0900', text)
        self.assertIn('0.1369', text)
        self.assertEqual(self.ctx['turns'][-1]['report']['source_ann_id'], '1225620944')
        self.assertIn('8-10', self.ask('依据呢？'))
        self.assertIn('没有结果', self.ask('我预测 100%'))
        r.change(self.ctx, day='2026-08-08')
        self.assertIsNone(self.ctx['bet'])
        self.assertFalse(self.ctx['turns'])

    def test_context_and_cross_company(self):
        self.assertIn('78%', self.ask('与独立重估比较'))
        self.assertIn('42%', self.ask('不同模式呢'))
        self.ask('海光信息呢？')
        self.assertEqual(self.ctx['code'], '688041')
        self.assertEqual(self.ctx['day'], '2026-08-08')
        self.assertEqual(self.ctx['tid'], '688041-F-20260930-REV')
        self.assertEqual(len(self.ctx['turns']), 1)
        self.assertIn('海光信息', self.ask('它的股价'))
        self.ask('那毛利率呢？')
        self.assertEqual(self.ctx['tid'], '688041-F-20260930-GM')
        self.assertEqual(len(self.ctx['turns']), 1)

    def test_model_can_only_see_point_in_time_context(self):
        self.ask('请梳理风险')
        with patch('llm.LLM') as model:
            model.return_value.chat.return_value = '测试回复'
            self.assertEqual(r.interpret(self.ctx), '测试回复')
            messages = model.return_value.chat.call_args.args[0]
            self.assertIn('63%', str(messages))
            self.assertNotIn('106.76', str(messages))
            self.assertNotIn('2026-10-24', str(messages))

    def test_compare_uses_same_day_and_does_not_move(self):
        a = self.ask('和海光信息对比一下营收')
        self.assertIn('寒武纪', a)
        self.assertIn('海光信息', a)
        self.assertIn('108.13%', a)
        self.assertNotIn('106.76', a)
        self.assertNotIn('2026-08-14', a)
        self.assertEqual(self.ctx['code'], '688256')
        self.assertIn('1199.93', self.ask('对比寒武纪与海光信息的股价'))
        self.assertIn('工业富联', self.ask('你在跟踪哪些公司？'))
        self.assertIn('59.96', self.ask('半年报营收是多少？'))
        self.assertEqual(self.ctx['tid'], '688256-F-20260930-REV')

    def test_context_limit(self):
        for i in range(13):
            self.ask(f'{i} 观点轨迹')
        self.assertEqual(len(self.ctx['turns']), 12)
        self.assertEqual(self.ctx['turns'][0]['question'], '1 观点轨迹')

    def test_watchlist(self):
        rows = r.watchlist('pro-full', list(C.UNIVERSE))
        self.assertEqual(len(rows), 8)
        self.assertEqual(sum(x['count'] for x in rows.values()), 126)
        self.assertEqual(sum(x['verified'] for x in rows.values()), 126)
        self.assertEqual(sum(x['events'] for x in rows.values()), 46)
        self.assertEqual(rows['688256']['day'], '2026-08-08')


class Interactive(unittest.TestCase):
    def test_navigate_new_company_and_rewind(self):
        app = AppTest.from_file(str(C.ROOT/'app.py'), default_timeout=30).run()
        app.segmented_control('page').set_value('研究后台').run()
        app.segmented_control('more_sub').set_value('原始行情与同步').run()
        app.button('pick_688041').click().run()
        app.button('home_chat').click().run()
        self.assertEqual(app.selectbox('chat_code').value, '688041')
        app.button('chat_final').click().run()
        self.assertEqual(app.selectbox('chat_day').value, C.RESOLVE_END)
        app.selectbox('chat_day').select('2026-01-01').run()
        self.assertFalse(app.session_state['research']['turns'])
        app.selectbox('chat_code').select('688256').run()
        app.selectbox('chat_tid').select('688256-F-20260331-NP').run()
        self.assertEqual(app.session_state['research']['tid'], '688256-F-20260331-NP')
        app.chat_input('question').set_value('海光信息呢？').run()
        self.assertEqual(app.selectbox('chat_code').value, '688041')
        self.assertEqual(app.selectbox('chat_tid').value, '688041-F-20260331-NP')
        self.assertFalse(app.exception)
        self.assertFalse(app.error)

    def test_round_trip(self):
        app = AppTest.from_file(str(C.ROOT/'app.py'), default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.segmented_control('page').value, '今日简报')
        app.segmented_control('page').set_value('研究后台').run()
        app.segmented_control('more_sub').set_value('原始行情与同步').run()
        app.button('home_chat').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.segmented_control('page').value, '投研问答')
        with patch('llm.LLM') as model:
            app.chat_input('question').set_value('为什么调高？').run()
            app.chat_input('question').set_value('依据呢？').run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.session_state['research']['turns']), 2)
            self.assertNotIn('106.76', str(app.session_state['research']['turns']))
            app.button('chat_next').click().run()
            self.assertFalse(app.exception)
            self.assertIn('106.76', app.session_state['research']['turns'][-1]['answer'])
            self.assertEqual(len(app.session_state['research']['turns']), 3)
            model.assert_not_called()
        app.button('chat_replay').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.select_slider('day').value, '2026-10-24')
        self.assertEqual(app.selectbox('task').value, '688256-F-20260930-REV')
        app.button('replay_chat').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.session_state['research']['turns']), 3)
        app.button('chat_clear').click().run()
        self.assertFalse(app.session_state['research']['turns'])

if __name__ == '__main__':
    unittest.main()
