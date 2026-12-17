"""Local Flutter web server and v5 recommendation API.

API:
  POST /api/recommend {query, categories?, budget?, party_size?} -> {items:[...], note} | {question, items:[]}
  GET  /api/health
Engine: Qwen3-14B NF4. The planner uses the QLoRA adapter by default (base prompt when use_lora is false
or the adapter is missing)
and concept judging (GNN v2 completion or 14B on every menu). Judge/ranker use the base model.
Extra request fields: use_lora (bool, default true), use_gnn (bool, default true), budget_min (int).
Listens on 127.0.0.1:18766 by default.
"""
import json
import os
import threading
import time
from collections import defaultdict
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from judge_common import Qwen, load_catalog, parse_json
from catalog import CATALOG
from qwen_judge_v5 import ROOT, Judge, recommend
from gnn_helper import GNNCompleter
from conversation_v5 import chat_reply, recommendation_request, validate_messages
from experiment_log import record as record_experiment, current_token as experiment_token
import uuid

PORT = int(os.environ.get('PORT', '18766'))
WEB = Path(os.environ.get('ONEULEUN_WEB_DIR', str(ROOT / 'experiment_app/build/web'))).expanduser()
EVIDENCE_PATH = Path(os.environ.get('ONEULEUN_EVIDENCE', str(ROOT / 'web_evidence.json'))).expanduser()
USE_GNN = os.environ.get('USE_GNN', '1') == '1'
DEFAULT_ADAPTER = ROOT / 'models/planner-lora-v1/epoch3'
ADAPTER = os.environ.get('PLANNER_ADAPTER', str(DEFAULT_ADAPTER) if DEFAULT_ADAPTER.is_dir() else '')
LOG_REQUESTS = os.environ.get('LOG_REQUESTS', '0') == '1'
FIELD = {'spicy': '매운맛', 'sweet': '단맛', 'sour': '신맛', 'salt': '짠맛', 'fatty': '기름짐', 'umami': '감칠맛',
         'temp': '온도', 'broth': '국물', 'food_type': '음식 유형', 'price_krw': '가격', 'protein': '단백질',
         'kcal': '열량', 'fat': '지방', 'carb': '탄수화물'}

print('loading model...', flush=True)
Q = Qwen(adapter=ADAPTER or None)  # used by default; a request can turn it off with use_lora: false
if not Q.has_adapter:
    print('planner LoRA adapter not found; using the base planner (see README)', flush=True)
JUDGE = Judge(Q)
CAT = load_catalog()
BY_ID = {it['id']: it for it in CAT}
GNN = GNNCompleter(CAT) if USE_GNN else None
RAW = json.loads(CATALOG.read_text(encoding='utf-8'))
STORES = {r['id']: r for s in ('restaurants', 'candidates_pending_verification') for r in RAW[s]}
CATEGORIES = {r['category'] for r in STORES.values()}
EVIDENCE = defaultdict(list)
for e in json.loads(EVIDENCE_PATH.read_text(encoding='utf-8')):
    EVIDENCE[(e['restaurant_id'], e['menu_id'])].append({'feature': e['feature'], 'quote': e['quote']})
LOCK = threading.Lock()
LOG = ROOT / 'data/public_v5_requests.jsonl'


def to_item(p):
    it = BY_ID[p['id']]
    store = STORES[it['restaurant_id']]
    judged = {**p.get('dish_judge', {}), **p.get('concept_judge', {})}
    scores = ', '.join(f'{k} {v:.1f}/3' for k, v in judged.items())
    info = (p.get('model_reason') or '').strip()
    if scores:
        info = (info + '\n' if info else '') + f'모델 판단 점수: {scores}'
    checks = p.get('stored_checks') or []
    return {'restaurant_id': it['restaurant_id'], 'menu_id': it['menu_id'], 'restaurant': it['restaurant_name'],
            'menu': it['menu_name'], 'price': it['price_krw'],
            'delivery_verified': (store.get('delivery') or {}).get('can_deliver_to_reference_address') is True,
            'pending_catalog': it['section'] != 'restaurants', 'evidence': EVIDENCE.get((it['restaurant_id'], it['menu_id']), []),
            'matched': [FIELD.get(c['field'], c['field']) for c in checks if c['state'] == 'match'],
            'unknown': [FIELD.get(c['field'], c['field']) for c in checks if c['state'] == 'unknown'],
            'conflicted': [FIELD.get(c['field'], c['field']) for c in checks if c['state'] not in ('match', 'unknown')],
            'ingredient_match': False, 'ingredient_requested': False, 'general_food_info': info or None}


def make_note(r, budget, party, budget_min=None):
    plan = r['plan']
    said = [d['text'] for d in plan['dishes']] + [f"{FIELD.get(f['field'], f['field'])} 조건" for f in plan['filters']]
    said += [c['text'] for c in plan['concepts']]
    note = ''
    if said: note += '이렇게 이해했어요: ' + ', '.join(dict.fromkeys(said)) + '. '
    if plan['exclude']: note += '제외: ' + ', '.join(plan['exclude']) + '. '
    note = ('[LoRA 해석기' if r['planner'] == 'lora' else '[기본 해석기') + (' · GNN 적용' if r['gnn'] else ' · GNN 미적용') + \
        f" · 14B 개념 채점 {r.get('concept_judge_calls') or 0}회]\n" + note
    if r.get('relaxed_filters'): note += '조건이 너무 엄격해 일부를 완화했어요. '
    if budget: note += f'메뉴 1개 {budget:,}원 이하로 골랐어요. '
    if budget_min: note += f'메뉴 1개 {budget_min:,}원 이상으로 골랐어요. '
    note += '"빨리 나오는", "든든한" 같은 판단은 모델의 일반 지식 추정이니 실제 매장 정보는 확인해 주세요.'
    if party: note += ' 메뉴별 양과 인분은 확인이 필요해요.'
    return note


def run(query, categories, budget, party, budget_min=None, use_lora=True, use_gnn=True):
    text = query + (f' (인원: {party})' if party and party != '혼밥' else ' (혼밥)' if party == '혼밥' else '')
    cat = [it for it in CAT if (not categories or it['category'] in categories)
           and (not budget or (it['price_krw'] is not None and it['price_krw'] <= budget))
           and (not budget_min or (it['price_krw'] is not None and it['price_krw'] >= budget_min))]
    if not cat:
        return {'question': '선택한 음식 종류와 예산에서 확인된 메뉴가 없어요.', 'items': []}, None
    r = recommend(Q, JUDGE, cat, text, gnn=GNN if use_gnn else None, use_lora=use_lora)
    eng = {'model': 'Qwen3-14B NF4', 'planner': r['planner'], 'gnn': r['gnn'], 'judge_calls_14b': r.get('concept_judge_calls'),
           'after_dish_gate': r.get('after_dish_gate')}
    items = [to_item(p) for p in r['picks']]
    if not items:
        q = (r.get('question') or '').strip()
        return {'question': q if q and not q.startswith('추가 확인이 필요하면') else
                '요청에 맞는 메뉴를 찾지 못했어요. 음식 종류나 조건을 조금 바꿔 말해 주세요.', 'items': [], 'engine': eng}, r
    return {'items': items, 'note': make_note(r, budget, party, budget_min), 'engine': eng}, r


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, *a):
        return

    def send_json(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers(); self.wfile.write(data)

    def do_GET(self):
        if self.path == '/api/experiment/session':
            return self.send_json(200, {'token': experiment_token()})
        if self.path == '/api/health':
            return self.send_json(200, {'ok': True, 'engine': 'v5', 'gnn': GNN is not None, 'lora': Q.has_adapter, 'evidence_count': sum(map(len, EVIDENCE.values()))})
        super().do_GET()

    def do_POST(self):
        if self.path == '/api/chat':
            try:
                n = int(self.headers.get('Content-Length', '0'))
                if not 1 <= n <= 65536:
                    raise ValueError('요청 길이를 확인해 주세요.')
                body = json.loads(self.rfile.read(n))
                messages = validate_messages(body.get('messages'))
                selections = body.get('selections', {})
                if not isinstance(selections, dict):
                    raise ValueError('선택한 조건을 확인해 주세요.')
                if not LOCK.acquire(timeout=100):
                    return self.send_json(429, {'error': '다른 요청을 처리하고 있어요. 잠시 후 다시 시도해 주세요.'})
                try:
                    reply = chat_reply(Q, selections, messages)
                finally:
                    LOCK.release()
                return self.send_json(200, reply)
            except (ValueError, TypeError, json.JSONDecodeError):
                return self.send_json(400, {'error': '대화 내용을 확인해 주세요.'})
            except Exception as exc:
                print('chat error', type(exc).__name__, exc, flush=True)
                return self.send_json(500, {'error': '답변을 불러오지 못했어요. 다시 시도해 주세요.'})
        if self.path == '/api/experiment/event':
            try:
                n = int(self.headers.get('Content-Length', '0'))
                if not 1 <= n <= 8192:
                    return self.send_json(400, {'error': 'invalid event'})
                body = json.loads(self.rfile.read(n))
                allowed = {'search_changed', 'category_selected', 'store_opened', 'store_tab_selected',
                           'recommendation_opened', 'recommendation_conditions', 'recommendation_submitted',
                           'recommendation_displayed', 'recommendation_error_displayed', 'recommendation_chosen',
                           'cart_add_clicked', 'cart_added', 'cart_replace_declined', 'cart_replaced',
                           'cart_opened', 'cart_quantity_changed', 'navigation_back',
                           'conversation_started', 'conversation_message', 'conversation_reply', 'conversation_error'}
                event, token, detail = body.get('event'), body.get('token'), body.get('detail', {})
                if event not in allowed or not isinstance(token, str) or not isinstance(detail, dict):
                    return self.send_json(400, {'error': 'invalid event'})
                record_experiment('ui_' + event, session_token=token, client_time=body.get('client_time'), detail=detail)
                return self.send_json(200, {'ok': True})
            except (ValueError, TypeError, json.JSONDecodeError):
                return self.send_json(400, {'error': 'invalid event'})
        if self.path != '/api/recommend':
            return self.send_json(404, {'error': '찾을 수 없습니다.'})
        experiment_session = None
        request_id = uuid.uuid4().hex
        request_started = time.monotonic()
        try:
            n = int(self.headers.get('Content-Length', '0'))
            if not 1 <= n <= 65536:
                return self.send_json(400, {'error': '요청 길이를 확인해 주세요.'})
            body = json.loads(self.rfile.read(n))
            query, cats, budget, party = body.get('query'), body.get('categories') or [], body.get('budget'), body.get('party_size')
            budget_min, use_lora, use_gnn = body.get('budget_min'), body.get('use_lora', True), body.get('use_gnn', True)
            messages = validate_messages(body['messages']) if 'messages' in body else None
            cutoffs = body.get('selection_cutoffs', {})
            if (not isinstance(cutoffs, dict) or any(k not in ('categories', 'budget', 'budget_min', 'party_size')
                    or type(v) is not int or v < 0 or v > len(messages or []) for k, v in cutoffs.items())):
                raise ValueError('조건 변경 순서를 확인해 주세요.')
            if (not isinstance(query, str) or not 1 <= len(query.strip()) <= 240 or not isinstance(cats, list)
                    or any(c not in CATEGORIES for c in cats)
                    or (budget is not None and (type(budget) is not int or not 0 < budget <= 1000000))
                    or (budget_min is not None and (type(budget_min) is not int or not 0 < budget_min <= 1000000))
                    or type(use_lora) is not bool or type(use_gnn) is not bool
                    or (party is not None and party not in ('혼밥', '2명', '3명 이상'))):
                return self.send_json(400, {'error': '입력한 조건을 확인해 주세요.'})
            experiment_session = record_experiment('recommendation_requested', request_id=request_id,
                query=query, categories=cats, budget=budget, budget_min=budget_min, party_size=party,
                use_lora=use_lora, use_gnn=use_gnn)
            if not LOCK.acquire(timeout=100):
                if experiment_session:
                    record_experiment('recommendation_failed', session_file=experiment_session, request_id=request_id, status=429, seconds=round(time.monotonic() - request_started, 3))
                return self.send_json(429, {'error': '다른 요청을 처리하고 있어요. 잠시 후 다시 시도해 주세요.'})
            t0 = time.monotonic()
            try:
                if messages is not None:
                    selections = {'categories': cats, 'budget': budget, 'budget_min': budget_min, 'party_size': party}
                    query, effective = recommendation_request(Q, parse_json, selections, messages, CATEGORIES, cutoffs)
                    cats, budget, budget_min, party = (effective['categories'], effective['budget'],
                                                      effective['budget_min'], effective['party_size'])
                result, raw = run(query.strip(), cats, budget, party, budget_min, use_lora, use_gnn)
            finally:
                LOCK.release()
            sec = round(time.monotonic() - t0, 1)
            if LOG_REQUESTS:
                with LOG.open('a', encoding='utf-8') as fh:
                    fh.write(json.dumps({'t': time.strftime('%F %T'), 'query': query, 'categories': cats, 'budget': budget, 'budget_min': budget_min, 'party': party,
                                         'use_lora': use_lora, 'use_gnn': use_gnn, 'engine': result.get('engine'),
                                         'seconds': sec, 'picks': [i['menu'] for i in result['items']], 'question': result.get('question'),
                                         'plan': raw and raw['plan']}, ensure_ascii=False) + '\n')
            self.send_json(200, result)
            if experiment_session:
                record_experiment('recommendation_response_sent', session_file=experiment_session, request_id=request_id,
                    seconds=round(time.monotonic() - request_started, 3), server_processing_seconds=sec,
                    displayed_candidates_unknown=True, returned_items=[{'restaurant': i['restaurant'], 'menu': i['menu']} for i in result['items']],
                    question=result.get('question'))
        except (ValueError, TypeError, json.JSONDecodeError):
            if experiment_session:
                record_experiment('recommendation_failed', session_file=experiment_session, request_id=request_id, status=400, seconds=round(time.monotonic() - request_started, 3))
            self.send_json(400, {'error': '요청을 해석하지 못했어요. 음식과 취향을 간단히 적어 주세요.'})
        except Exception as exc:
            if experiment_session:
                record_experiment('recommendation_failed', session_file=experiment_session, request_id=request_id, status=500, seconds=round(time.monotonic() - request_started, 3))
            print('recommendation error', type(exc).__name__, exc, flush=True)
            self.send_json(500, {'error': '요청 처리에 실패했어요. 잠시 후 다시 시도해 주세요.'})


class Server(ThreadingHTTPServer):
    daemon_threads = True


if __name__ == '__main__':
    print(f'ready on 127.0.0.1:{PORT}', flush=True)
    Server(('127.0.0.1', PORT), Handler).serve_forever()
