"""Compare base v5 planner (prompt + guards) vs our planner LoRA on the 73 held-out test requests.

Gold = converted hand-drafted intents (data/planner_lora_v1/test.jsonl). Gold drafts were not independently
verified, so treat scores as agreement with the team's intended interpretation.
Usage: python eval_planner.py ADAPTER_DIR OUT_JSON
"""
import json
import os
import sys
from pathlib import Path

from judge_common import Qwen
from qwen_judge_v5 import ROOT, Judge, make_plan, norm


def prf(pred, gold, match):
    tp_p = sum(any(match(p, g) for g in gold) for p in pred)
    tp_g = sum(any(match(p, g) for p in pred) for g in gold)
    return tp_p, len(pred), tp_g, len(gold)


def fuzzy(a, b):
    a, b = norm(a), norm(b)
    return bool(a) and bool(b) and (a in b or b in a)


def score(rows):
    agg = {k: [0, 0, 0, 0] for k in ('dishes', 'exclude', 'filters')}
    exact_filters = empty_ok = 0
    for r in rows:
        p, g = r['pred'], r['gold']
        parts = {
            'dishes': prf([d['text'] for d in p['dishes']], [d['text'] for d in g['dishes']], fuzzy),
            'exclude': prf(p['exclude'], g['exclude'], fuzzy),
            'filters': prf([(f['field'], f['op'], f['value']) for f in p['filters']],
                           [(f['field'], f['op'], f['value']) for f in g['filters']], lambda a, b: a == b),
        }
        for k, v in parts.items():
            agg[k] = [a + b for a, b in zip(agg[k], v)]
        exact_filters += {(f['field'], f['op'], json.dumps(f['value'])) for f in p['filters']} == \
                         {(f['field'], f['op'], json.dumps(f['value'])) for f in g['filters']}
    out = {}
    for k, (tpp, np_, tpg, ng) in agg.items():
        P = tpp / np_ if np_ else 1.0; R = tpg / ng if ng else 1.0
        out[k] = {'precision': round(P, 3), 'recall': round(R, 3), 'f1': round(2 * P * R / (P + R), 3) if P + R else 0, 'pred': np_, 'gold': ng}
    out['filters_exact_match_rate'] = round(exact_filters / len(rows), 3)
    out['json_ok_rate'] = round(sum(r['json_ok'] for r in rows) / len(rows), 3)
    out['avg_concepts'] = round(sum(len(r['pred']['concepts']) for r in rows) / len(rows), 2)
    return out


def main():
    adapter, out_path = sys.argv[1], Path(sys.argv[2])
    test = [json.loads(x) for x in (ROOT / os.environ.get('PLANNER_DATA', 'data/planner_lora_v1') / 'test.jsonl').read_text(encoding='utf-8').splitlines()]
    q = Qwen(adapter=adapter); judge = Judge(q)
    res = {'base': [], 'lora': []}
    for i, t in enumerate(test, 1):
        _, praw, plan = make_plan(q, judge, t['input'])
        res['lora'].append({'id': t['id'], 'input': t['input'], 'gold': t['plan'], 'pred': plan, 'json_ok': praw is not None})
        with q.model.disable_adapter():
            q.has_adapter = False
            _, braw, bplan = make_plan(q, judge, t['input'])
            q.has_adapter = True
        res['base'].append({'id': t['id'], 'input': t['input'], 'gold': t['plan'], 'pred': bplan, 'json_ok': braw is not None})
        print(i, t['input'], '| lora', [(f['field'], f['value']) for f in plan['filters']], plan['dishes'], plan['exclude'],
              '| base', [(f['field'], f['value']) for f in bplan['filters']], bplan['dishes'], bplan['exclude'], flush=True)
    summary = {k: score(v) for k, v in res.items()}
    out_path.write_text(json.dumps({'adapter': adapter, 'summary': summary, 'rows': res}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
