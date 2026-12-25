# LNG-020 fresh eval — recall_limit=12

- started: 2026-12-10T09:49:27.500908+00:00
- finished: 2026-12-10T09:52:21.260745+00:00
- l2_planner_enabled: False
- l2_executor_enabled: False
- hit@1: 690 (0.8041958041958042)
- hit@3: 771 (0.8986013986013986)
- hit@5: 785 (0.914918414918415)
- MRR: 0.8502331002331004
- Recall@K: 851 (0.9918414918414918)
- admission survival: 823 (0.9592074592074592)
- citation precision: 0.2158965896589659
- vs archive added/regressed: 71/0
- per-doc lowest: {'doc_key': 'qggw02062', 'total': 57, 'hits': 41, 'hit_at_5': 0.7192982456140351}

hit@K 是 gold 叶子是否出现在最多 K 条引用中，不是回答正确率。
