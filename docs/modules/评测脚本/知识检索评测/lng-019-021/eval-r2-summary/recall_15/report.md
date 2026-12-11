# LNG-020 fresh eval — recall_limit=15

- started: 2026-12-10T09:52:21.323948+00:00
- finished: 2026-12-10T09:55:22.881951+00:00
- l2_planner_enabled: False
- l2_executor_enabled: False
- hit@1: 692 (0.8065268065268065)
- hit@3: 774 (0.9020979020979021)
- hit@5: 788 (0.9184149184149184)
- MRR: 0.8529526029526031
- Recall@K: 854 (0.9953379953379954)
- admission survival: 829 (0.9662004662004662)
- citation precision: 0.21672167216721672
- vs archive added/regressed: 74/0
- per-doc lowest: {'doc_key': 'qggw02062', 'total': 57, 'hits': 41, 'hit_at_5': 0.7192982456140351}

hit@K 是 gold 叶子是否出现在最多 K 条引用中，不是回答正确率。
