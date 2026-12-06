# Evidence RAG · 证据优先的知识问答引擎

本目录包含 Stage 1 旗舰实战项目 **Evidence RAG** 的参考实现（零外部运行时依赖，仅使用 Python 3.9+ 标准库与 `pytest`）。

## 目录结构

- `data/corpus.json`：包含多权限层级文档与 Prompt 注入陷阱样例的中文工程语料库
- `src/models.py`：不可变领域模型（`Document`、`Chunk`、`SearchHit`、`Citation`、`TraceRecord`、`AnswerResult`）
- `src/chunker.py`：段落/句界感知的滑动窗口分块器，保留精确偏移与版本溯源
- `src/retriever.py`：权限前置（ACL-First）的 BM25 + 词法覆盖 + 标题加权混合检索器与去重逻辑
- `src/citation.py`：证据引用编排、不可信指令清洗、引用防幻觉核验与低置信度拒答
- `src/assistant.py`：端到端问答管线、原子快照替换（`replace`）与结构化链路追踪
- `src/benchmark.py`：离线检索指标（Recall@K / MRR / NDCG@K）与 P50/P95 延迟剖析引擎
- `src/chaos_guard.py`：语料摘要、金丝雀防泄露探针、有界快照热回滚与自动化混沌演练
- `verify.py`：运行单元测试并输出平台 `auto_check_report` 格式的 Schema 2.0 报告

## 快速运行（在项目根目录执行）

```bash
MOYUAN_TEST_TARGET=reference python -m pytest tests/test_evidence_rag.py -v
python reference/verify.py --target reference
```
