# HW1 CodeLens 离线基准评测结果

- 样本集：`benchmarks/hw1_cases.json`（共 `22` 例，其中负样本 `6` 例）
- 完全匹配：`22/22` · 负样本零误报：`6/6`
- 规则级指标：TP=`16`, FP=`0`, FN=`0`, Precision=`1.0`, Recall=`1.0`, F1=`1.0`
- 平均单样本耗时：`0.11 ms`

| 样本 ID | 类别 | 预期规则 | 实际命中 | 匹配 | 耗时 (ms) |
| --- | --- | --- | --- | --- | --- |
| `pos_py001_syntax` | positive | `PY001` | `PY001` | PASS | 0.21 |
| `pos_py002_bare_except` | positive | `PY002` | `PY002` | PASS | 0.2 |
| `pos_py003_mutable_default` | positive | `PY003` | `PY003` | PASS | 0.13 |
| `pos_py004_eval` | positive | `PY004` | `PY004` | PASS | 0.09 |
| `pos_py005_div_zero` | positive | `PY005` | `PY005` | PASS | 0.08 |
| `pos_py006_tuple_assert` | positive | `PY006` | `PY006` | PASS | 0.08 |
| `pos_py007_is_literal` | positive | `PY007` | `PY007` | PASS | 0.19 |
| `pos_py008_high_complexity` | positive | `PY008` | `PY008` | PASS | 0.26 |
| `pos_py009_exec` | positive | `PY009` | `PY009` | PASS | 0.09 |
| `pos_py009_subprocess_shell` | positive | `PY009` | `PY009` | PASS | 0.12 |
| `pos_py009_pickle` | positive | `PY009` | `PY009` | PASS | 0.09 |
| `pos_py010_hardcoded_secret` | positive | `PY010` | `PY010` | PASS | 0.09 |
| `pos_py011_unused_import` | positive | `PY011` | `PY011` | PASS | 0.09 |
| `pos_py012_eq_none` | positive | `PY012` | `PY012` | PASS | 0.08 |
| `pos_py013_bare_open` | positive | `PY013` | `PY013` | PASS | 0.11 |
| `pos_py014_silent_except_pass` | positive | `PY014` | `PY014` | PASS | 0.1 |
| `neg_clean_with_open` | negative | `-` | `-` | PASS | 0.1 |
| `neg_clean_is_none` | negative | `-` | `-` | PASS | 0.06 |
| `neg_clean_placeholder_secret` | negative | `-` | `-` | PASS | 0.06 |
| `neg_clean_future_import` | negative | `-` | `-` | PASS | 0.09 |
| `neg_clean_assert_msg` | negative | `-` | `-` | PASS | 0.05 |
| `neg_clean_subprocess_safe` | negative | `-` | `-` | PASS | 0.09 |
