"""GNN v2: semi-supervised score completion on the menu graph ("judge a few, propagate the rest").

For a new concept the 14B teacher judges only K sampled menus (default 30 of 379). The GNN receives
node features + [observed score, observed mask] + concept embedding and predicts every menu's score.
v1 (predict from the concept phrase alone) generalised poorly to unseen phrases; this setting uses the
graph the way GNNs are good at: propagating sparse labels through related nodes.

Train: random masks over the 72 train concepts. Test: 73 unseen concepts, fixed random K observed.
Metrics on the full ranking (observed menus keep their true teacher score):
  spearman (unobserved menus only), ndcg@10, recall of teacher top-10 within final top-40.
Baselines: e5 kNN propagation (no training), MLP (same inputs incl. concept mean of observed, no graph).
"""
import json
import random
import time

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from judge_common import load_catalog
from train_gnn import DATA, DEV, SAGE, attr_features, build_graph, e5_embed, rank

K_LIST = (20, 30, 50)


def metrics(final, gold, obs_mask):
    sp, nd, rc = [], [], []
    for p, g, o in zip(final, gold, obs_mask):
        u = ~o
        if np.std(g[u]) < 1e-6: continue
        sp.append(np.corrcoef(rank(p[u]), rank(g[u]))[0, 1])
        order = np.argsort(-p)[:10]; ideal = np.sort(g)[::-1][:10]; disc = 1 / np.log2(np.arange(2, 12))
        nd.append(float((g[order] * disc).sum() / max((ideal * disc).sum(), 1e-9)))
        rc.append(len(set(np.argsort(-g)[:10]) & set(np.argsort(-p)[:40])) / 10)
    return {'spearman_unobserved': round(float(np.mean(sp)), 3), 'ndcg@10': round(float(np.mean(nd)), 3),
            'recall10@40': round(float(np.mean(rc)), 3)}


class Completion(nn.Module):
    def __init__(self, dnode, dconcept, rels, hidden=256, use_graph=True, layers=3):
        super().__init__()
        self.use_graph = use_graph
        self.inp = nn.Linear(dnode + 3 + dconcept, hidden)
        self.layers = nn.ModuleList([SAGE(hidden, hidden, rels) if use_graph else nn.Linear(hidden, hidden) for _ in range(layers)])
        self.norms = nn.ModuleList([nn.LayerNorm(hidden) for _ in range(layers)])
        self.out = nn.Linear(hidden, 1)
        self.drop = nn.Dropout(0.1)

    def forward(self, x, adj, obs, mask, cemb):
        # x [N,d]; obs/mask [C,N]; cemb [C,dc] -> [C,N]
        C, N = obs.shape
        obs_mean = (obs * mask).sum(1, keepdim=True) / mask.sum(1, keepdim=True).clamp(min=1)
        feats = torch.cat([x.unsqueeze(0).expand(C, -1, -1), (obs / 3).unsqueeze(-1), mask.unsqueeze(-1),
                           (obs_mean / 3).unsqueeze(-1).expand(-1, N, -1), cemb.unsqueeze(1).expand(-1, N, -1)], -1)
        h = F.gelu(self.inp(feats))
        for lin, norm in zip(self.layers, self.norms):
            if self.use_graph:   # sparse mm per concept: reshape [C,N,H] -> [N, C*H]
                hh = h.permute(1, 0, 2).reshape(N, -1)
                out = lin.self_lin(h) + sum(
                    lin.rel_lin[r](torch.sparse.mm(a, hh).reshape(N, C, -1).permute(1, 0, 2)) for r, a in adj.items())
            else:
                out = lin(h)
            h = norm(h + self.drop(F.gelu(out)))
        return 3 * torch.sigmoid(self.out(h).squeeze(-1))


def sample_mask(C, N, k, gen):
    m = torch.zeros(C, N, device=DEV)
    for c in range(C):
        m[c, torch.randperm(N, generator=gen)[:k].to(DEV)] = 1
    return m


def knn_propagate(memb, Y, mask, k=10):
    sim = (memb @ memb.T).numpy()
    out = []
    for y, m in zip(Y, mask):
        o = np.where(m)[0]; s = sim[:, o]
        top = np.argsort(-s, 1)[:, :k]; w = np.take_along_axis(s, top, 1).clip(min=0) + 1e-6
        pred = (y[o][top] * w).sum(1) / w.sum(1); pred[o] = y[o]; out.append(pred)
    return np.array(out)


def train(use_graph, x, adj, cemb, Y, tr, va, seed, epochs=400):
    torch.manual_seed(seed); gen = torch.Generator().manual_seed(seed)
    m = Completion(x.size(1), cemb.size(1), list(adj), use_graph=use_graph).to(DEV)
    opt = torch.optim.AdamW(m.parameters(), lr=1e-3, weight_decay=1e-4)
    vmask = sample_mask(len(va), Y.size(1), 30, torch.Generator().manual_seed(123))
    best, state = -9, None
    for ep in range(epochs):
        m.train(); k = random.choice((15, 20, 30, 40, 60))
        mask = sample_mask(len(tr), Y.size(1), k, gen); y = Y[tr]
        pred = m(x, adj, y * mask, mask, cemb[tr]); un = 1 - mask
        loss = ((pred - y) ** 2 * un).sum() / un.sum()
        ci = torch.randint(0, len(tr), (4096,), device=DEV)
        a = torch.randint(0, Y.size(1), (4096,), device=DEV); b = torch.randint(0, Y.size(1), (4096,), device=DEV)
        d = y[ci, a] - y[ci, b]; keep = d.abs() > 0.5
        if keep.any():
            loss = loss + 0.5 * F.binary_cross_entropy_with_logits(3 * (pred[ci, a] - pred[ci, b])[keep], (d[keep] > 0).float())
        opt.zero_grad(); loss.backward(); opt.step()
        if ep % 10 == 9:
            m.eval()
            with torch.no_grad():
                pv = m(x, adj, Y[va] * vmask, vmask, cemb[va])
            pv = torch.where(vmask.bool(), Y[va], pv).cpu().numpy()
            s = metrics(pv, Y[va].cpu().numpy(), vmask.bool().cpu().numpy())['spearman_unobserved']
            if s > best: best, state = s, {kk: v.clone() for kk, v in m.state_dict().items()}
    m.load_state_dict(state); m.eval(); return m, best


def main():
    random.seed(0)
    lab = json.loads((DATA / 'concept_labels.json').read_text(encoding='utf-8'))['labels']
    cat = load_catalog(); ids = [it['id'] for it in cat]; concepts = list(lab)
    Y = torch.tensor([[lab[c]['scores'][i] for i in ids] for c in concepts], dtype=torch.float32, device=DEV)
    memb = e5_embed([f"passage: {it['menu_name']}. {it.get('dish_class') or ''}. {it['category']}. {it['description']}" for it in cat])
    cemb = e5_embed([f'query: {c}' for c in concepts]).to(DEV)
    x = torch.cat([memb, torch.tensor([attr_features(it) for it in cat])], 1).to(DEV)
    x = (x - x.mean(0)) / (x.std(0) + 1e-6)
    adj = build_graph(cat, memb)
    trc = [i for i, c in enumerate(concepts) if lab[c]['split'] == 'train']; te = [i for i, c in enumerate(concepts) if lab[c]['split'] == 'test']
    random.Random(0).shuffle(trc); va, tr = trc[:10], trc[10:]
    gold = Y[te].cpu().numpy(); N = len(ids)
    res = {'n_menus': N, 'train_concepts': len(tr), 'val_concepts': len(va), 'test_concepts': len(te), 'by_k': {}}
    models = {}
    for name, g in (('mlp_no_graph', False), ('gnn_relational_sage', True)):
        models[name] = [train(g, x, adj, cemb, Y, tr, va, seed)[0] for seed in range(3)]
    for k in K_LIST:
        tmask = sample_mask(len(te), N, k, torch.Generator().manual_seed(999 + k)); om = tmask.bool().cpu().numpy()
        row = {'14b_calls_per_concept': k, 'speedup_vs_full_judge': round(N / k, 1)}
        row['observed_only_random_rest'] = metrics(np.where(om, gold, np.random.RandomState(0).rand(*gold.shape) * 0.01), gold, om)
        row['e5_knn_propagation'] = metrics(knn_propagate(memb, gold, om), gold, om)
        for name, ms in models.items():
            runs = []
            for m in ms:
                with torch.no_grad():
                    t0 = time.perf_counter(); p = m(x, adj, Y[te] * tmask, tmask, cemb[te]); ms_ = (time.perf_counter() - t0) * 1000
                p = torch.where(tmask.bool(), Y[te], p).cpu().numpy(); runs.append({**metrics(p, gold, om), 'ms': round(ms_, 1)})
            row[name] = {'mean': {kk: round(float(np.mean([r[kk] for r in runs])), 3) for kk in ('spearman_unobserved', 'ndcg@10', 'recall10@40')}, 'runs': runs}
        res['by_k'][k] = row
        print(k, json.dumps({n: (v['mean'] if 'mean' in v else v) for n, v in row.items() if isinstance(v, dict)}, ensure_ascii=False), flush=True)
    torch.save({'state': models['gnn_relational_sage'][0].state_dict()}, DATA / 'gnn_v2_completion.pt')
    (DATA / 'gnn_v2_results.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
