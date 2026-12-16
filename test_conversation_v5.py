import json
import unittest

from conversation_v5 import chat_reply, recommendation_request, validate_messages


class FakeQ:
    def __init__(self, response):
        self.response = response

    def prompt(self, system, user):
        return user

    def generate(self, prompts, **kwargs):
        return [self.response]


class ConversationTest(unittest.TestCase):
    def setUp(self):
        self.selections = {'categories': ['한식'], 'budget': 15000, 'budget_min': None, 'party_size': '혼밥'}
        self.messages = [{'role': 'assistant', 'content': '예산을 2만원으로 바꿀까요?'},
                         {'role': 'user', 'content': '네, 2만원으로 바꿔 주세요'}]

    def resolve(self, obj):
        return recommendation_request(FakeQ(json.dumps(obj, ensure_ascii=False)), json.loads,
                                      self.selections, self.messages, {'한식', '피자'})

    def test_initial_selections_are_preserved_without_changes(self):
        _, result = self.resolve({'summary': '따뜻한 식사', 'changes': {}})
        self.assertEqual(result, self.selections)

    def test_explicit_change_requires_user_evidence(self):
        _, result = self.resolve({'summary': '2만원 이하 식사', 'changes': {
            'budget': {'value': 20000, 'evidence': '2만원으로'},
            'categories': {'value': ['피자'], 'evidence': '피자'},
        }})
        self.assertEqual(result['budget'], 20000)
        self.assertEqual(result['categories'], ['한식'])

    def test_invalid_model_output_falls_back_to_user_words(self):
        summary, result = recommendation_request(FakeQ('{}'), json.loads, self.selections,
                                                 self.messages, {'한식'})
        self.assertEqual(summary, '네, 2만원으로 바꿔 주세요')
        self.assertEqual(result, self.selections)

    def test_assistant_question_alone_is_not_a_user_request(self):
        summary, result = recommendation_request(FakeQ('{}'), json.loads, self.selections,
                                                 [self.messages[0]], {'한식'})
        self.assertEqual(summary, '추천')
        self.assertEqual(result, self.selections)

    def test_newer_screen_choice_wins_over_earlier_dialogue(self):
        model = FakeQ(json.dumps({'summary': '식사', 'changes': {
            'budget': {'value': 20000, 'evidence': '2만원으로'},
        }}, ensure_ascii=False))
        _, result = recommendation_request(model, json.loads, self.selections, self.messages,
                                           {'한식'}, {'budget': len(self.messages)})
        self.assertEqual(result['budget'], 15000)

    def test_chat_returns_options_and_recommendation_intent(self):
        model = FakeQ('{"reply":"다시 찾아볼게요", "suggestions":["한식", "양식"], "recommend_now":true}')
        result = chat_reply(model, {}, self.messages)
        self.assertEqual(result['suggestions'], ['한식', '양식'])
        self.assertTrue(result['recommend_now'])

    def test_short_answer_can_change_a_condition_after_a_question(self):
        model = FakeQ(json.dumps({'summary': '2만원 이하', 'changes': {
            'budget': {'value': 20000, 'evidence': '네'},
        }}, ensure_ascii=False))
        messages = [{'role': 'assistant', 'content': '예산을 2만원으로 바꿀까요?'}, {'role': 'user', 'content': '네'}]
        _, result = recommendation_request(model, json.loads, self.selections, messages, {'한식'})
        self.assertEqual(result['budget'], 20000)

    def test_message_validation(self):
        with self.assertRaises(ValueError):
            validate_messages([{'role': 'system', 'content': 'test'}])
        with self.assertRaises(ValueError):
            validate_messages([{'role': 'user', 'content': 'x' * 401}])


if __name__ == '__main__':
    unittest.main()
