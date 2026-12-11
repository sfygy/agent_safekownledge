# LNG-020 fresh eval — recall_limit=8

- started: 2026-12-10T09:45:53.023805+00:00
- finished: 2026-12-10T09:49:27.442195+00:00
- l2_planner_enabled: False
- l2_executor_enabled: False
- hit@1: 683 (0.796037296037296)
- hit@3: 763 (0.8892773892773893)
- hit@5: 777 (0.9055944055944056)
- MRR: 0.8412975912975915
- Recall@K: 848 (0.9883449883449883)
- admission survival: 810 (0.9440559440559441)
- citation precision: 0.21393171806167402
- vs archive added/regressed: 63/0
- per-doc lowest: {'doc_key': 'qggw02062', 'total': 57, 'hits': 41, 'hit_at_5': 0.7192982456140351}

hit@K 是 gold 叶子是否出现在最多 K 条引用中，不是回答正确率。
