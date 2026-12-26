# Evidence RAG · 多租户知识库、版本化索引与可追溯问答

## 先启动完整服务

以 SQLite 保存原文、分块、授权与历史版本，按读者权限构建检索候选，融合词法与向量排名。通过 HTTP 和命令行导入数据、验证引文、执行离线评测，模拟回滚时的授权变化。

使用 Python 3.12。从官网下载的压缩包解压后进入 `service/`，已克隆独立工程则从仓库根目录开始。以下两条命令各在该目录执行，第一条启动服务，第二条在另一终端运行系统测试。无需先完成分章练习。

```bash
python3 -m evidence_rag demo
python3 -m unittest discover -s integration -v
```

浏览器打开 `http://127.0.0.1:8766`。以不同身份查询同一问题，比较候选、拒答和原文切片。修改资料的可见范围，再恢复旧内容，确认不会一同恢复旧授权。启动参数、存储位置与使用边界见服务目录的 `RUNBOOK.md`。演练使用合成数据，无需生产密钥。

## 再做分章练习

回到包含 `starter/` 和 `tests/` 的根目录。服务测试与下方 Python 练习分别运行。验收报告只统计分章练习，系统实战另外提交同一问题在两名读者和另一租户下的证据差异、更新冲突记录与回滚后权限核对结果。

本项目用纯 Python 标准库构建**防越权（ACL-First）、防幻觉（Citation Grounding）、可溯源（Offset Provenance）、离线基准剖析（Recall/MRR/NDCG/P95）与原子热回滚（Chaos Guard）**的企业级 RAG 引擎，零第三方运行时依赖。

## 从章节向导开始

在包含 `starter/` 和 `tests/` 的目录中运行。向导会显示处理流程和 8 章对应的源码位置。在交互式终端输入章号即可查看本章检查重点并运行测试，按回车退出。

```bash
python3 starter/guide.py
python3 starter/guide.py 2
python3 starter/guide.py all
```

第 1 章检查预置基线，其余章节遇到首个失败就停止，便于定位。练习中的 `NotImplementedError` 表示还要补齐相应的 TODO。交付前运行 `all` 调用原有的 `verify.py`，按评分维度查看复查章号，并更新项目根目录的 `verification-report.json`。默认始终检查 `starter/`。

## 1. 工作目录与环境快速检查

> **统一交付根目录约定**：以下所有命令均在**项目交付根目录**执行（同时包含 `starter/` 与 `tests/`）：
> - 下载 `starter.zip` 解压后：直接进入解压根目录即可。
> - 克隆独立公开仓（`teach-evidence-rag`）：进入仓库根目录即可。
> - 在平台 Monorepo 中练习：先执行 `cd content/projects/evidence-rag`。
> - 跨平台提示：Windows PowerShell/CMD 直接运行 `python`；macOS/Linux 如无 `python` 别名可用 `python3` 替代。

```bash
python --version           # 推荐 Python 3.9–3.13
python -m pytest --version # 仅测试运行器需要 pytest
```

## 2. 目录结构与文件职责

```text
<项目交付根目录>/
├── README.md                # 本实战手册（starter.zip 解压即位于根目录）
├── tests/
│   └── test_evidence_rag.py # 17 项全量回归测试（16 项领域契约 + 1 项真实报告核验，默认测 starter/）
└── starter/
    ├── README.md            # 同本实战手册（完成后可补充个人实验复盘）
    ├── check_ch1.py         # [Ch1 独立脚本] 验证语料加载与三角色 ACL 可见性基线（9 / 8 / 9）
    ├── verify.py            # 自动化验收脚本：默认测 starter/ 并输出 Schema 2.0 报告
    ├── data/corpus.json     # 10 篇对抗语料（公开 / 专属 ACL / 财务机密 / 注入陷阱）
    └── src/
        ├── __init__.py      # 包导出入口
        ├── models.py        # [Ch1 预置] 6 个 frozen=True 不可变契约与权限判断
        ├── chunker.py       # [Ch2 TODO] 段落与句界感知滑动分块器 DocumentChunker
        ├── retriever.py     # [Ch3 TODO] 中英双发射分词 + ACL-First 混合检索器
        ├── citation.py      # [Ch4 TODO] 注入中和、低分拒答与反向引用核验器
        ├── assistant.py     # [Ch5 TODO] 原子快照 replace()、主链路与 TraceRecord
        ├── benchmark.py     # [Ch7 TODO] Recall@K / MRR / NDCG@K 与 P50/P95 延迟剖析
        ├── chaos_guard.py   # [Ch8 TODO] 金丝雀防泄露探针、有界快照热回滚与混沌演练
        └── llm_adapter.py   # [扩展预置] DualModeLLMAdapter（Mock / OpenAI 兼容模式）
```

## 3. Chapter 1–8 渐进式 TODO 实现路线图

| 章节 | 文件与 TODO 位置 | 实现任务与核心不变量 |
| :--- | :--- | :--- |
| **Ch 1** | `starter/src/models.py`<br>`starter/data/corpus.json`<br>`starter/check_ch1.py` | 精读冻结数据类与四类对抗语料，运行 `python starter/check_ch1.py` 核对角色可见文档数（`student-a`: 9、`student-b`: 8、`finance-admin`: 9） |
| **Ch 2** | `starter/src/chunker.py` | 补全 `DocumentChunker.chunk_document`：空行分段 + 后半窗句界回吸 + 重叠单调推进，保证 `doc.text[start:end] == chunk.text` |
| **Ch 3** | `starter/src/retriever.py` | 实现 `tokenize`（连字符 ASCII + 中文 Bigram/Unigram + 去停用词）、`__init__`（词频/均长/平滑 IDF）与 `search`（ACL 前置 + 绝对饱和 BM25 + 单文档上限与 Jaccard 去重） |
| **Ch 4** | `starter/src/citation.py` | 实现 `sanitize_untrusted_text`（替换为 `[已屏蔽不可信指令]`）、`compose`（`< 0.35` 拒答与证据拼装）及 `verify_citations`（闭集标签 + 去标签词项重叠校验） |
| **Ch 5** | `starter/src/assistant.py` | 补全 `replace`（局部变量全量校验重建后原子切换）与 `answer`（入参防御、核验失败 Fail-Closed 降级、`perf_counter` 计时与 `TraceRecord` 留痕） |
| **Ch 6** | `starter/verify.py` | 熟悉 Schema 2.0 门禁脚本、双 SHA-256 摘要（`workspace_digest` / `tests_digest`）与四维 Rubric 评分契约 |
| **Ch 7** | `starter/src/benchmark.py` | 实现 `recall_at_k`、`reciprocal_rank`、`ndcg_at_k`、`percentile_ms` 与 `run_retrieval_benchmark` |
| **Ch 8** | `starter/src/chaos_guard.py` | 实现 `compute_corpus_digest`、`detect_canary_leak`、`SnapshotVersionManager` 与 `run_chaos_drill`，跑通全部 17 项测试并生成结项报告 |

## 4. 分章节与全量验收命令（交付根目录执行）

> **默认目标契约**：`tests/test_evidence_rag.py` 与 `starter/verify.py` 默认**始终测试 `starter/`**（零静默回退，无需修改 `tests/`）。仅在包含 `reference/` 的完整仓库中核对参考基线时，才显式传入 `MOYUAN_TEST_TARGET=reference` 或 `--target reference`。

```bash
# Ch1 独立语料与 ACL 可见性基线（仅校验第 1 章，不代表结项）
python starter/check_ch1.py

# Ch2 分块与偏移（2 项）
python -m pytest tests/test_evidence_rag.py -k chunker -v

# Ch3 分词、ACL 与混合检索
python -m pytest tests/test_evidence_rag.py -k "acl or retrieval or tokenizer" -v

# Ch4 注入中和、拒答与反向引用核验
python -m pytest tests/test_evidence_rag.py -k "injection or refusal or citation" -v

# Ch5 原子快照、链路追踪与入参校验
python -m pytest tests/test_evidence_rag.py -k "atomic_snapshot or trace" -v

# Ch7 离线基准指标与 P95 延迟剖析（2 项）
python -m pytest tests/test_evidence_rag.py -k benchmark -v

# Ch8 混沌演练、金丝雀防泄露与快照热回滚（2 项）
python -m pytest tests/test_evidence_rag.py -k chaos -v

# 全量 17 项回归测试（16 项领域测试 + 1 项真实 verify.py 报告契约核验）
python -m pytest tests/test_evidence_rag.py -v

# 生成 Schema 2.0 验收报告（默认写出 ./verification-report.json，支持 --output <path>）
python starter/verify.py
```

如需在含 `reference/` 的仓库中运行参考基线对照（绝不会覆盖你的 `verification-report.json`）：

```bash
# macOS / Linux
MOYUAN_TEST_TARGET=reference python -m pytest tests/test_evidence_rag.py -v
python starter/verify.py --target reference

# Windows PowerShell
$env:MOYUAN_TEST_TARGET="reference"; python -m pytest tests/test_evidence_rag.py -v
python starter/verify.py --target reference
```

结项通过时 `python starter/verify.py` 退出码为 `0`，输出 `{"passed": true, "score": 100.0, "target": "starter", "report": ".../verification-report.json"}`；报告含 `schema_version: "2.0"`、`target: "starter"`、源码与测试集双 SHA-256 摘要（`workspace_digest`、`tests_digest`）、16/16 领域用例统计（子进程内部跳过递归元校验用例）与四维 `rubric_results`。

## 5. 四维评分 Rubric（100 分）

| 评分维度 ID | 权重 | 对应测试关键词 | 核心验收红线 |
| :--- | :---: | :--- | :--- |
| `chunking-provenance` | **25** | `chunker` / `tokenizer` | 偏移恒等式成立、重叠推进无死循环、中英分词完整保留编码 |
| `acl-hybrid-retrieval` | **25** | `acl` / `retrieval` | ACL 前置过滤零泄露、绝对饱和 BM25 排序精准、双层去重与基准指标有效 |
| `citation-grounding-refusal` | **30** | `citation` / `injection` / `refusal` | 注入指令中和并告警、低置信度拒答、拦住伪造与无支撑引用 |
| `observability-snapshot` | **20** | `snapshot` / `trace` / `verify_script` | 删库零幽灵残留、有界快照热回滚、请求发射完整 `TraceRecord` 与 Schema 2.0 报告 |

## 6. 常见排查提示

1. **布尔值绕过整型校验**：`isinstance(True, int)` 为 `True`，校验 `version`/`max_chars`/`top_k`/`k` 请用 `type(x) is not int`。
2. **句界切分吃掉标点**：用零宽断言 `(?<=[。！？.!?\n])` 替代 `re.split(r"[。！？]")`，且 `cut_end >= total` 时立即 `break`。
3. **编码被切碎或空库除零**：ASCII 正则保留 `-` 与 `_`（`[a-z0-9][a-z0-9_-]*`）；空索引 `_avg_len` 兜底 `1.0`。
4. **标签制造伪词项重叠**：`verify_citations` 分词求交前必先剥离 `[doc_id#chunk]` 标签本身。
5. **负延迟或撕裂快照**：计时用 `time.perf_counter()`；`replace()` 与 `publish()` 校验全部通过后再切换实例属性或写入快照环。
