"""QLoRA fine-tune of Qwen3-14B (NF4) as the v5 request planner.

Data: data/planner_lora_v1/{train,dev}.jsonl (400 / 27). Test (73) is never seen here.
Loss only on the assistant JSON. Saves an adapter per epoch + dev loss log.
"""
import json
import math
import random
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, get_cosine_schedule_with_warmup
from judge_common import MODEL14

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data/planner_lora_v2'
MODEL = MODEL14
OUT = ROOT / 'models/planner-lora-v2'
EPOCHS, LR, ACCUM, R, ALPHA = 3, 2e-4, 8, 16, 32


def encode(tok, row):
    msgs = row['messages']
    prompt = tok.apply_chat_template(msgs[:2], tokenize=True, add_generation_prompt=True, enable_thinking=False)
    target = tok(msgs[2]['content'] + '<|im_end|>\n', add_special_tokens=False)['input_ids']
    return prompt + target, [-100] * len(prompt) + target


def main():
    if OUT.exists(): raise FileExistsError(OUT)
    OUT.mkdir(parents=True)
    random.seed(0); torch.manual_seed(0)
    tok = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(MODEL, device_map={'': 0}, torch_dtype=torch.bfloat16,
                                                 attn_implementation='sdpa', local_files_only=True)
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    model = get_peft_model(model, LoraConfig(r=R, lora_alpha=ALPHA, lora_dropout=0.05, task_type='CAUSAL_LM',
                                             target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']))
    model.print_trainable_parameters()
    rows = lambda s: [json.loads(x) for x in (DATA / f'{s}.jsonl').read_text(encoding='utf-8').splitlines()]
    train = [encode(tok, r) for r in rows('train')]
    dev = [encode(tok, r) for r in rows('dev')]
    print('max train len', max(len(x) for x, _ in train), flush=True)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR, weight_decay=0.0)
    steps = math.ceil(len(train) / ACCUM) * EPOCHS
    sched = get_cosine_schedule_with_warmup(opt, int(0.06 * steps), steps)

    def dev_loss():
        model.eval(); tot = n = 0
        with torch.inference_mode():
            for ids, lab in dev:
                out = model(input_ids=torch.tensor([ids], device='cuda'), labels=torch.tensor([lab], device='cuda'))
                k = sum(1 for x in lab if x != -100); tot += out.loss.item() * k; n += k
        model.train(); return tot / n

    log = [{'epoch': 0, 'dev_loss': dev_loss()}]
    print(log[-1], flush=True)
    model.train(); t0 = time.monotonic()
    for ep in range(1, EPOCHS + 1):
        random.shuffle(train); run = 0.0
        for i, (ids, lab) in enumerate(train, 1):
            out = model(input_ids=torch.tensor([ids], device='cuda'), labels=torch.tensor([lab], device='cuda'))
            (out.loss / ACCUM).backward(); run += out.loss.item()
            if i % ACCUM == 0 or i == len(train):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step(); sched.step(); opt.zero_grad()
            if i % 100 == 0:
                print(f'ep{ep} {i}/{len(train)} loss {run / 100:.4f} {time.monotonic() - t0:.0f}s', flush=True); run = 0.0
        log.append({'epoch': ep, 'dev_loss': dev_loss(), 'sec': round(time.monotonic() - t0)})
        print(log[-1], flush=True)
        model.save_pretrained(OUT / f'epoch{ep}')
    (OUT / 'train_log.json').write_text(json.dumps({'config': {'epochs': EPOCHS, 'lr': LR, 'accum': ACCUM, 'r': R, 'alpha': ALPHA,
        'train': len(train), 'dev': len(dev), 'base': str(MODEL)}, 'log': log}, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
