-- DBeaver queries for the current leaf text.
-- Run these as kb_reader. A vector hit is not a quotation:
-- copy its leaf_id into the last query and read text from KingbaseES.

-- 现行叶子的正文和出处。
SELECT leaf_id, doc_name, locator, title_name, level, text
FROM kb.v_kb_leaf_overview
WHERE valid = '现行'
ORDER BY locator;

-- 按条款定位回看原文。
SELECT leaf_id, doc_name, locator, text
FROM kb.kb_leaf
WHERE locator = '第三条（二）' AND valid = '现行';

-- 用只读向量接口返回的 leaf_id 回查金仓。替换下面的 id。
SELECT leaf_id, doc_name, locator, text
FROM kb.kb_leaf
WHERE leaf_id = 'kb-safety-2026-c6bfc482a961' AND valid = '现行';
