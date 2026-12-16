"""v5: planner -> stored-attribute filters -> model JUDGES real menus (0..3) -> ranker.

Differences from v4 (no per-expression rule dictionaries):
  * Planner must quote the user's words (evidence) for every dish / filter / concept;
    code only checks the quote is really in the request. No cue/stopword lists.
  * Dish identity ("치킨", "전복이 든 리조또") is judged per real menu by the model
    (with the auto dish_class as context) instead of substring search.
  * Unstored concepts ("빨리 나오는", "든든한", "속 편한") are judged per real menu
    from general knowledge; the score is a general estimate, never stored as fact.
  * Judgments are cached on disk per (question, menu) so repeated concepts are free.
  * Ranker only picks ids and writes a one-line general reason; stored facts are
    written by code.
"""
import difflib
import hashlib
import json
import re
import os
import time

from judge_common import ROOT, menu_card, parse_json

TASTE = {'sweet', 'sour', 'bitter', 'spicy', 'umami', 'salt', 'fatty'}
NUTRI = {'kcal', 'carb', 'protein', 'fat'}
CACHE = ROOT / 'data/judge_cache_v5.jsonl'
DISH_GATE = 1.8      # expected score (0..3) a menu needs to count as the requested dish
PREFILTER_K = 400    # concept judging covers every survivor (379 menus max); trial2 capped at 40 by ID order = bug

PLANNER = '''당신은 음식 요청 해석기다. 메뉴를 추천하지 말고 JSON만 출력한다.
모든 항목에는 evidence로 사용자 요청 문장에서 그대로 복사한 짧은 구절을 넣는다. 요청에 없는 조건은 만들지 않는다.
- dishes: 사용자가 직접 말한 음식 종류 또는 재료. 각각 따로 쓰고 type을 붙인다.
    type "dish" = 음식 종류(치킨, 피자, 볶음밥, 죽, 빵, 정식 등), type "ingredient" = 들어가야 하는 재료/구성(전복, 치즈, 채소, 나물 등).
    맛·식감 수식어는 빼고 음식만 쓴다. 여러 음식 종류를 말하면(파스타와 피자) 그중 하나면 된다는 뜻이다. 없으면 [].
- exclude: 사용자가 원하지 않는다고 말한 음식 종류(예: "커피만 추천하진 마" -> 커피, "튀김은 말고" -> 튀김). 없으면 [].
- filters: 사용자가 그 속성 자체를 직접 말한 경우만(맵다/달다/따뜻하다/국물/가격/단백질 등). 증상·상황·기분에서 추론한 것은 filters가 아니라 concepts에 넣는다.
    부정/제외 표현을 filters로 뒤집어 쓰지 마라. food_type은 음료·디저트·식사·술·안주를 직접 말했을 때만.
    field: spicy,sweet,sour,bitter,umami,salt,fatty (0~5, op min/max), temp (hot/cold/room, eq), broth (none/little/brothy, eq),
           food_type (meal/dessert/beverage/alcohol/snack/side, eq), price_krw (원 단위 정수, op max), protein/carb/kcal/fat (high/med/low, eq)
    맵지 않음 -> spicy max 1, 매운 -> spicy min 3, 국물 있는 -> broth eq brothy, 국물 없는 -> broth eq none.
- concepts: 저장되지 않은 조건(조리/제공 속도, 포만감, 소화, 바삭함, 양, 분위기, 건강 등). 짧은 한국어 구절로. weight 1~3(중요도).
  concept text는 "원하는 음식의 성질"로 쓴다. 사용자의 상태를 그대로 옮기지 말고, 그 상태에서 원할 음식으로 바꿔 쓴다(evidence는 원문 그대로).
- priority: 조건을 중요한 순서로.
형식: {"dishes":[{"text":"...","type":"dish","evidence":"..."}],"exclude":[{"text":"...","evidence":"..."}],"filters":[{"field":"...","op":"...","value":0,"evidence":"..."}],"concepts":[{"text":"...","weight":2,"evidence":"..."}],"priority":["..."]}'''

JUDGE_SYS = '너는 음식 분류 판정기다. 질문에 0, 1, 2, 3 중 숫자 하나만 답한다.'
# The menu comes first, the question last; no concrete few-shot examples (they leaked
# into scores in trial1: every 치킨 got 3 for "빵").
DISH_Q = '''{card}

질문: 이 메뉴 자체가 "{x}"인가?
3 = 그렇다 / 2 = 대체로 그렇다 / 1 = 관련 재료만 있거나 다른 종류의 음식이다 / 0 = 아니다'''

ING_Q = '''{card}

질문: 이 메뉴에 "{x}"이(가) 들어가는가?
3 = 메뉴명이나 설명상 분명히 들어간다 / 2 = 이 음식에는 일반적으로 들어간다 / 1 = 불확실하다 / 0 = 들어가지 않는다'''

KIND_Q = '''질문: "{c}"는 "{x}"에 속하는 음식 종류인가? (같은 종류이거나 그 하위 종류면 그렇다)
3 = 그렇다 / 2 = 대체로 그렇다 / 1 = 관련은 있지만 다른 종류다 / 0 = 아니다'''

DRINK_Q = '''사용자 요청: "{x}"

질문: 이 사람은 음료(커피·차·주스·스무디 등)나 디저트를 원하는가? 끼니나 먹을 음식을 원하면 0이다.
3 = 분명히 원한다 / 2 = 원하는 편 / 1 = 별로 / 0 = 아니다'''
NON_MEAL = ('음료', '디저트')


CONCEPT_Q = '''{card}

질문: 일반적인 음식 지식으로 볼 때, 이 메뉴는 "{x}" 음식에 얼마나 해당하는가? (이 매장의 실제 사정은 모름)
3 = 매우 그렇다 / 2 = 그런 편 / 1 = 별로 / 0 = 아니다'''

FIELD_KO = {'spicy': '매운맛', 'sweet': '단맛', 'sour': '신맛', 'bitter': '쓴맛', 'umami': '감칠맛', 'salt': '짠맛',
            'fatty': '기름진 정도', 'temp': '온도', 'broth': '국물', 'food_type': '음식 유형', 'price_krw': '가격',
            'protein': '단백질', 'carb': '탄수화물', 'kcal': '열량', 'fat': '지방'}
VAL_KO = {'hot': '따뜻함', 'cold': '차가움', 'room': '상온', 'none': '없음', 'little': '적음', 'brothy': '많음',
          'meal': '식사', 'dessert': '디저트', 'beverage': '음료', 'alcohol': '술', 'snack': '간식', 'side': '곁들임',
          'high': '높음', 'med': '보통', 'low': '낮음'}
FILTER_Q = '''사용자 표현: "{ev}"
질문: 이 표현이 음식의 "{cond}" 조건을 직접 말하는가?
3 = 분명히 그렇다 / 2 = 대체로 그렇다 / 1 = 간접적이다 / 0 = 아니다'''


def describe(f):
    v = f['value']
    if f['op'] == 'eq': return f"{FIELD_KO[f['field']]} {VAL_KO.get(v, v)}"
    if f['field'] == 'price_krw': return f'가격 {v}원 이하'
    return f"{FIELD_KO[f['field']]} {'최대' if f['op'] == 'max' else '최소'} {v}/5"


RANKER = '''음식 추천가다. 사용자 요청과 후보 목록(이미 조건을 통과한 실제 메뉴)을 보고 최대 3개를 고른다.
judge 점수는 모델의 일반적 추정(0~3)이지 사실이 아니다. 목록에 없는 사실(재료, 양, 시간)을 지어내지 마라.
reason에는 요청과 연결되는 이유를 한 문장으로, 일반 추정이면 "일반적으로"라고 쓴다. '점수', 'judge', '평가받은' 같은 말은 쓰지 마라. 요청에 맞지 않는 후보는 고르지 마라.
형식: {"picks":[{"id":"001","reason":"..."}],"question":"추가 확인이 필요하면 한 문장, 아니면 빈 문자열"}'''


def norm(s):
    return re.sub(r'\s+', '', s or '')


def grounded(ev, request):
    """Quote must (almost) appear in the request; tolerates a 1-char typo like 드든한/든든한."""
    if not isinstance(ev, str) or not ev.strip(): return False
    e, r = norm(ev), norm(request)
    if e in r: return True
    m = difflib.SequenceMatcher(None, e, r).find_longest_match(0, len(e), 0, len(r))
    window = r[max(0, m.b - m.a): m.b - m.a + len(e)]
    return len(e) >= 2 and difflib.SequenceMatcher(None, e, window).ratio() >= 0.75


def valid_filter(f):
    field, op, val = f.get('field'), f.get('op'), f.get('value')
    if field in TASTE: return op in ('min', 'max') and type(val) is int and 0 <= val <= 5
    if field == 'price_krw': return op == 'max' and type(val) is int and val > 0
    if field in NUTRI: return op == 'eq' and val in ('low', 'med', 'high')
    if field == 'temp': return op == 'eq' and val in ('hot', 'cold', 'room')
    if field == 'broth': return op == 'eq' and val in ('none', 'little', 'brothy')
    if field == 'food_type': return op == 'eq' and val in ('meal', 'dessert', 'beverage', 'alcohol', 'snack', 'side')
    return False


def won(text):
    """Generic Korean money parser used only to check the planner's price value."""
    m = re.search(r'(\d[\d,.]*)\s*(만|천)?\s*원', text or '')
    if not m: return None
    return int(float(m.group(1).replace(',', '')) * {'만': 10000, '천': 1000, None: 1}[m.group(2)])


def clean_plan(request, plan):
    out = {'dishes': [], 'exclude': [], 'filters': [], 'concepts': [], 'priority': plan.get('priority', []), 'dropped': []}
    for d in plan.get('dishes') or []:
        if isinstance(d, dict) and isinstance(d.get('text'), str) and grounded(d.get('evidence'), request):
            out['dishes'].append({'text': d['text'], 'type': 'ingredient' if d.get('type') == 'ingredient' else 'dish'})
        else:
            out['dropped'].append({'dish': d, 'reason': '근거 구절 없음'})
    for e in plan.get('exclude') or []:
        if isinstance(e, dict) and isinstance(e.get('text'), str) and grounded(e.get('evidence'), request):
            out['exclude'].append(e['text'])
        else:
            out['dropped'].append({'exclude': e, 'reason': '근거 구절 없음'})
    for f in plan.get('filters') or []:
        if not isinstance(f, dict) or not valid_filter(f):
            out['dropped'].append({'filter': f, 'reason': '형식 오류'}); continue
        if not grounded(f.get('evidence'), request):
            out['dropped'].append({'filter': f, 'reason': '근거 구절 없음'}); continue
        if f['field'] == 'price_krw':
            w = won(f['evidence']) or won(request)
            if w: f = {**f, 'value': w}
        out['filters'].append(f)
    # Two different required values for one field contradict each other -> keep neither.
    seen = {}
    for f in out['filters']:
        seen.setdefault((f['field'], f['op']), set()).add(json.dumps(f['value']))
    bad = {k for k, v in seen.items() if len(v) > 1}
    for f in [f for f in out['filters'] if (f['field'], f['op']) in bad]:
        out['filters'].remove(f); out['dropped'].append({'filter': f, 'reason': '같은 속성에 서로 다른 필수값'})
    for c in plan.get('concepts') or []:
        if isinstance(c, dict) and isinstance(c.get('text'), str) and grounded(c.get('evidence'), request):
            w = c.get('weight') if c.get('weight') in (1, 2, 3) else 2
            out['concepts'].append({'text': c['text'], 'weight': w})
        else:
            out['dropped'].append({'concept': c, 'reason': '근거 구절 없음'})
    return out


def attr(it, field):
    a = it['attributes']
    if field in TASTE: return a['taste'].get(field)
    if field in NUTRI: return a['nutrition'].get(field)
    if field == 'broth': return next((v[6:] for v in a['texture'] if v.startswith('broth:')), None)
    if field == 'temp': return a.get('temp')
    if field == 'food_type': return a.get('food_type')
    if field == 'price_krw': return it.get('price_krw')


def apply_filters(cat, filters):
    keep = []
    for it in cat:
        checks, bad = [], False
        for f in filters:
            v = attr(it, f['field'])
            if v in (None, 'unknown', 'not_applicable'):
                checks.append({'field': f['field'], 'state': 'unknown'})
                if f['field'] == 'price_krw': bad = True
                continue
            ok = v == f['value'] if f['op'] == 'eq' else v <= f['value'] if f['op'] == 'max' else v >= f['value']
            checks.append({'field': f['field'], 'actual': v, 'state': 'match' if ok else 'conflict'})
            bad |= not ok
        if not bad:
            keep.append({'item': it, 'checks': checks})
    return keep


class Judge:
    def __init__(self, q):
        self.q = q
        self.cache = {}
        if CACHE.exists():
            for line in CACHE.read_text(encoding='utf-8').splitlines():
                r = json.loads(line); self.cache[r['key']] = r
        self.hits = self.misses = 0

    def run(self, kind, text, items):
        tmpl = {'dish': DISH_Q, 'ingredient': ING_Q, 'concept': CONCEPT_Q}[kind]
        keys, todo = [], []
        for it in items:
            k = hashlib.sha1(f'{kind}|{text}|{it["id"]}|{it["menu_name"]}'.encode()).hexdigest()[:16]
            keys.append(k)
            if k in self.cache: self.hits += 1
            else: todo.append((k, it)); self.misses += 1
        if todo:
            prompts = [self.q.prompt(JUDGE_SYS, tmpl.format(card=menu_card(it), x=text), prefix='답: ') for _, it in todo]
            scores = self.q.score03(prompts)
            with CACHE.open('a', encoding='utf-8') as fh:
                for (k, it), (ev, p) in zip(todo, scores):
                    r = {'key': k, 'kind': kind, 'text': text, 'id': it['id'], 'menu': it['menu_name'], 'score': ev, 'probs': p}
                    self.cache[k] = r; fh.write(json.dumps(r, ensure_ascii=False) + '\n')
        return [self.cache[k]['score'] for k in keys]

    def is_cached(self, kind, text, it):
        return hashlib.sha1(f'{kind}|{text}|{it["id"]}|{it["menu_name"]}'.encode()).hexdigest()[:16] in self.cache

    def run_text(self, kind, keytext, user):
        k = hashlib.sha1(f'{kind}|{keytext}'.encode()).hexdigest()[:16]
        if k not in self.cache:
            self.misses += 1
            ev, p = self.q.score03([self.q.prompt(JUDGE_SYS, user, prefix='답: ')])[0]
            r = {'key': k, 'kind': kind, 'text': keytext, 'score': ev, 'probs': p}
            self.cache[k] = r
            with CACHE.open('a', encoding='utf-8') as fh: fh.write(json.dumps(r, ensure_ascii=False) + '\n')
        else:
            self.hits += 1
        return self.cache[k]['score']

    def run_kind(self, cls, x):
        k = hashlib.sha1(f'kind|{cls}|{x}'.encode()).hexdigest()[:16]
        if k not in self.cache:
            self.misses += 1
            ev, p = self.q.score03([self.q.prompt(JUDGE_SYS, KIND_Q.format(c=cls, x=x), prefix='답: ')])[0]
            r = {'key': k, 'kind': 'kind', 'text': x, 'class': cls, 'score': ev, 'probs': p}
            self.cache[k] = r
            with CACHE.open('a', encoding='utf-8') as fh: fh.write(json.dumps(r, ensure_ascii=False) + '\n')
        else:
            self.hits += 1
        return self.cache[k]['score']


def kind_ok(judge, x, item):
    """Second check for dish-gate passers, using the menu's auto dish_class.
    Veto only when the two are unrelated in BOTH directions:
    피자 vs 빵 -> veto; 덮밥 vs 볶음밥 -> veto; 브런치 vs 오믈렛 (오믈렛 is a kind of 브런치) -> keep."""
    c = item.get('dish_class')
    if not c or norm(x) in norm(c) or norm(c) in norm(x):
        return True, None
    s = max(judge.run_kind(c, x), judge.run_kind(x, c))
    return s >= DISH_GATE, s


LORA_SYSTEM_FILE = ROOT / os.environ.get('PLANNER_DATA', 'data/planner_lora_v1') / 'system.txt'


def clean_plan_lora(plan):
    """Trained planner output: format checks only (no evidence quotes in its schema)."""
    out = {'dishes': [], 'exclude': [], 'filters': [], 'concepts': [], 'priority': [], 'dropped': [], 'question': plan.get('question') or ''}
    for d in plan.get('dishes') or []:
        if isinstance(d, dict) and isinstance(d.get('text'), str):
            out['dishes'].append({'text': d['text'], 'type': 'ingredient' if d.get('type') == 'ingredient' else 'dish'})
    out['exclude'] = [e for e in plan.get('exclude') or [] if isinstance(e, str)]
    for f in plan.get('filters') or []:
        (out['filters'] if isinstance(f, dict) and valid_filter(f) else out['dropped']).append(f)
    for c in plan.get('concepts') or []:
        if isinstance(c, dict) and isinstance(c.get('text'), str):
            out['concepts'].append({'text': c['text'], 'weight': c.get('weight') if c.get('weight') in (1, 2, 3) else 2})
    return out


def make_plan(q, judge, request, use_lora=None):
    if use_lora is None: use_lora = q.has_adapter
    if use_lora and q.has_adapter:
        raw = q.generate([q.prompt(LORA_SYSTEM_FILE.read_text(encoding='utf-8'), request)], max_new_tokens=400, use_adapter=True)[0]
        plan_raw = parse_json(raw)
        return raw, plan_raw, clean_plan_lora(plan_raw or {})
    raw = q.generate([q.prompt(PLANNER, '사용자 요청: ' + request)], max_new_tokens=500)[0]
    plan_raw = parse_json(raw)
    plan = clean_plan(request, plan_raw or {})
    # Generic semantic check of each filter's quote (no per-expression rules):
    # e.g. "치즈가 많은" -> broth brothy is rejected here.
    for f in list(plan['filters']):
        if f['field'] == 'price_krw': continue
        sc = judge.run_text('filter', f"{f['evidence']}|{describe(f)}", FILTER_Q.format(ev=f['evidence'], cond=describe(f)))
        f['evidence_check'] = sc
        if sc < DISH_GATE:
            plan['filters'].remove(f); plan['dropped'].append({'filter': f, 'reason': '표현이 해당 속성을 뜻하지 않음(모델 확인)'})
    return raw, plan_raw, plan


def recommend(q, judge, cat, request, gnn=None, use_lora=None):
    t0 = time.monotonic()
    if use_lora is None: use_lora = q.has_adapter
    use_lora = bool(use_lora and q.has_adapter)
    raw, plan_raw, plan = make_plan(q, judge, request, use_lora)
    def gate(cands):
        """Dish types are alternatives (OR); ingredients are all required (AND); excludes remove."""
        dtexts = [d['text'] for d in plan['dishes'] if d['type'] == 'dish']
        for d in dtexts:
            sc = judge.run('dish', d, [c['item'] for c in cands])
            for c, s_ in zip(cands, sc): c.setdefault('dish', {})[d] = s_
        if dtexts:
            kept = []
            for c in cands:
                for d in sorted(dtexts, key=lambda d: -c['dish'][d]):
                    if c['dish'][d] < DISH_GATE: break
                    ok, ks = kind_ok(judge, d, c['item'])
                    if ks is not None: c.setdefault('kind', {})[d] = ks
                    if ok: kept.append(c); break
            cands = kept
        for d in [d['text'] for d in plan['dishes'] if d['type'] == 'ingredient']:
            sc = judge.run('ingredient', d, [c['item'] for c in cands])
            for c, s_ in zip(cands, sc): c.setdefault('dish', {})[d] = s_
            cands = [c for c in cands if c['dish'][d] >= DISH_GATE]
        for x in plan['exclude']:
            sc = judge.run('dish', x, [c['item'] for c in cands])
            cands = [c for c, s_ in zip(cands, sc) if s_ < DISH_GATE]
        return cands

    cands = apply_filters(cat, plan['filters'])
    n_after_filter = len(cands)
    cands = gate(cands)
    relaxed = []
    if not cands:
        # Nothing satisfies every stored-attribute filter. Stored taste/nutrition are hand
        # estimates, so relax non-price filters into soft preferences and say so.
        relaxed = [f for f in plan['filters'] if f['field'] != 'price_krw']
        if relaxed:
            hard = [f for f in plan['filters'] if f['field'] == 'price_krw']
            cands = []
            for c in apply_filters(cat, hard):
                soft = apply_filters([c['item']], relaxed)
                c['checks'] = c['checks'] + (soft[0]['checks'] if soft else
                              [{'field': f['field'], 'state': 'conflict'} for f in relaxed])
                cands.append(c)
            cands = gate(cands)
    # cheap pre-order before concept judging
    def base(c):
        return sum(c.get('dish', {}).values()) + 0.3 * sum(x['state'] == 'match' for x in c['checks']) \
               - 1.0 * sum(x['state'] == 'conflict' for x in c['checks']) \
               - 0.5 * sum(x['state'] == 'unknown' for x in c['checks'])
    cands.sort(key=lambda c: (-base(c), c['item']['id']))
    pool = cands[:PREFILTER_K] if plan['concepts'] else cands
    # model check: unless the request wants a drink/dessert (or names a dish), drinks/desserts are not meals
    wants_drink = judge.run_text('drink', request, DRINK_Q.format(x=request))
    meal_only = wants_drink < 1.5 and not plan['dishes']
    if meal_only and any(c['item'].get('dish_group') not in NON_MEAL for c in pool):
        pool = [c for c in pool if c['item'].get('dish_group') not in NON_MEAL]
    judge_calls, sources = 0, {}
    for cpt in plan['concepts']:
        items = [c['item'] for c in pool]
        if gnn is not None and not all(judge.is_cached('concept', cpt['text'], it) for it in items):
            from gnn_helper import judge_with_gnn
            sc, src, n = judge_with_gnn(judge, gnn, cpt['text'], items)
        else:
            n = sum(not judge.is_cached('concept', cpt['text'], it) for it in items)  # cache hits cost no 14B call
            sc = judge.run('concept', cpt['text'], items); src = ['14b'] * len(items)
        judge_calls += n
        for c, s_, so in zip(pool, sc, src):
            c.setdefault('concept', {})[cpt['text']] = s_; c.setdefault('source', {})[cpt['text']] = so
    w = {c['text']: c['weight'] for c in plan['concepts']}
    def total(c):
        return base(c) + sum(w[k] * v for k, v in c.get('concept', {}).items())
    pool.sort(key=lambda c: (-total(c), c['item']['id']))
    # diversity: at most 2 per restaurant in the shortlist
    short, per, perc = [], {}, {}
    for c in pool:
        r = c['item']['restaurant_id']; dc = c['item'].get('dish_class') or c['item']['id']
        if per.get(r, 0) >= 2 or perc.get(dc, 0) >= 2: continue
        per[r] = per.get(r, 0) + 1; perc[dc] = perc.get(dc, 0) + 1; short.append(c)
        if len(short) == 8: break
    picks, ranker_raw, question, rejected = [], '', '', []
    if short:
        brief = [{'id': c['item']['id'], 'menu': c['item']['menu_name'], 'restaurant': c['item']['restaurant_name'],
                  'dish_class': c['item'].get('dish_class'), 'description': c['item']['description'],
                  'price': c['item']['price_krw'], 'judge': {**c.get('dish', {}), **c.get('concept', {})}} for c in short]
        ranker_raw = q.generate([q.prompt(RANKER, f'사용자 요청: {request}\n후보: {json.dumps(brief, ensure_ascii=False)}')], max_new_tokens=400)[0]
        rp = parse_json(ranker_raw) or {}
        question = rp.get('question') or ''
        ok = {c['item']['id']: c for c in short}
        for p in rp.get('picks') or []:
            try: pid = f"{int(str(p.get('id'))):03}"
            except (ValueError, TypeError): rejected.append(p); continue
            if pid not in ok or any(x['id'] == pid for x in picks): rejected.append(p); continue
            c = ok[pid]
            picks.append({'id': pid, 'menu': c['item']['menu_name'], 'restaurant': c['item']['restaurant_name'],
                          'dish_class': c['item'].get('dish_class'), 'price': c['item']['price_krw'],
                          'stored_checks': c['checks'], 'dish_judge': c.get('dish', {}),
                          'concept_judge': c.get('concept', {}), 'concept_source': c.get('source', {}), 'model_reason': p.get('reason', '')})
            if len(picks) == 3: break
        if not picks:  # ranker failed: fall back to top of the judged order, labelled as such
            for c in short[:3]:
                picks.append({'id': c['item']['id'], 'menu': c['item']['menu_name'], 'restaurant': c['item']['restaurant_name'],
                              'dish_class': c['item'].get('dish_class'), 'price': c['item']['price_krw'],
                              'stored_checks': c['checks'], 'dish_judge': c.get('dish', {}),
                              'concept_judge': c.get('concept', {}), 'model_reason': '(랭커 실패: 점수 순 대체)'})
    return {'request': request, 'planner': 'lora' if use_lora else 'base', 'planner_raw': raw, 'planner_parsed_ok': plan_raw is not None, 'plan': plan,
            'wants_drink': wants_drink, 'meal_only': meal_only, 'gnn': gnn is not None, 'concept_judge_pool': len(pool), 'concept_judge_calls': judge_calls,
            'after_filter': n_after_filter, 'after_dish_gate': len(cands), 'relaxed_filters': relaxed,
            'shortlist': [{'id': c['item']['id'], 'menu': c['item']['menu_name'], 'dish': c.get('dish', {}), 'kind': c.get('kind', {}),
                           'concept': c.get('concept', {})} for c in short],
            'ranker_raw': ranker_raw, 'rejected': rejected, 'picks': picks, 'question': question,
            'seconds': round(time.monotonic() - t0, 1)}
