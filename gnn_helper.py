"""Runtime use of GNN v2 (score completion) inside the v5 recommender.

For a concept phrase, the 14B judge scores only a sample of menus; the GNN propagates those scores
over the menu graph to every menu. Then 14B re-checks the top GNN-estimated candidates.
"""
import random

import torch

from train_gnn import DATA, DEV, attr_features, build_graph, e5_embed
from train_gnn_v2 import Completion

SAMPLE_K = 30        # 14B calls for the first pass
VERIFY_TOP = 16      # GNN-estimated menus re-judged by 14B before ranking
MIN_POOL = 60        # smaller pools are just judged fully by 14B


class GNNCompleter:
    def __init__(self, cat):
        self.ids = [it['id'] for it in cat]
        self.index = {i: n for n, i in enumerate(self.ids)}
        memb = e5_embed([f"passage: {it['menu_name']}. {it.get('dish_class') or ''}. {it['category']}. {it['description']}" for it in cat])
        x = torch.cat([memb, torch.tensor([attr_features(it) for it in cat])], 1)
        self.x = ((x - x.mean(0)) / (x.std(0) + 1e-6)).to(DEV)
        self.adj = build_graph(cat, memb)
        self.model = Completion(self.x.size(1), memb.size(1), list(self.adj)).to(DEV)
        self.model.load_state_dict(torch.load(DATA / 'gnn_v2_completion.pt', map_location=DEV)['state'])
        self.model.eval()
        self._cemb = {}

    def cemb(self, text):
        if text not in self._cemb:
            self._cemb[text] = e5_embed([f'query: {text}'])[0].to(DEV)
        return self._cemb[text]

    @torch.no_grad()
    def complete(self, text, observed):
        """observed: {menu_id: 14B score}. Returns {menu_id: score} for all menus (observed kept exact)."""
        n = len(self.ids)
        obs = torch.zeros(1, n, device=DEV); mask = torch.zeros(1, n, device=DEV)
        for mid, s in observed.items():
            obs[0, self.index[mid]] = s; mask[0, self.index[mid]] = 1
        pred = self.model(self.x, self.adj, obs, mask, self.cemb(text).unsqueeze(0))[0]
        pred = torch.where(mask[0].bool(), obs[0], pred)
        return {mid: round(float(pred[i]), 3) for i, mid in enumerate(self.ids)}


def judge_with_gnn(judge, gnn, text, items, seed=0):
    """Returns (scores aligned with items, sources aligned with items, n_14b_calls)."""
    if len(items) <= MIN_POOL:
        return judge.run('concept', text, items), ['14b'] * len(items), len(items)
    rnd = random.Random(f'{seed}|{text}')
    sample = rnd.sample(items, SAMPLE_K)
    sampled = dict(zip([it['id'] for it in sample], judge.run('concept', text, sample)))
    full = gnn.complete(text, sampled)
    # 14B verifies the most promising GNN estimates so the final ranking rests on real judgments
    est = sorted((it for it in items if it['id'] not in sampled), key=lambda it: -full[it['id']])[:VERIFY_TOP]
    verified = dict(zip([it['id'] for it in est], judge.run('concept', text, est)))
    scores, sources = [], []
    for it in items:
        if it['id'] in sampled: scores.append(sampled[it['id']]); sources.append('14b')
        elif it['id'] in verified: scores.append(verified[it['id']]); sources.append('14b_verify')
        else: scores.append(full[it['id']]); sources.append('gnn')
    return scores, sources, SAMPLE_K + len(est)
