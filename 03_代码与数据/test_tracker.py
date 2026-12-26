import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import config as C
import agent, resolver, evaluate, pdf_store as ps

class Echo:
    sent = []
    fail_at = None
    def __init__(self, **kwargs):
        self.model = 'local-test'
        self.usage = {'calls': 0, 'prompt_tokens': 0, 'completion_tokens': 0}
    def chat(self, messages, **kwargs):
        p = json.loads(messages[1]['content'])
        self.sent.append(p)
        if len(self.sent) == self.fail_at:
            raise RuntimeError('interrupted')
        self.usage['calls'] += 1
        return json.dumps({'predictions': [dict(task_id=t['task_id'], prob=.61, reason='fixture',
            evidence=[p['new_documents_evidence'][0]['id']]) for t in p['active_tasks']]})

class Regression(unittest.TestCase):
    def setUp(self):
        Echo.sent = []
        Echo.fail_at = None
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch.object(agent, 'LLM', Echo)
        mock.start()
        self.addCleanup(mock.stop)
    def test_baseline(self):
        for code in C.UNIVERSE:
            s = json.loads((C.EVENTS/f'{code}.json').read_text('utf8'))
            self.assertEqual(len(s['baseline_fundamentals']),4)
            self.assertTrue(all(f['announce_date'] <= C.START for f in s['baseline_fundamentals']))
            self.assertTrue(all(f['announce_date']<=e['date'] for e in s['events'] for f in e['fundamentals_pit']))
    def test_missing(self):
        self.assertEqual(ps.evidence_status({'ann_id':'000000','page':1,'text':'x'}),'missing')
        with patch.object(C, 'PDF', self.root), self.assertRaisesRegex(ValueError, '缺少'):
            agent.run_stock('688256', 'static', 'test', self.root)
        self.assertFalse(Echo.sent)

    def test_old_batch_resolves_without_new_snapshot(self):
        original = evaluate.load_run('pro-full')['688256']
        with patch.object(C, 'EVENTS', self.root):
            self.assertEqual(len(evaluate.resolved(original)), len(original['tasks']))

    def test_trial_extremes(self):
        from adaptive import simulate
        original = evaluate.load_run('pro-stateless')['688256']
        raw = [row['prob'] for row in original['history']]
        frozen = simulate(original, hard=0, soft=0)
        fresh = simulate(original, hard=1, soft=1)
        for rows in evaluate.group(frozen).values():
            self.assertEqual(len({row['prob'] for row in rows}), 1)
        self.assertEqual([row['prob'] for row in fresh['history']], raw)
        self.assertEqual([row['prob'] for row in original['history']], raw)
        self.assertEqual(frozen['usage']['calls'], 0)
        with self.assertRaises(ValueError):
            simulate(original, soft=1.01)

    def test_pause_and_reuse(self):
        flag = self.root / 'pause.flag'
        flag.touch()
        self.assertIsNone(agent.run_stock('688256', 'static', 'test', self.root))
        self.assertFalse(Echo.sent)
        flag.unlink()
        for attempt in range(2):
            result = agent.run_stock('688256', 'static', 'test', self.root)
            self.assertEqual(len(result['history']), 10)
        self.assertEqual(len(Echo.sent), 1)
    def test_anonymous(self):
        result = agent.run_stock('688256','static','test',self.root,True)
        self.assertEqual(len(result['history']),10)
        self.assertNotIn('resolve_date',str(Echo.sent))
        self.assertNotIn('688256',str(Echo.sent))
        self.assertNotIn('寒武纪',str(Echo.sent))
        self.assertTrue(result['history'][0]['task_id'].startswith('688256-'))
    def test_incomplete(self):
        with patch.object(Echo,'chat',return_value='{"predictions":[]}'),self.assertRaises(ValueError):
            agent.run_stock('688256','static','test',self.root)
        self.assertFalse((self.root/'688256/result.json').exists())
    def test_resume(self):
        Echo.fail_at = 3
        with self.assertRaises(RuntimeError): agent.run_stock('688256','full','test',self.root)
        Echo.fail_at = None
        r = agent.run_stock('688256','full','test',self.root)
        self.assertEqual(Echo.sent[2]['event_id'],Echo.sent[3]['event_id'])
        self.assertEqual(r['usage']['calls'],7)
        self.assertEqual(len(r['history']),55)
        with self.assertRaises(ValueError): agent.run_stock('688256','full','other',self.root)
    def test_scores(self):
        names=['pro-static','pro-stateless','pro-full']
        reports=evaluate.compare(names)
        self.assertEqual([r['common']['n'] for r in reports],[80]*3)
        self.assertEqual([r['common']['brier'] for r in reports],[.2682,.1115,.1335])
        self.assertEqual(reports[1]['n_nonzero_updates'],250)
        self.assertEqual(reports[2]['market_first']['brier'],.2554)

    def test_incompatible_datasets(self):
        legacy = evaluate.load_run('pro-static')
        new = {code: dict(result, dataset='pit-v2') for code, result in legacy.items()}
        with self.assertRaisesRegex(ValueError, '数据版本'):
            evaluate.align([('old', legacy, [], {}), ('new', new, [], {})], True)

    def test_simulated_results_consistent(self):
        from adaptive import simulate
        original = evaluate.load_run('pro-stateless')
        frozen = evaluate.load_run('sim-adaptive')
        for code, result in original.items():
            self.assertEqual(simulate(result)['history'], frozen[code]['history'])

    def test_review_sample(self):
        from review_sample import sample
        independent = evaluate.load_run('pro-stateless')
        memory = evaluate.load_run('pro-full')
        rows = sample(independent, memory)
        self.assertEqual(rows, sample(independent, memory))
        self.assertEqual(len(rows), 20)
        self.assertEqual(len({row['任务编号'] for row in rows}), 10)
        self.assertEqual(len({row['公司'] for row in rows}), 8)
        for row in rows:
            self.assertIn('页', row['原文定位'])
            self.assertFalse(row['证据支持度'])
            self.assertNotIn('结算结果', row)

    def test_quotes_not_reused_after_pdf_changes(self):
        import pymupdf
        reference = {'ann_id': 'fixture', 'page': 1, 'text': 'Original'}
        with patch.object(C, 'PDF', self.root), patch.object(ps, 'TEXT_CACHE', self.root):
            for text, expected in [('Original', 'verified'), ('New and different', 'mismatch')]:
                with pymupdf.open() as document:
                    document.new_page().insert_text((16, 20), text)
                    (self.root / 'fixture.pdf').write_bytes(document.tobytes())
                self.assertEqual(ps.evidence_status(reference), expected)
            self.assertEqual(ps.evidence_status(reference, False), 'unchecked')

    def test_only_visible_data(self):
        stream = json.loads((C.EVENTS/'688256.json').read_text('utf8'))
        gate = agent.TimeGate(stream)
        future = stream['events'][-1]['docs'][0]['ann_id']
        with patch.object(ps, 'load_pages', side_effect=AssertionError('read future document')):
            self.assertIn('BLOCKED', gate.page(future, 1, C.START))
            self.assertIn('BLOCKED', gate.search(future, '业绩', C.START))
        stream['baseline_fundamentals'][0]['announce_date'] = '2026-01-02'
        (self.root/'688256.json').write_text(json.dumps(stream), 'utf8')
        with patch.object(C, 'EVENTS', self.root), self.assertRaisesRegex(ValueError, '尚不可见'):
            agent.run_stock('688256', 'static', 'test', self.root)
        self.assertFalse(Echo.sent)

if __name__=='__main__': unittest.main()
