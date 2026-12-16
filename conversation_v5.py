"""Conversation prompts and input validation for the v5 recommendation service."""
import json
import re

MAX_TURNS = 40
MAX_MESSAGE = 400


def validate_messages(value):
    if not isinstance(value, list) or len(value) > MAX_TURNS:
        raise ValueError('대화가 너무 깁니다. 새 대화를 시작해 주세요.')
    result = []
    for item in value:
        if not isinstance(item, dict) or item.get('role') not in ('user', 'assistant'):
            raise ValueError('대화 형식이 올바르지 않습니다.')
        text = item.get('content')
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_MESSAGE:
            raise ValueError('대화 내용을 확인해 주세요.')
        result.append({'role': item['role'], 'content': text.strip()})
    return result


def conversation_text(messages):
    return '\n'.join(('사용자' if m['role'] == 'user' else '도우미') + ': ' + m['content'] for m in messages)


def chat_reply(q, selections, messages):
    system = ('당신은 식사 메뉴를 고르는 대화 도우미다. 선택된 조건과 대화를 참고해 자연스럽고 짧게 답하라. '
              '추천에 중요한 정보가 부족하면 한 번에 질문 하나만 하라. 이미 답한 것을 다시 묻지 마라. '
              '사용자가 언제든 추천 버튼을 누를 수 있으므로 질문에 답하기를 강요하지 마라. '
              '정보가 충분하면 짧게 공감하고 추천 버튼을 눌러도 된다고 알려라. '
              '가게나 메뉴, 가격, 재료 등 확인되지 않은 사실을 지어내거나 추천하지 마라. '
              '알레르기 등은 실제 매장에 확인해야 한다. 사용자가 언급하지 않은 조건을 추측하지 마라. '
              '질문에 답하기 좋은 짧은 선택지 최대 3개를 제공하되 질문이 없으면 빈 배열로 둔다. '
              '추천 결과를 받은 후 사용자가 다른 메뉴나 더 저렴한 메뉴 등 새 추천을 명시적으로 요청하면 '
              'recommend_now를 true로, 그 외에는 false로 둔다. '
              'JSON만 출력한다: {"reply":"답변", "suggestions":["선택지"], "recommend_now":false}')
    user = '현재 선택한 조건: ' + json.dumps(selections, ensure_ascii=False) + '\n대화:\n' + conversation_text(messages)
    raw = q.generate([q.prompt(system, user)], max_new_tokens=200)[0].strip()
    try:
        match = re.search(r'\{.*\}', raw, re.S)
        obj = json.loads(match.group()) if match else {}
    except (ValueError, TypeError):
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    reply = obj.get('reply') if isinstance(obj.get('reply'), str) else (raw if not raw.startswith('{') else '')
    choices = obj.get('suggestions')
    choices = [s.strip() for s in choices if isinstance(s, str) and 0 < len(s.strip()) <= 30][:3] if isinstance(choices, list) else []
    return {'reply': reply.strip()[:MAX_MESSAGE] or '어떤 음식이나 맛이 끌리시나요? 바로 추천받으셔도 좋아요.',
            'suggestions': choices, 'recommend_now': obj.get('recommend_now') is True}


def recommendation_request(q, parse_json, selections, messages, categories, selection_cutoffs=None):
    """Resolve follow-up answers and explicit changes before the existing planner runs."""
    if not any(m['role'] == 'user' for m in messages):
        return '추천', selections.copy()
    system = ('식사 추천 대화를 사용자의 최종 요청으로 정리한다. JSON만 출력한다. '
              '도우미의 질문이나 제안은 사용자가 긍정한 경우에만 반영한다. '
              '사용자가 말하지 않은 조건을 추가하지 말고, 나중에 명시적으로 바꾼 조건은 이전 조건을 대체한다. '
              '네/아니요 같은 답은 직전 질문의 맥락을 이용해 풀어 쓴다. '
              'summary에는 사용자가 실제로 원한 음식과 제외, 상황, 예산 등을 짧은 자연어로 적는다. '
              '처음 선택한 categories, budget, budget_min, party_size의 변경은 사용자가 이후 명시적으로 '
              '변경하거나 해제한 경우에만 changes에 넣는다. 변경이 없으면 changes는 빈 객체다. '
              '각 변경은 {"value":변경값,"evidence":"사용자 발언에서 그대로 복사한 변경 근거"} 형식이다. '
              '조건별 선택 시점보다 이전 대화의 해당 조건은 현재 화면 선택값에 반영되었거나 변경된 과거 정보다. '
              'summary에도 이전에 취소되거나 현재 화면 선택과 충돌하는 과거 조건을 넣지 마라. '
              '선택 시점 이후 사용자가 말한 새로운 조건은 반영한다. '
              'categories 값은 허용 목록 안의 문자열 배열, budget과 budget_min 값은 원 단위 정수 또는 null, '
              'party_size 값은 혼밥, 2명, 3명 이상 또는 null이다. '
              '형식: {"summary":"...", "changes":{}}')
    user = ('처음 선택한 조건: ' + json.dumps(selections, ensure_ascii=False) +
            '\n허용 음식 종류: ' + json.dumps(sorted(categories), ensure_ascii=False) +
            '\n조건별 화면 선택 시점(이 번호 이전의 대화보다 화면 선택이 최신): ' +
            json.dumps(selection_cutoffs or {}, ensure_ascii=False) +
            '\n대화:\n' + '\n'.join(f"{i}: {'사용자' if m['role'] == 'user' else '도우미'}: {m['content']}" for i, m in enumerate(messages)))
    raw = q.generate([q.prompt(system, user)], max_new_tokens=350)[0]
    obj = parse_json(raw) or {}
    summary = obj.get('summary')
    if not isinstance(summary, str) or not summary.strip():
        summary = ' '.join(m['content'] for m in messages if m['role'] == 'user') or '추천'
        return summary[:2000], selections.copy()
    result = selections.copy()
    changes = obj.get('changes')
    changes = changes if isinstance(changes, dict) else {}
    selection_cutoffs = selection_cutoffs or {}
    for key in ('categories', 'budget', 'budget_min', 'party_size'):
        change = changes.get(key)
        if not isinstance(change, dict) or 'value' not in change:
            continue
        evidence, value = change.get('evidence'), change['value']
        cutoff = selection_cutoffs.get(key, 0)
        if not isinstance(evidence, str) or not evidence.strip():
            continue
        evidence = evidence.strip()
        matches = [i for i, m in enumerate(messages) if i >= cutoff and m['role'] == 'user' and evidence in m['content']]
        if len(evidence) == 1:
            matches = [i for i in matches if messages[i]['content'].strip() == evidence and i > 0 and messages[i - 1]['role'] == 'assistant']
        if not matches:
            continue
        if key == 'categories':
            valid = isinstance(value, list) and all(isinstance(c, str) and c in categories for c in value)
        elif key in ('budget', 'budget_min'):
            valid = value is None or (type(value) is int and 0 < value <= 1000000)
        else:
            valid = value in (None, '혼밥', '2명', '3명 이상')
        if valid:
            result[key] = value
    return summary.strip()[:2000], result
