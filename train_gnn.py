"""MenuConceptGNN: predict the 14B judge's concept score for every menu in milliseconds.

Graph (menus are nodes, 3 relation types):
  same_restaurant, same_dish_class (auto dish_class), knn_text (e5 cosine top-k)
Node features: e5-small text embedding + stored attributes (taste, temp, broth, food_type, nutrition, price)
Encoder: 2-layer relation-aware GraphSAGE (per-relation mean aggregation), plain PyTorch.
Concept: e5 embedding of the concept phrase -> MLP.  Scorer: MLP([h, c, h*c]) -> 0..3.
Loss: MSE to teacher score + pairwise ranking loss within each concept.
Split by CONCEPT: unseen test concepts measure generalisation to new user phrases.
Baselines: (a) e5 cosine zero-shot, (b) same model with no graph (MLP).
"""
import json
import math
import os
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

from judge_common import load_catalog

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data/gnn_v1'
E5 = Path(os.environ.get('E5_MODEL_PATH', str(ROOT / 'models/multilingual-e5-small'))).expanduser()
DEV = 'cuda' if torch.cuda.is_available() else 'cpu'
KNN = 10


@torch.inference_mode()
def e5_embed(texts):
    tok = AutoTokenizer.from_pretrained(E5); m = AutoModel.from_pretrained(E5).to(DEV).eval()
    out = []
    for i in range(0, len(texts), 64):
        enc = tok(texts[i:i + 64], padding=True, truncation=True, max_length=128, return_tensors='pt').to(DEV)
        h = m(**enc).last_hidden_state; mask = enc['attention_mask'].unsqueeze(-1).float()
        out.append(F.normalize((h * mask).sum(1) / mask.sum(1), dim=-1).cpu())
    return torch.cat(out)


def attr_features(it):
    a = it['attributes']; t = a['taste']; n = a['nutrition']; f = []
    for k in ('sweet', 'sour', 'bitter', 'spicy', 'umami', 'salt', 'fatty'):
        f += [t[k] / 5 if t[k] is not None else 0.0, float(t[k] is None)]
    f += [float(a.get('temp') == v) for v in ('hot', 'cold', 'room')]
    br = next((v[6:] for v in a['texture'] if v.startswith('broth:')), None)
    f += [float(br == v) for v in ('none', 'little', 'brothy')]
    f += [float(a.get('food_type') == v) for v in ('meal', 'dessert', 'beverage', 'alcohol', 'snack', 'side')]
    lv = {'low': 0.0, 'med': 0.5, 'high': 1.0}
    for k in ('kcal', 'carb', 'protein', 'fat'):
        f += [lv.get(n[k], 0.5), float(n[k] is None)]
    p = it.get('price_krw')
    f += [math.log10(p) / 5 if p else 0.0, float(not p)]
    return f


def build_graph(cat, emb):
    n = len(cat); rels = {}
    def group_edges(key):
        g = {}
        for i, it in enumerate(cat): g.setdefault(key(it), []).append(i)
        return [[j for j in g[key(it)] if j != i] for i, it in enumerate(cat)]
    rels['same_restaurant'] = group_edges(lambda it: it['restaurant_id'])
    rels['same_dish_class'] = group_edges(lambda it: it.get('dish_class') or f'__none{it["id"]}')
    sim = emb @ emb.T; sim.fill_diagonal_(-1)
    rels['knn_text'] = sim.topk(KNN, dim=1).indices.tolist()
    # row-normalised sparse adjacency per relation (mean aggregation); empty rows aggregate nothing
    adj = {}
    for r, nb in rels.items():
        idx = [[i, j] for i, js in enumerate(nb) for j in js]
        val = [1.0 / len(js) for i, js in enumerate(nb) for _ in js]
        adj[r] = torch.sparse_coo_tensor(torch.tensor(idx).T, torch.tensor(val), (n, n)).coalesce().to(DEV)
    return adj


class SAGE(nn.Module):
    def __init__(self, din, dout, rels):
        super().__init__()
        self.self_lin = nn.Linear(din, dout)
        self.rel_lin = nn.ModuleDict({r: nn.Linear(din, dout, bias=False) for r in rels})
    def forward(self, x, adj):
        return self.self_lin(x) + sum(self.rel_lin[r](torch.sparse.mm(a, x)) for r, a in adj.items())


class MenuConceptModel(nn.Module):
    def __init__(self, dnode, dconcept, rels, hidden=256, use_graph=True):
        super().__init__()
        self.use_graph = use_graph
        if use_graph:
            self.g1 = SAGE(dnode, hidden, rels); self.g2 = SAGE(hidden, hidden, rels)
        else:
            self.g1 = nn.Linear(dnode, hidden); self.g2 = nn.Linear(hidden, hidden)
        self.cenc = nn.Sequential(nn.Linear(dconcept, hidden), nn.GELU(), nn.Linear(hidden, hidden))
        self.score = nn.Sequential(nn.Linear(3 * hidden, hidden), nn.GELU(), nn.Dropout(0.1), nn.Linear(hidden, 1))
        self.drop = nn.Dropout(0.2)
    def menus(self, x, adj):
        if self.use_graph:
            h = self.drop(F.gelu(self.g1(x, adj))); return self.g2(h, adj)
        h = self.drop(F.gelu(self.g1(x))); return self.g2(h)
    def forward(self, x, adj, cemb):            # cemb: [C, d] -> scores [C, N]
        h = self.menus(x, adj); c = self.cenc(cemb)
        H = h.unsqueeze(0).expand(c.size(0), -1, -1); Cc = c.unsqueeze(1).expand(-1, h.size(0), -1)
        return 3 * torch.sigmoid(self.score(torch.cat([H, Cc, H * Cc], -1)).squeeze(-1))


def rank(a):
    r = np.empty(len(a)); r[np.argsort(a, kind='stable')] = np.arange(len(a)); return r


def metrics(pred, gold):
    """per-concept averages: Spearman, NDCG@10 (gain = teacher score), Recall of teacher top-10 within pred top-40."""
    sp, nd, rc = [], [], []
    for p, g in zip(pred, gold):
        if np.std(g) < 1e-6: continue
        sp.append(np.corrcoef(rank(p), rank(g))[0, 1])
        order = np.argsort(-p)[:10]; ideal = np.sort(g)[::-1][:10]; disc = 1 / np.log2(np.arange(2, 12))
        nd.append(float((g[order] * disc).sum() / max((ideal * disc).sum(), 1e-9)))
        top_t = set(np.argsort(-g)[:10]); top_p = set(np.argsort(-p)[:40]); rc.append(len(top_t & top_p) / 10)
    return {'spearman': round(float(np.mean(sp)), 3), 'ndcg@10': round(float(np.mean(nd)), 3),
            'recall10@40': round(float(np.mean(rc)), 3), 'n_concepts': len(sp)}


def train_model(use_graph, x, adj, cemb, Y, tr_idx, va_idx, seed=0, epochs=300):
    torch.manual_seed(seed)
    m = MenuConceptModel(x.size(1), cemb.size(1), list(adj), use_graph=use_graph).to(DEV)
    opt = torch.optim.AdamW(m.parameters(), lr=1e-3, weight_decay=1e-4)
    best, best_state = -1, None
    for ep in range(epochs):
        m.train(); out = m(x, adj, cemb[tr_idx]); y = Y[tr_idx]
        loss = F.mse_loss(out, y)
        # pairwise ranking: 2048 random pairs per concept-batch
        ci = torch.randint(0, len(tr_idx), (4096,), device=DEV)
        a = torch.randint(0, Y.size(1), (4096,), device=DEV); b = torch.randint(0, Y.size(1), (4096,), device=DEV)
        diff = y[ci, a] - y[ci, b]; keep = diff.abs() > 0.5
        if keep.any():
            loss = loss + 0.5 * F.binary_cross_entropy_with_logits(3 * (out[ci, a] - out[ci, b])[keep], (diff[keep] > 0).float())
        opt.zero_grad(); loss.backward(); opt.step()
        if ep % 10 == 9:
            m.eval()
            with torch.no_grad(): pv = m(x, adj, cemb[va_idx]).cpu().numpy()
            s = metrics(pv, Y[va_idx].cpu().numpy())['spearman']
            if s > best: best, best_state = s, {k: v.clone() for k, v in m.state_dict().items()}
    m.load_state_dict(best_state); m.eval()
    return m, best


def main():
    lab = json.loads((DATA / 'concept_labels.json').read_text(encoding='utf-8'))['labels']
    cat = load_catalog(); ids = [it['id'] for it in cat]
    concepts = list(lab); split = [lab[c]['split'] for c in concepts]
    Y = torch.tensor([[lab[c]['scores'][i] for i in ids] for c in concepts], dtype=torch.float32, device=DEV)
    t0 = time.monotonic()
    memb = e5_embed([f"passage: {it['menu_name']}. {it.get('dish_class') or ''}. {it['category']}. {it['description']}" for it in cat])
    cemb = e5_embed([f'query: {c}' for c in concepts]).to(DEV)
    x = torch.cat([memb, torch.tensor([attr_features(it) for it in cat])], 1).to(DEV)
    x = (x - x.mean(0)) / (x.std(0) + 1e-6)
    adj = build_graph(cat, memb)
    train_c = [i for i, s in enumerate(split) if s == 'train']; test_c = [i for i, s in enumerate(split) if s == 'test']
    random.Random(0).shuffle(train_c); va = train_c[:max(8, len(train_c) // 8)]; tr = train_c[len(va):]
    gold_te = Y[test_c].cpu().numpy()
    res = {'n_menus': len(ids), 'train_concepts': len(tr), 'val_concepts': len(va), 'test_concepts': len(test_c),
           'edges': {r: int(a._nnz()) for r, a in adj.items()}}
    # (a) zero-shot e5 cosine between concept and menu text
    zs = (cemb[test_c].cpu() @ memb.T).numpy()
    res['e5_cosine_zeroshot'] = metrics(zs, gold_te)
    for name, g in (('mlp_no_graph', False), ('gnn_relational_sage', True)):
        runs = []
        for seed in range(3):
            m, vbest = train_model(g, x, adj, cemb, Y, tr, va, seed=seed)
            with torch.no_grad():
                st = time.perf_counter(); pt = m(x, adj, cemb[test_c]); torch.cuda.synchronize() if DEV == 'cuda' else None
                ms = (time.perf_counter() - st) * 1000
            runs.append({**metrics(pt.cpu().numpy(), gold_te), 'val_spearman': round(vbest, 3), 'infer_ms_all_test_concepts': round(ms, 2)})
            if g and seed == 0:
                torch.save({'state': m.state_dict(), 'dims': (x.size(1), cemb.size(1)), 'rels': list(adj)}, DATA / 'gnn_model.pt')
        res[name] = {'runs': runs, 'mean': {k: round(float(np.mean([r[k] for r in runs])), 3) for k in ('spearman', 'ndcg@10', 'recall10@40')}}
        print(name, res[name]['mean'], flush=True)
    res['seconds'] = round(time.monotonic() - t0, 1)
    print('e5 zero-shot', res['e5_cosine_zeroshot'])
    (DATA / 'gnn_results.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
