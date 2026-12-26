# SourceSpan 运行手册

## 首次体验

用 Python 3.12 或更新版本，在包含 `sourcespan/` 的目录运行。核心服务、演示数据和系统测试只使用标准库。

```bash
python3 -m sourcespan demo
```

直接运行模块无需安装。若要从其他目录使用命令，可在全新虚拟环境中进入含 `pyproject.toml` 的目录，运行 `python3 -m pip install .`，再执行 `sourcespan demo`。

在浏览器访问 [本机工作台](http://127.0.0.1:8766/)。端口冲突可加 `--port 0`，按终端打印的地址访问。演示只监听回环地址，使用独立临时数据库，忽略持久库参数与外部模型配置。退出时按 Ctrl+C。演示允许本机用户自由切换身份，只应使用合成数据。

1. 以 atlas 管理员检索“退款申请多久到账”。打开“定位原文”，核对高亮片段、“7 天”和“3 个工作日”。切换到 orbit 再问，看到同一标识 `returns` 对应另一份“30 天”的资料。
2. 用 lin 搜“退货仓编码”能查到 EAST-29。改为 wei 再搜，结果拒答，文档库也没有该交接单。两个身份都能看公开资料。切换身份会清除上一个人打开的结果。
3. 切回 atlas 管理员，导入 UTF-8 Markdown 或 TXT。新增文档默认仅指定管理员本人为读者。试着只授权 lin，编辑为仅授权 wei，再删除。在版本记录中恢复最早的正文，检查读者仍然只有 wei。
4. 打开“检索评测”，运行默认五题。初始 atlas 管理员混合检索预期 5/5。换到 orbit 后题目仍针对 atlas 的资料，失败项能帮助区分资料差异和算法变化。切回管理员，在“版本记录”执行事务回滚演练。演示初始状态的文档标识数为 `7 → 8 → 7`。

## 持久库

在受信任的本机使用。数据库文件、WAL、备份与令牌都需要限制访问。以下为 Bash 示例。首次运行 `issue` 创建数据库，签发 256 位随机令牌，标准输出只有令牌。把令牌保存在个人凭据管理工具里，避免粘贴进代码和工单。

```bash
export RAG_TOKEN="$(python3 -m sourcespan issue atlas editor --role admin)"
python3 -m sourcespan issue atlas lin --role reader
python3 -m sourcespan ingest examples/documents.json
python3 -m sourcespan ask '退款申请多久到账' --mode hybrid --collection service -k 3
python3 -m sourcespan evaluate examples/evaluation.json
python3 -m sourcespan serve --host 127.0.0.1 --port 8766
```

`serve` 没有演示登录入口。网页需要粘贴本机签发的令牌，保存在当前页面内存，退出或刷新后重新输入。若需要直接复制管理员令牌，可单独运行 `issue` 并自行设置 `RAG_TOKEN`。使用完毕后 `unset RAG_TOKEN`。CLI 调用读取环境变量，服务端根据请求中的 Bearer 凭据查库。数据库只保存令牌摘要。相同账号重复签发需显式追加 `--rotate` 并指定角色，旧令牌随即失效。令牌没有到期时间，应定期轮换。

新库默认写入当前目录下的 `.sourcespan/library.sqlite3`。升级时若只有原库 `.evidence-rag/library.sqlite3`，命令继续原地使用它。两个文件都存在时，默认读取新位置。旧的 `python3 -m evidence_rag` 启动命令和 Python 导入仍可使用，`RAG_*` 配置不变。

切换数据库时对每条命令使用相同的全局选项，如 `python3 -m sourcespan --db /path/to/lab.sqlite3 serve`。启动服务前先在目标路径执行 `issue`。只允许由本机数据库管理者使用签发、备份与完整性检查命令。

## HTTP 使用

服务接受访问端口一致的 `127.0.0.1` 或 `localhost` Host 及同源请求。业务 API 统一使用 JSON，无 Cookie。只有健康检查与演示模式下的临时身份入口免认证。

```bash
base=http://127.0.0.1:8766/api
curl -fsS "$base/health"
curl -fsS "$base/documents" -H "Authorization: Bearer $RAG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"key":"policy","title":"保养规范","text":"车床保养周期为十天。","collection":"ops","readers":["lin"],"expected_version":0}'
curl -fsS "$base/query" -H "Authorization: Bearer $RAG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"question":"车床保养周期","k":3,"collection":"ops","mode":"hybrid"}'
curl -fsS "$base/documents/policy" -H "Authorization: Bearer $RAG_TOKEN"
```

所有下列路径均以 `/api` 开头。租户管理员可以查看本租户的全部文档。读者能读取最新版本授权给其账号或 `["*"]` 公开的文档。名称区分大小写，需以 ASCII 字母或数字开头，可含 `_-.`，最长 64 字符。分配读者前请核对账号名称，后续创建的同名账号也将获得该授权。

| 请求 | 可用身份与用途 |
| --- | --- |
| GET `/me`、`/documents`、`/documents/{key}` | 登录用户查看身份、可见列表、原文和分块区间。读者看不到授权名单 |
| POST `/query` | 登录用户查询。mode 可选 `keyword`、`vector`、`hybrid`，k 为 1 至 8，collection 可省略 |
| GET `/traces` | 仅返回本人最近 30 条查询的编号、状态、模式、耗时及引用数。库中每人最多保留 200 条，不保存问题或答案原文 |
| POST `/evaluate` | 登录用户提交 [评测样例](examples/evaluation.json)，最多 50 题，使用同一份可见资料运行 |
| POST `/documents` | 管理员提交单篇完整文档。新建的 expected_version 为 0，编辑时填当前版本。相同内容和授权返回 unchanged |
| POST `/ingest` | 管理员提交 `{"documents":[...]}`。CLI 和网页导入文件直接使用 [数组](examples/documents.json)。每次 1 至 32 篇，整批事务提交 |
| DELETE `/documents/{key}` | 管理员带 `{"expected_version":1}` 追加删除标记。历史原文仍可恢复 |
| GET `/history`、`/documents/{key}/versions/{n}` | 管理员查看最近 250 条变更与指定历史原文 |
| POST `/documents/{key}/restore` | 管理员提交 `{"version":1,"expected_version":2}`。取 v1 内容和 v2 授权重建为 v3 |
| POST `/drill` | 管理员提交 `{}`，真实写入测试记录后回滚到保存点，比对文档头和租户修订号 |

查询的 `status` 为 `answered` 或 `refused`。拒答的 `citations` 为空。原文定位按 Unicode 码点、左闭右开区间计算，Python 用 `text[start:end]`，浏览器用 `Array.from(text).slice(start,end).join("")`。先核对文档版本，版本变化后应重新查询。切勿用历史坐标定位新版正文。

| 情况 | 排查与处理 |
| --- | --- |
| 401 或 403 | 检查令牌轮换、角色与浏览器来源。演示登录请求不会在持久模式签发令牌 |
| 404 | 可见范围外和不存在的文档返回同一提示。先核对账号与文档列表 |
| 409 | 写入冲突或检索期间资料发生变化。重新读取版本，人工比较本地编辑后重提。删除后必须先恢复 |
| 413 | HTTP 请求与 CLI 文件上限为 1,000,000 字节。单篇上限 10 万字符、512 块，整批上限 20 万字符。查询可见候选上限 1 万块和 32 MB 索引，优先限定集合 |
| 503 | 检查磁盘、写锁、并发量与模型可用性。纯向量不可用时改用关键词。对写入超时先查当前版本，再决定是否重提 |

## 实现与扩展

- `contracts.py` 统一检查输入，`http.py` 和 `__main__.py` 都调用 `service.py`。`store.py` 负责 SQLite 事务与访问控制。参考 Haystack 的[检索前过滤](https://docs.haystack.deepset.ai/docs/metadata-filtering)，把租户、当前版本、删除标记与阅读权限作为 SQL 候选条件。请求不能自行指定身份。检索和评测返回前再次验证账号与知识库修订号。
- `retrieval.py` 保留空行段落、Markdown 标题及源位置。长段按 380 码点切片，优先靠近句末，重叠 52 码点。按中文单字、双字、英文词计算带标题加权的 BM25。默认向量是词频和有限领域同义词构成的可解释稀疏特征。混合模式参考 [Haystack DocumentJoiner](https://docs.haystack.deepset.ai/docs/documentjoiner) 的倒数排名融合，对候选累加 `1/(40+rank)`，每篇只取一个最相关片段。
- 通过词项覆盖率或余弦阈值后才能成为候选。常见指令注入模式会被过滤。此规则和相关性阈值都可能误判，不应将命中理解为已证明事实正确。工作台借鉴 [RAGFlow](https://github.com/infiniflow/ragflow/blob/main/README.md) 的分块与引文复核思路，展示定位、评分和拒答。默认答案直接摘录原文。
- `schema.sql` 中 heads 指向最新版本。正文、分块、向量、授权和版本记录在同一事务写入。写锁外构建索引，写入前再次比较 expected_version。线上读者只能检索当前可见版本。删除是逻辑删除，历史数据和备份另需管理保留期。

### 倒排索引、旧库升级与对照实验

默认 `RAG_CANDIDATES=auto`。可以给持久模式 CLI 或服务进程设置 `RAG_CANDIDATES=scan`，在同一个数据库上对照完整可见集打分。两种策略都先限定租户、当前文档头、集合和账号权限，再装载正文分块与向量，最后排序。工作台展示有权查看的分块总量和实际进入评分的候选量。

| 场景 | trace.candidate_strategy | 候选范围 |
| --- | --- | --- |
| 关键词 | `postings` | 按有效正文词项匹配。仅重叠单个汉字无法满足命中条件 |
| 本地向量与混合检索 | `postings` | 取词项和本地稀疏特征的并集。包括标题和领域同义词，搜索“退费”仍有机会找到“退款” |
| 启用外部向量，同时选择向量或混合模式 | `dense_scan` | 扫描授权集合，允许没有词面重合的语义近邻参与比较。外部嵌入调用失败时，混合模式回落到词法检索，纯向量模式报错 |
| 显式设置完整扫描 | `scan` | 全部授权分块，沿用相同的检索质量阈值 |

倒排查不到候选直接拒答，避免一次未命中触发全库正文读取。召回的候选仍须通过相关性、风险与去重检查。BM25 文档频率与平均块长按当前候选集计算，因此评分与多文档排名可能和完整扫描不同。候选过多时两种策略都返回 413，不会悄悄截取最前面的文档。追踪字段 `visible_chunks`、`candidate_chunks` 和 `candidate_ms` 分别表示可见块数、实际候选数与取候选耗时。原有 `ms` 仍只统计评分和选段。

`indexing.py` 管理数据库 v2 的 `catalog` 和 `postings`。发布、权限变更、删除、恢复都在文档事务内替换当前版本的倒排记录。更新失败会一起回滚。旧版内容仍能按历史版本核对。首次访问 v1 数据库时自动在写事务内从当前版本的词频和本地向量重建索引，无需外部接口。升级前请先使用旧版程序备份并停止旧进程，预留磁盘空间。迁移失败可排查后重试。旧程序不能直接打开 v2 库。

使用临时库和独立读者测量检索端到端耗时，包含取候选、排序、选段和写入追踪。每种策略先预热一次，随后输出中位数及命中文档。

```bash
python3 -m integration.benchmark --documents 2000 --rounds 5
```

合成数据中每篇文档只有一个块，查询唯一编号 `entry1000`。两种方案都应命中该文档，完整扫描读取 2000 块，倒排索引只读取 1 块。该案例展示高区分度查询，常见词和密集向量检索的成本可能更高。

### 自选模型

持久模式可设置以下环境变量，使用兼容接口的服务。演示不启用外部调用。确保模型服务可信且已获准处理这些数据。向量化会发送标题、全文分块或问题，选段会发送问题和已授权候选正文。所有租户共用本机配置。

```bash
export RAG_MODEL_BASE=http://127.0.0.1:8000/v1
export RAG_EMBED_MODEL=your-embedding-model
export RAG_SELECT_MODEL=your-selection-model
```

可单独设置向量或选段模型。按需从安全凭据源设置 `RAG_MODEL_KEY`。远程地址要求 HTTPS。本机回环可用 HTTP。配置在启动时读取，导入 CLI 与服务需要一致。

- `POST /embeddings` 按每组最多 32 段请求。按 index 还原顺序，校验非零、有限且维数一致。写入无法完成时整批中止。混合检索时服务异常降级为关键词，纯向量失败返回 503。模型号或维度变化时不混算旧向量，追踪出现 `embedding_model_mismatch`。建议更换模型后用新库重新导入、评测再切换。单篇也可通过 restore 指定当前版本作为源，沿用授权重建索引。
- `POST /chat/completions` 只接受已有引用的序号数组，`[]` 表示证据不足。无效输出或超时回退到抽取模式并返回 warning。外部生成的自由文本不会直接展示给用户。

## 评测与故障恢复

```bash
python3 -m unittest discover -s integration -v
python3 -m sourcespan check
python3 -m sourcespan backup snapshot.sqlite3
python3 -m sourcespan --db snapshot.sqlite3 check
```

集成测试仅在临时目录建库，使用随机回环端口，模型接口使用模拟服务。已安装 Playwright 和 Chromium 的环境也可运行 `node integration/browser.cjs`，通过 `SHOT_DIR` 指向已有目录保存桌面和手机截图。可指定 `CHROMIUM_EXECUTABLE_PATH`。

正例的 expected 列出相关文档标识，命中其中至少一篇最终引文即通过。负例用 `"refuse":true`。Recall@k、MRR 和 nDCG@k 在正例的模型选段前排名上计算，拒答准确率只计算负例。p50 与 p95 覆盖单题排序及选段，排除读取快照与 HTTP 开销。缺失样本的指标返回 null。评测进程退出码 0 表示全通过，1 表示存在失败样本，2 表示调用失败。示例集只适合冒烟测试。

`backup` 使用 SQLite 在线备份，目标必须是新文件。恢复时先停止写入，复制已校验的备份到新的独立目录，再用 `--db` 指向副本启动。旧备份中的令牌与授权可能重新生效，上线前轮换全部相关账号并核查读者。避免只复制运行中的主文件，尤其在 WAL 模式下。

## 容器

```bash
docker build -t sourcespan:local .
docker volume create sourcespan-lab
docker run --rm -v sourcespan-lab:/data sourcespan:local issue atlas editor --role admin
docker run --rm --read-only -v sourcespan-lab:/data -p 127.0.0.1:8766:8766 sourcespan:local
```

已有数据卷的部署要沿用原卷名，挂载到相同的 `/data` 目录。首次签发的令牌用于网页登录。容器内用非 root 身份监听所有网卡，宿主端口仅映射到回环，内外端口需相同。请使用独立且可信的容器网络。

此服务针对单机、小型知识库与工程实训设计。SQLite 单写入者，最多 12 个并发连接。每次检索仍需汇总有权查看的文档元数据，密集向量分支对可见分块线性评分。内置 HTTP 服务没有 TLS、面向公网的限流或高可用保证。不要直接暴露公网。更大规模的部署需另外规划网关认证、分布式索引、权限同步、审计策略、容量测试及数据生命周期。
