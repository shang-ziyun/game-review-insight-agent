"""统计、导入和 Agent 预算的回归场景，全部离线、使用隔离语料。"""
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
import urllib.parse
from unittest.mock import patch

from app import config, tools
from app.agent import run
from app.llm import MockLLM
from app.memory import SessionMemory
from scripts import import_reviews as importer
from eval.run_eval import check_answer, run_case


def review(rid='r1', game='测试游戏', version='1.0', score=3, date='2026-09-01', text='卡顿严重'):
    return dict(id=rid, game=game, version=version, score=score, date=date,
                text=text, user='u1', likes=10)


class StatisticsRegression(unittest.TestCase):
    def setUp(self):
        self.rows = [review(), review('r2', version='1.1', date='2026-09-02', score=9)]
        self.patches = [patch.object(tools, '_reviews', self.rows), patch.object(tools, '_index_cache', {})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_unknown_game_cannot_search_other_games(self):
        out = tools.search_reviews('卡顿', '不存在')
        self.assertIn('没有找到', out)
        self.assertNotIn('ID:r1', out)

    def test_version_must_be_exact(self):
        self.assertIn('版本不存在', tools.search_reviews('卡顿', '测试游戏', '1.10'))
        self.assertIn('没有', tools.analyze_aspects('测试游戏', '1.10'))

    def test_version_without_game_cannot_search_all(self):
        self.assertIn('同时指定游戏', tools.search_reviews('卡顿', version='1.0'))

    def test_ambiguous_name_does_not_pick_first(self):
        self.rows.extend([review('r3', game='测试手游'), review('r4', game='测试传奇')])
        self.assertIn('歧义', tools.search_reviews('卡顿', game='测试'))

    def test_full_library_search_still_supported(self):
        self.assertIn('ID:r1', tools.search_reviews('卡顿'))

    def test_mentions_are_not_presented_as_aspect_sentiment(self):
        self.rows[0]['text'] = '画面很好，但卡顿严重'
        out = tools.analyze_aspects('测试游戏', '1.0')
        self.assertIn('不代表该方面的情感', out)
        self.assertIn('ID:r1', out)
        self.assertIn('样本不足', out)

    def test_unequal_samples_compare_rates_not_counts(self):
        self.rows[:] = [review(str(i), version='1.0', score=3 if i < 2 else 9) for i in range(10)]
        self.rows.extend(review('n'+str(i), version='1.1', date='2026-09-02', score=3 if i < 10 else 9) for i in range(100))
        out = tools.compare_versions('测试游戏')
        self.assertIn('20.0% → 10.0%', out)
        self.assertIn('-10.0 个百分点', out)
        self.assertNotIn('占比上升最多', out)

    def test_date_windows_work_with_same_version(self):
        self.rows[1]['version'] = '1.0'
        out = tools.compare_versions('测试游戏', base_start='2026-09-01', base_end='2026-09-01',
                                     target_start='2026-09-02', target_end='2026-09-02')
        self.assertIn('各 1 / 1 条', out)
        self.assertIn('-100.0 个百分点', out)

    def test_unknown_dates_excluded_from_windows(self):
        self.rows.append(review('r3', date=''))
        out = tools.compare_versions('测试游戏', base_start='2026-09-01', base_end='2026-09-01',
                                     target_start='2026-09-02', target_end='2026-09-02')
        self.assertIn('排除 1 条', out)

    def test_bad_windows_return_clear_errors(self):
        for values, expected in [
            (('2026-02-30', '2026-03-01', '2026-03-02', '2026-03-03'), '日期格式错误'),
            (('2026-09-01', '2026-09-02', '2026-09-02', '2026-09-03'), '不能重叠'),
            (('2026-09-02', '2026-09-01', '2026-09-03', '2026-09-04'), '顺序错误'),
        ]:
            with self.subTest(values=values):
                args = dict(zip(('base_start', 'base_end', 'target_start', 'target_end'), values))
                self.assertIn(expected, tools.compare_versions('测试游戏', **args))
        self.assertIn('同时提供', tools.compare_versions('测试游戏', base_start='2026-09-01'))
        self.assertIn('选择一种', tools.compare_versions('测试游戏', base_version='1.0',
                      base_start='2026-09-01', base_end='2026-09-01', target_start='2026-09-02', target_end='2026-09-02'))

    def test_empty_window_does_not_divide_by_zero(self):
        self.assertIn('没有评论数据', tools.compare_versions('测试游戏', base_start='2020-01-01',
                      base_end='2020-01-02', target_start='2026-09-01', target_end='2026-09-02'))

    def test_invalid_tool_parameter_types_return_errors(self):
        for args in ([], {'game': 123}, {'game': '测试游戏', 'limit': True}, {'wrong': 'x'}):
            self.assertIn('参数错误', tools.call_tool('search_reviews', args))


class BudgetRegression(unittest.TestCase):
    def test_parallel_calls_cannot_exceed_budget_and_summary_has_no_tools(self):
        class BurstLLM:
            def chat(self, messages, available=None):
                if available is None:
                    return {'content': '总结成功', 'tool_calls': []}
                return {'tool_calls': [{'id': str(i), 'name': 'analyze_aspects',
                        'arguments': {'game': '归墟', 'version': '1.3'}} for i in range(9)]}
        with patch.object(config, 'MAX_STEPS', 2):
            events = list(run('归墟差评', 'budget', llm=BurstLLM()))
        self.assertEqual(len([e for e in events if e['type'] == 'tool_call']), 2)
        self.assertEqual(events[-1]['type'], 'final')
        self.assertTrue(events[-1]['limited'])
        self.assertIn('总结成功', events[-1]['content'])

    def test_summary_failure_keeps_actual_tool_results_and_memory(self):
        class FailsAtSummary:
            def chat(self, messages, available=None):
                if available is None:
                    raise RuntimeError('timeout')
                return {'tool_calls': [{'id': 'a', 'name': 'analyze_aspects', 'arguments': {'game': '归墟'}}]}
        mem = SessionMemory()
        with patch.object(config, 'MAX_STEPS', 1), patch('app.agent.memory', mem):
            events = list(run('归墟', 'fallback', llm=FailsAtSummary()))
        self.assertEqual(events[-1]['type'], 'final')
        self.assertIn('保留已有工具结果', events[-1]['content'])
        self.assertIn('样本', events[-1]['content'])
        self.assertEqual(mem.stats('fallback')['turns'], 1)

    def test_missing_key_becomes_error_event(self):
        with patch.object(config, 'PROVIDER', 'openai'), patch.object(config, 'API_KEY', ''):
            self.assertIn('模型初始化失败', list(run('test'))[-1]['message'])

    def test_mock_preserves_explicit_dates(self):
        events = list(run('归墟对比 2026-09-01 到 2026-09-07 与 2026-09-08 到 2026-09-14',
                          'dates', llm=MockLLM()))
        call = next(e for e in events if e['type'] == 'tool_call')
        self.assertEqual(call['args']['base_end'], '2026-09-07')
        self.assertEqual(call['args']['target_start'], '2026-09-08')


class ImportRegression(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.src = self.root / 'rows.json'
        self.dst = self.root / 'reviews.json'

    def source(self, rows):
        self.src.write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
        return self.src

    def test_explicit_scale_prevents_low_score_ten_point_misclassification(self):
        self.source([review(score=3)])
        result = importer.import_file(self.src, self.dst, score_scale='10')
        self.assertTrue(result['ok'])
        self.assertEqual(json.loads(self.dst.read_text(encoding='utf-8'))[0]['score'], 3)

    def test_zero_and_boolean_scores_survive_mapping(self):
        for value in (0, False, True, 'false', 'true'):
            with self.subTest(value=value):
                self.source([review(score=value)])
                result = importer.import_file(self.src, self.dst, score_scale='bool')
                self.assertEqual(result['written'], 1)
                score = json.loads(self.dst.read_text(encoding='utf-8'))[0]['score']
                self.assertEqual(score, 8 if value in (True, 'true') else 3)

    def test_nan_infinity_and_out_of_range_are_dropped(self):
        self.source([review(str(i), score=s) for i, s in enumerate(['nan', 'inf', -1, 11, 3])])
        result = importer.import_file(self.src, self.dst, score_scale='10')
        self.assertEqual(result['written'], 1)
        self.assertEqual(result['dropped']['无评分'], 4)

    def test_unknown_date_is_not_fabricated(self):
        self.source([review(date='2026-02-30')])
        result = importer.import_file(self.src, self.dst)
        self.assertTrue(result['warnings'])
        self.assertEqual(json.loads(self.dst.read_text(encoding='utf-8'))[0]['date'], '')

    def test_split_requires_valid_date_for_each_record(self):
        self.source([review(date='')])
        result = importer.import_file(self.src, self.dst, split_date='2026-09-01')
        self.assertFalse(result['ok'])
        self.assertEqual(result['dropped']['无日期'], 1)

    def test_preview_does_not_write_and_commit_detects_stale_preview(self):
        self.source([review()])
        self.dst.write_text('[]', encoding='utf-8')
        result = importer.import_file(self.src, self.dst, merge=True, dry_run=True)
        self.assertEqual(self.dst.read_text(encoding='utf-8'), '[]')
        self.dst.write_text('[ ]', encoding='utf-8')
        stale = importer.import_file(self.src, self.dst, merge=True, expected_digest=result['dataset_digest'])
        self.assertTrue(stale['conflict'])

    def test_empty_import_cannot_report_success_from_existing_rows(self):
        self.dst.write_text(json.dumps([review()]), encoding='utf-8')
        original = self.dst.read_bytes()
        self.source([])
        self.assertFalse(importer.import_file(self.src, self.dst, merge=True)['ok'])
        self.assertEqual(self.dst.read_bytes(), original)

    def test_duplicate_ids_resolved_and_retained_ids_do_not_change(self):
        self.dst.write_text(json.dumps([review('existing', game='旧游戏')]), encoding='utf-8')
        self.source([review('existing'), review('existing')])
        importer.import_file(self.src, self.dst, merge=True)
        rows = json.loads(self.dst.read_text(encoding='utf-8'))
        self.assertEqual(rows[0]['id'], 'existing')
        self.assertEqual(len({r['id'] for r in rows}), 3)

    def test_invalid_configuration_fails_instead_of_silent_mapping(self):
        self.source([review()])
        for kwargs in ({'split_date': '2026-02-30'}, {'score_scale': '100'}, {'overrides': {'score': '不存在'}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                importer.import_file(self.src, self.dst, **kwargs)


class HttpRegression(unittest.TestCase):
    def setUp(self):
        from app import server
        self.server_mod = server
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        (root / 'data').mkdir()
        self.data = root / 'data' / 'reviews.json'
        self.data.write_text(json.dumps([review()]), encoding='utf-8')
        self.patches = [patch.object(server, 'ROOT', root), patch.object(server, '_IMPORTER', importer),
                        patch.object(tools, 'REVIEWS_FILE', self.data), patch.object(tools, '_reviews', None),
                        patch.object(tools, '_index_cache', {})]
        for p in self.patches:
            p.start()
        self.httpd = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.httpd.server_port}'
        self.client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, body, method='POST')
        try:
            with self.client.open(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_bad_chat_json_types_return_400(self):
        for data in ([], {'question': 42}, {'question': 'x', 'session_id': ['x']}):
            self.assertEqual(self.post('/api/chat', json.dumps(data).encode())[0], 400)

    def test_preview_commit_and_hot_reload(self):
        body = json.dumps([review(score=3)]).encode()
        params = {'name': 'reviews.json', 'score_scale': '10'}
        initial = self.data.read_bytes()
        status, result = self.post('/api/import?' + urllib.parse.urlencode(dict(params, preview='1')), body)
        self.assertEqual(status, 200)
        self.assertEqual(self.data.read_bytes(), initial)
        self.assertEqual(result['replaced_games'], ['测试游戏'])
        status, result = self.post('/api/import?' + urllib.parse.urlencode(dict(params, dataset_digest=result['dataset_digest'])), body)
        self.assertEqual(status, 200)
        self.assertEqual(result['reviews'], 1)
        self.assertEqual(tools.all_reviews()[0]['score'], 3)

    def test_import_requires_preview(self):
        self.assertEqual(self.post('/api/import?name=x.json', b'[]')[0], 400)

    def test_empty_file_with_existing_data_is_rejected(self):
        self.assertEqual(self.post('/api/import?name=x.json&preview=1', b'[]')[0], 400)

    def test_static_path_cannot_read_project_files(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.client.open(self.base + '/static/../app/config.py', timeout=5)
        self.assertEqual(caught.exception.code, 404)


class EvaluationRegression(unittest.TestCase):
    def test_one_keyword_is_no_longer_full_pass(self):
        hit, total, _, _ = check_answer({'expect_keywords': ['性能', '50%']}, '性能')
        self.assertLess(hit, total)

    def test_keyword_group_allows_known_alternative(self):
        hit, total, _, _ = check_answer({'expect_keyword_groups': [['search_reviews', '检索'], ['归因']]}, '可以检索和归因')
        self.assertEqual(hit, total)

    def test_fabricated_or_missing_required_ids_fail(self):
        self.assertFalse(check_answer({'require_evidence': True}, '没有引用')[2])
        self.assertFalse(check_answer({}, '[ID:invented]')[2])

    def test_repeated_eval_case_does_not_reuse_previous_history(self):
        case = {'id': 'repeat', 'q': '你能做什么', 'expect_tools': [], 'expect_keywords': ['检索']}
        with patch.object(config, 'PROVIDER', 'mock'):
            first, second = run_case(case), run_case(case)
        self.assertEqual(first['final'], second['final'])


if __name__ == '__main__':
    unittest.main()
