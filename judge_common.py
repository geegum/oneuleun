"""Shared helpers for the v5 judge pipeline (inference only, base Qwen3-14B NF4, no LoRA).

Key idea: the model never invents menu names. It either
  (a) labels a real menu (dish_class, short generation), or
  (b) scores a real menu against a concept with ONE forward pass, reading the
      probabilities of the next token being 0/1/2/3 (no JSON, no truncation).
"""
import contextlib
import json
import os
import re
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from catalog import ROOT, CATALOG, rows

MODEL14 = Path(os.environ.get('QWEN_MODEL_PATH', str(ROOT / 'models/qwen3-14b-nf4'))).expanduser()
DISH_CLASS = ROOT / 'data/dish_class_v1/dish_class.json'


def load_catalog():
    data = json.loads(CATALOG.read_text(encoding='utf-8'))
    original = {(r['id'], m['id']): m for s in ('restaurants', 'candidates_pending_verification')
                for r in data[s] for m in r.get('menus', [])}
    cat = rows()
    for it in cat:
        it['description'] = original[(it['restaurant_id'], it['menu_id'])].get('description') or ''
        it['category'] = it['line'].split('|')[2]
    if DISH_CLASS.exists():
        dc = json.loads(DISH_CLASS.read_text(encoding='utf-8'))['labels']
        for it in cat:
            it['dish_class'] = dc.get(it['id'], {}).get('dish_class')
            it['dish_group'] = dc.get(it['id'], {}).get('group')
    return cat


class Qwen:
    def __init__(self, path=MODEL14, adapter=None):
        self.tok = AutoTokenizer.from_pretrained(path, local_files_only=True)
        self.tok.padding_side = 'left'
        if self.tok.pad_token is None:
            self.tok.pad_token = self.tok.eos_token
        self.model = AutoModelForCausalLM.from_pretrained(
            path, device_map={'': 0}, torch_dtype=torch.bfloat16,
            attn_implementation='sdpa', local_files_only=True).eval()
        self.has_adapter = False
        if adapter:
            from peft import PeftModel
            self.model = PeftModel.from_pretrained(self.model, adapter).eval()
            self.has_adapter = True
        self.digit_ids = [self.tok.convert_tokens_to_ids(str(d)) for d in range(4)]

    def prompt(self, system, user, prefix=''):
        text = self.tok.apply_chat_template(
            [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False)
        return text + prefix

    def _ctx(self, use_adapter):
        # adapter (if loaded) is used only when asked; judge/ranker run the base model
        if self.has_adapter and not use_adapter:
            return self.model.disable_adapter()
        return contextlib.nullcontext()

    @torch.inference_mode()
    def generate(self, prompts, max_new_tokens=600, batch=8, use_adapter=False):
      with self._ctx(use_adapter):
            out = []
            for i in range(0, len(prompts), batch):
                enc = self.tok(prompts[i:i + batch], return_tensors='pt', padding=True).to('cuda')
                g = self.model.generate(**enc, max_new_tokens=max_new_tokens, do_sample=False,
                                        temperature=None, top_k=None, top_p=None,
                                        pad_token_id=self.tok.pad_token_id)
                out += self.tok.batch_decode(g[:, enc['input_ids'].shape[1]:], skip_special_tokens=True)
            return out

    @torch.inference_mode()
    def score03(self, prompts, batch=16):
        """Return (expected score 0..3, probs) per prompt from next-token logits."""
        with self._ctx(False):
            return self._score03(prompts, batch)

    @torch.inference_mode()
    def _score03(self, prompts, batch):
        res = []
        for i in range(0, len(prompts), batch):
            enc = self.tok(prompts[i:i + batch], return_tensors='pt', padding=True).to('cuda')
            logits = self.model(**enc).logits[:, -1, :]
            p = torch.softmax(logits[:, self.digit_ids].float(), dim=-1)
            ev = (p * torch.arange(4, device=p.device)).sum(-1)
            res += [(round(float(e), 3), [round(float(x), 3) for x in row]) for e, row in zip(ev, p)]
        return res


def parse_json(raw):
    m = re.search(r'\{.*\}', raw, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group())
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def menu_card(it, with_class=True):
    a = it['attributes']
    parts = [f"메뉴명: {it['menu_name']}", f"가게: {it['restaurant_name']} ({it['category']})"]
    if it['description']:
        parts.append(f"설명: {it['description']}")
    if with_class and it.get('dish_class'):
        parts.append(f"음식 종류: {it['dish_class']}")
    parts.append(f"가격: {it['price_krw'] or '미상'}원")
    return '\n'.join(parts)
