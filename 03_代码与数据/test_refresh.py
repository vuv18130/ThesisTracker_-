"""Guardrails for the offline, reproducible classroom report."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import pandas as pd

import config as C
import evaluate as ev
import experiment_data as exp
from refresh_results import publish, guard_review


class OfflineReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.batches = exp.read_batches()
        cls.scores, cls.records, cls.labels = exp.score(cls.batches)

    def test_historical_and_simulation_are_separate(self):
        self.assertEqual(sum(len(d['history']) for name in exp.ORIGINAL for d in self.batches[name].values()), 850)
        self.assertEqual([s['common']['n'] for s in self.scores], [80]*4)
        self.assertEqual([s['common']['brier'] for s in self.scores], [.2682,.1115,.1335,.1228])
        self.assertEqual(sum(s['quote_counts']['verified'] for s in self.scores[:3]), 246)
        self.assertEqual(self.scores[1]['n_correct_updates'],174)
        self.assertEqual(self.scores[1]['n_nonzero_updates'],250)
        self.assertEqual(self.scores[2]['n_correct_updates'],136)
        self.assertEqual(self.scores[2]['n_nonzero_updates'],168)
        self.assertTrue(all(s['usage']['calls'] == 0 for s in self.batches['sim-adaptive'].values()))

    def test_detail_reproduces_dashboard(self):
        tasks, history = exp.details(self.batches, self.records, self.labels)
        self.assertEqual(len(tasks),458)
        self.assertEqual(len(history),850)
        self.assertFalse({'真实标签','验证日','实际值'} & set(history.columns))
        self.assertTrue((tasks['末次判断日'] < tasks['验证日']).all())
        for score in self.scores:
            subset = tasks[(tasks['批次']==score['run_name']) & (tasks['四组共同']==1)]
            self.assertEqual(len(subset),80)
            self.assertAlmostEqual(((subset['最终概率']-subset['真实标签'])**2).mean(),score['common']['brier'],places=4)

    def test_dashboard_and_report_match_including_data_version(self):
        import dashboard_data
        names=tuple(self.batches)
        self.assertEqual(self.scores,dashboard_data.reports(names,None,False))
        self.assertEqual([s['common'] for s in self.scores],
                         [s['final'] for s in dashboard_data.reports(names,None,True)])

    def test_weight_sweep_keeps_126_tasks_and_has_a_control(self):
        rows=exp.sensitivity(self.batches['pro-stateless'],self.labels)
        self.assertEqual(len(rows),6)
        self.assertTrue((rows['任务数']==126).all())
        self.assertEqual(rows.iloc[0]['翻转次数'],0)
        self.assertEqual(rows.iloc[4]['最终Brier'],self.scores[1]['final']['brier'])
        self.assertEqual(rows.iloc[-1]['最终Brier'],self.scores[3]['final']['brier'])
        self.assertEqual(rows.iloc[-1]['翻转次数'],67)

    def test_first_disclosures_and_labels(self):
        frames = exp.audit(self.batches['pro-full'], self.labels)
        self.assertEqual(len(frames['companies.csv']),8)
        self.assertEqual(len(frames['announcements.csv']),100)
        self.assertEqual(frames['companies.csv']['披露节点数'].sum(),46)
        self.assertEqual(len(frames['disclosure_audit.csv']),64)
        self.assertEqual(frames['disclosure_audit.csv']['披露日期不同'].sum(),32)
        self.assertEqual(len(frames['outcomes.csv']),126)
        self.assertTrue((frames['outcomes.csv']['历史标签']==frames['outcomes.csv']['首次披露口径标签']).all())

    def test_no_overwriting_manual_scores_and_check_is_read_only(self):
        with TemporaryDirectory() as temp:
            root=Path(temp); first=root/'out.csv'; second=root/'mirror.csv'
            first.write_bytes(b'user edits')
            with self.assertRaises(ValueError):guard_review(first,b'blank template')
            self.assertEqual(publish({first:b'new',second:b'new'},check=True),[first,second])
            self.assertEqual(first.read_bytes(),b'user edits')
            self.assertFalse(second.exists())
            publish({first:b'new',second:b'new'})
            self.assertEqual(publish({first:b'new',second:b'new'},check=True),[])

if __name__ == '__main__': unittest.main()
