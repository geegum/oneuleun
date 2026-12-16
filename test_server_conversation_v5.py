import importlib.util
import io
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class FakeQ:
    has_adapter = False

    def __init__(self, **kwargs):
        pass

    def prompt(self, system, user):
        return system + '\n' + user

    def generate(self, prompts, **kwargs):
        if '식사 추천 대화를' in prompts[0]:
            return ['{"summary":"따뜻한 음식", "changes":{}}']
        return ['어떤 맛을 원하시나요?']


def load_server():
    common = types.ModuleType('judge_common')
    common.Qwen, common.load_catalog = FakeQ, lambda: []
    common.parse_json = lambda text: json.loads(text)
    judge = types.ModuleType('qwen_judge_v5')
    judge.ROOT, judge.Judge, judge.recommend = Path(__file__).resolve().parent, lambda q: None, lambda *a, **k: None
    gnn = types.ModuleType('gnn_helper')
    gnn.GNNCompleter = lambda cat: None
    logs = types.ModuleType('experiment_log')
    logs.record, logs.current_token = lambda *a, **k: None, lambda: None
    with patch.dict('sys.modules', {'judge_common': common, 'qwen_judge_v5': judge,
                                    'gnn_helper': gnn, 'experiment_log': logs}), patch.dict('os.environ', {
                                        'USE_GNN': '0', 'LOG_REQUESTS': '0',
                                        'ONEULEUN_EVIDENCE': str(Path(__file__).with_name('web_evidence.json'))}):
        spec = importlib.util.spec_from_file_location('server_v5_test', Path(__file__).with_name('server_v5.py'))
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        return server


class ServerConversationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = load_server()

    def post(self, path, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        handler = self.server.Handler.__new__(self.server.Handler)
        handler.path, handler.headers, handler.rfile = path, {'Content-Length': str(len(data))}, io.BytesIO(data)
        response = []
        handler.send_json = lambda status, payload: response.append((status, payload))
        handler.do_POST()
        return response[0]

    def test_chat_uses_model_reply(self):
        status, body = self.post('/api/chat', {'selections': {}, 'messages': []})
        self.assertEqual((status, body['reply']), (200, '어떤 맛을 원하시나요?'))

    def test_recommendation_passes_conversation_summary_and_initial_budget(self):
        calls = []
        def run(query, categories, budget, party, budget_min, use_lora, use_gnn):
            calls.append((query, budget))
            return {'items': [], 'question': '결과 없음'}, None
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.server, 'run', run), \
                patch.object(self.server, 'LOG', Path(tmp) / 'log.jsonl'):
            status, _ = self.post('/api/recommend', {'query': '추천', 'budget': 15000,
                                  'messages': [{'role': 'user', 'content': '따뜻한 음식'}]})
        self.assertEqual(status, 200)
        self.assertEqual(calls, [('따뜻한 음식', 15000)])

    def test_chat_rejects_invalid_roles(self):
        status, _ = self.post('/api/chat', {'selections': {}, 'messages': [{'role': 'system', 'content': 'x'}]})
        self.assertEqual(status, 400)


if __name__ == '__main__':
    unittest.main()
