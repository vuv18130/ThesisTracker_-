"""Pure clock, input freeze, source failure and delayed verification checks."""
from datetime import datetime,timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch
import config as C
import forward as f
import live_tracker as live
import live_sources as src


def dt(s):
    return datetime.fromisoformat(s).replace(tzinfo=live.BJ)


class Tracking(unittest.TestCase):
    def test_slots_break_holidays_and_close(self):
        state={'jobs':{}}
        for t in ['09:30','11:29','13:00','14:59']:
            self.assertIn('quotes',live.due(state,dt('2026-12-25 '+t),True))
        for t in ['09:25','11:31','12:45','15:01']:
            self.assertNotIn('quotes',live.due(state,dt('2026-12-25 '+t),True))
        self.assertNotIn('quotes',live.due(state,dt('2026-12-25 10:00'),False))
        state['jobs']={k:dict(attempt='2026-12-25 10:01:00',ok='2026-12-25 10:01:00',errors=[]) for k in live.JOBS}
        self.assertEqual(live.due(state,dt('2026-12-25 10:04'),True),[])
        self.assertEqual(live.due(state,dt('2026-12-25 10:06'),True),['quotes'])
        self.assertIn('ann',live.due(state,dt('2026-12-25 10:31'),True))
        self.assertNotIn('news',live.due(state,dt('2026-12-25 10:59'),True))
        self.assertIn('news',live.due(state,dt('2026-12-25 11:01'),True))
        self.assertNotIn('daily',live.due(state,dt('2026-12-25 16:29'),True))
        self.assertIn('daily',live.due(state,dt('2026-12-25 16:30'),True))
        self.assertNotIn('daily',live.due(state,dt('2026-12-25 16:30'),False))

    def test_stale_quote_and_missing_close_do_not_replace_cache(self):
        s=live.empty();s['calendar']={'2026-12-25':True}
        q={'time':'2026-12-24 15:00:00','price':100,'change':1}
        s['quotes']['688256']=q
        with self.assertRaises(ValueError):
            live.ingest(s,'quotes','688256',dict(q,price=70),'2026-12-25 10:01:00',{})
        self.assertEqual(s['quotes']['688256'],q)
        with self.assertRaises(ValueError):
            live.ingest(s,'daily','688256',{'2026-12-24':100},'2026-12-25 16:30:05',{})
        self.assertFalse(s['daily'])

    def test_real_seed_without_labels(self):
        tasks=f.seeds()
        self.assertEqual(len(tasks),128)
        self.assertEqual(len({t['id'] for t in tasks}),128)
        self.assertTrue(all('actual' not in t and 0<t['p']<1 for t in tasks))
        self.assertEqual(sum(t['period'].startswith('2027') for t in tasks),104)
        self.assertEqual(len(f.recent()),16)

    def test_release_does_not_move_its_own_prediction(self):
        s=live.empty(); code='688256'; task=code+'-F-20270331-REV'
        f.update(s,'2026-12-25 23:55:00'); initial=s['tasks'][task]['p']
        s['fund'][code]=[dict(period='20270331',date='2027-04-26',revenue_yoy=80.,gross_margin=56.,net_profit_yoy=102.)]
        f.update(s,'2027-04-25 18:00:00')
        self.assertNotIn('outcome',s['tasks'][task]);f.update(s,'2027-04-26 18:00:00')
        self.assertEqual(s['tasks'][task]['outcome'],0)
        self.assertEqual(s['tasks'][task]['p'],initial)
        self.assertEqual(len(s['tasks'][task]['history']),1)
        later=s['tasks'][code+'-F-20270630-REV']
        self.assertEqual(len(later['history']),2)
        f.update(s,'2027-04-27 18:00:00');self.assertEqual(len(later['history']),2)
        self.assertNotIn('outcome',later)

    def test_excess_needs_full_window_and_benchmark(self):
        s=live.empty(); code='688256'; days=[d.date().isoformat() for i in range(35) if (d:=dt('2027-01-04')+timedelta(days=i)).weekday()<5][:21]
        s['daily'][code]={d:100+i for i,d in enumerate(days)}
        s['daily']['sh000688']={d:100 for d in days[:-1]}
        f.update(s,days[-1]+' 17:00:00');task=s['tasks'][code+'-M-2027-EX20']
        self.assertNotIn('outcome',task)
        s['daily']['sh000688'][days[-1]]=110
        f.update(s,days[-1]+' 17:00:00');self.assertEqual(task['outcome'],1);self.assertAlmostEqual(task['actual'],10)

    def test_fallback_and_no_duplicates(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);now=dt('2026-12-25 18:00');a=dict(id='n1',time='2026-12-24 12:00',title='关于重大合同的公告',url='https://example.org/a')
            with patch.object(src,'calendar',return_value={'2026-12-25':True}),patch.object(src,'fetch',return_value=[a]):
                first=live.run(root,now,only=['ann']);self.assertEqual(len(first['ann']['688256']),1)
                old=len(first['views']);second=live.run(root,now,only=['ann']);self.assertEqual(len(second['views']),old)
            with patch.object(src,'fetch',side_effect=OSError('offline')):
                stale=live.run(root,now+timedelta(minutes=30),only=['ann'])
            self.assertTrue(stale['jobs']['ann']['errors']);self.assertEqual(stale['ann'],first['ann'])
            self.assertEqual(stale['jobs']['ann']['ok'],first['jobs']['ann']['ok'])
            self.assertEqual(len(stale['tasks']),128)


class WebFlow(unittest.TestCase):
    def start(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file(str(C.ROOT/'app.py'), default_timeout=20).run()
        self.assertFalse(app.exception);self.assertFalse(app.error)
        return app

    def test_context_and_archive_isolation(self):
        app=self.start()
        app.button('go_qa_688256').click().run()
        self.assertEqual(app.segmented_control('scope').value,'动态跟踪')
        app.chat_input('live_query').set_value('海光信息最新公告').run()
        self.assertEqual(app.selectbox('live_company').value,'688041')
        app.chat_input('live_query').set_value('2027 一季报预测').run()
        self.assertIn('海光信息 · 2027 一季报',app.text[-1].value)
        app.segmented_control('scope').set_value('历史回放').run()
        self.assertEqual(app.selectbox('chat_day').value,'2026-08-08')
        self.assertNotIn('2027 一季报',str(app.session_state['research']))
        self.assertFalse(app.exception)

    def test_task_filters_and_replay(self):
        app=self.start()
        app.segmented_control('page').set_value('研究后台').run()
        app.segmented_control('more_sub').set_value('2027 前瞻任务表').run()
        self.assertEqual(len(app.dataframe[0].value),128)
        app.selectbox('forward_period').select('20270331').run()
        self.assertEqual(len(app.dataframe[0].value),24)
        app.segmented_control('task_scope').set_value('近期已验证').run()
        self.assertEqual(len(app.dataframe[0].value),16)
        app.button('recent_replay').click().run()
        self.assertEqual(app.selectbox('task').value,f.recent().iloc[0]['任务编号'])
        self.assertEqual(app.select_slider('day').value,C.RESOLVE_END)
        self.assertFalse(app.exception)

    def test_briefing_card_switch_and_scenario(self):
        app=self.start()
        self.assertTrue(any('寒武纪' in s.value for s in app.subheader))
        app.button('open_brief_688041').click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any('海光信息' in s.value for s in app.subheader))
        app.button('pre2_688041').click().run()
        app.button('run_sim_688041').click().run()
        self.assertFalse(app.exception)
        self.assertTrue(bool(app.session_state['sim_res_688041']))

    def test_manual_refresh(self):
        app=self.start()
        with patch.object(live,'run') as run:
            app.button('sync_now').click().run()
            run.assert_called_once_with(manual=True)
        self.assertFalse(app.exception)

    def test_new_event_reanalysis_and_financial_trigger(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);now=dt('2026-12-25 19:00')
            old=dict(id='a',time='2026-12-24 10:00:00',title='历史公告',major=False,label='中性')
            new=dict(id='b',time='2026-12-25 18:03:00',title='风险提示',major=True,label='风险词',report=True)
            with patch.object(src,'calendar',return_value={'2026-12-25':True}),patch.object(src,'fetch',return_value=[old]):
                first=live.run(root,now,only=['ann']);self.assertFalse(first['alerts'])
            def fresh(job,code,now):
                if job=='fund':return [dict(period='20260930',date='2026-10-24')]
                return [old,new] if code=='688256' else [old]
            with patch.object(src,'fetch',side_effect=fresh):
                second=live.run(root,now,only=['ann']); third=live.run(root,now,only=['ann'])
            self.assertEqual(len(third['alerts']),1)
            self.assertEqual(len(third['views']),len(first['views'])+1)
            self.assertEqual(third['views'][-1]['stance'],'优先核查风险')
            self.assertIn('fund',second['jobs'])
            self.assertEqual(second['tasks'],first['tasks'])

if __name__=='__main__':unittest.main()
