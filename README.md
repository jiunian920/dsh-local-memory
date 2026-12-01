
# SQLite MCP Memory · 跨会话本地记忆库

**这是一个许愿式编程的产物。我完全没有编程基础，是个门外汉。**

**让 Agent 在新会话中找回旧对话里的约定，并说清楚是谁、在什么时候、在哪场会话说的。** 本项目用 SQLite 保存对话档案，FTS5 做全文检索，stdio MCP 提供只读查询。命中后可以按记录 ID 回读原文，语义检索可按需开启。

**⚠️ 免责声明与 AI 生成标注。** 这是非科班开发者的个人实验，供学习、研究与已授权的小范围测试。代码与文档由 AI 协助生成和修改，人类提出需求、参与架构取舍并负责实际使用与测试。检索可能遗漏或失准，重要事项应回到来源核验。

![两场 DSH 会话通过独立 SQLite 档案按需找回原文](figures/01-cross-session.svg)

## 1.1.0 新版功能

- **主题目录**。可以从「人、事、约定、日子、素材」浏览。同一条原文可在多个主题和日期入口出现。
- **项目现状卡**。记录当前做法、核实日期和证据 ID，方便从现状跳回原文。
- **日记与情绪**。增量导入 Markdown 和纯文本。可按日期、主题和情绪筛选。日志支持项目符号开头的 `【事】`，过滤文档模板。
- **固定记录**。支持手动固定、解固定和记录理由。目录、检索与原文回读通过只读 MCP 提供。
- **分批语义检索**。全文无匹配时继续做字面兜底，语义按查询范围分批精确算分。每批读取最多 1,536 个向量。

```mermaid
flowchart LR
    A["DSH 日志和文档"] --> B["增量导入"]
    B --> C["SQLite 原文和证据"]
    C --> D["主题目录和现状卡"]
    C --> E["FTS5 与分批向量"]
    D --> F["stdio MCP"]
    E --> F
    F --> G["按 ID 同源回读"]
```

[文档与目录快速开始](docs/QUICKSTART.md#document-import) · [升级与回退说明](docs/UPDATE-1.1.0.md)

## 一条命令体验

在仓库根目录，用 Python 3.12 执行。Windows 有多个 Python 时可用 `py -3.12 -X utf8 quickstart.py`。

```sh
python -X utf8 quickstart.py
```

它会导入两场**虚构 DSH 会话**，在 `runtime/demo/` 建好演示库，现场找回第一场里的测试短语，并生成 Claude Desktop 和 Cursor 的本机配置片段。重复执行会跳过已导入的消息。

| 客户端 | 连接方式 |
|---|---|
| DSH | 按 [DSH 私有预设样例](examples/dsh-profile.example.yml) 配置，再做[真实双会话验收](docs/ARCHITECTURE.md#dsh) |
| Claude Desktop | 合并生成的 `claude_desktop_config.example.json` 中的服务条目。 [Claude Desktop 指南](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) |
| Cursor | 合并生成的 `cursor-mcp.example.json` 中的服务条目。 [Cursor MCP 文档](https://prod.cursor.com/docs/mcp) |

[客户端配置与验收](docs/QUICKSTART.md#clients) · [手动填写路径的 config.example.json](examples/config.example.json) · [从空库复建的架构手册](docs/ARCHITECTURE.md)

**部署与隐私边界。** 基础层只用 Python 标准库与支持 FTS5 trigram 的 SQLite，客户端按需启动本地进程。DSH 是配套日志导入的主入口，Claude Desktop 和 Cursor 的配置用于查询已经导入的档案。工具应只挂在获授权的入口，在线模型可能收到工具返回的片段。QQ 归档是[可选扩展](docs/ARCHITECTURE.md#optional-qq)。

## 重点是从命中回到证据

| 记录类型 | 回读时如何理解 |
|---|---|
| `transcript` | 已采集的用户或助手可见对话，保留角色、时间及来源 |
| `spoken` | 渠道已确认发送的原话。送达记录无法证明话里的内容为真 |
| `attempt` | 尝试发送、未送达或送达证据不足，默认从 MCP 检索和回读中排除 |
| `summary` | 导入的摘要或资料，引用时保留它的记录类型 |

搜索可以跨同一库的多场会话。按记录 ID 展开上下文时，只从同一个 `source + session` 取邻近记录。这个约束给 Agent 提供可核对的出处和角色，回答仍需要判断证据是否充分。

用 `python -X utf8 verify.py` 可复测双会话导入、旧约定找回、同会话回读、重复导入不增行、坏文件回滚、索引重建及备份恢复。实际 DSH、Claude Desktop 和 Cursor 的界面接入需在各自安装版本上验收。

## 同类工程与方案取舍

SQLite、MCP 和混合检索已经有不少公开实现。下面按公开资料概括各工程的侧重点。

| 工程 | 公开资料中的侧重点 |
|---|---|
| [agentmemdb](https://pypi.org/project/agentmemdb/) | 多个 Agent 读写同一 SQLite 库，提供编辑历史、线程和实体工具 |
| [janbjorge / rekal](https://github.com/janbjorge/rekal) | 跨会话本地记忆，融合 BM25、向量与时效 |
| [omnidb-server](https://pypi.org/project/omnidb-server/) | SQLite WAL、FTS5 与稠密向量的 RRF 融合，再按时效和频率重排 |
| [semantic-memory-mcp](https://pypi.org/project/semantic-memory-mcp/1.0.2/) | 单文件 Python MCP 服务，用 FTS5、sqlite-vec 和 RRF 查询记忆 |
| [ad64001 / dsh-conversation-memory](https://github.com/ad64001/dsh-conversation-memory) | DSH 单场会话的原文归档、检索和上下文压缩后的引用回读 |
| **SQLite MCP Memory** | 可独立迁移的跨会话原文档案，强调证据分类、同源同会话回读，以及可重复的验收和恢复 |

| 部署方式 | 适合怎样使用 |
|---|---|
| 托管记忆服务 | 由服务方管理基础设施，适合集中接入。保留、同步与访问边界按服务和配置确认 |
| 可编程记忆框架 | 适合需要自动提取或整合记忆、选择模型和存储后端的工程。自托管和依赖取决于部署方案。 [Mem0 Open Source](https://docs.mem0.ai/open-source/overview) |
| 本项目 | 面向个人或单机档案，数据主文件是 SQLite，提供一致性备份。基础全文检索不需要额外 Python 包，向量层按需安装 |

### 三个工程边界

- **并发与备份。** WAL 支持读写并行，活动写事务仍是串行的。多来源部署应按库串行调度导入。在线备份使用 SQLite Backup API 生成一致性快照。 [SQLite WAL](https://sqlite.org/wal.html) · [备份与恢复](docs/ARCHITECTURE.md#ops)
- **RRF 和时效。** 余弦相似度用于给向量候选排序，RRF 按名次融合全文和向量两路结果。90 天是融合后的默认半衰期，用于调节普通记录的重要性加成。固定、衰减只影响排序。 [RRF 论文](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf) · [排序公式](docs/ARCHITECTURE.md#retrieval)
- **ONNX 开销。** 语义层默认关闭，启用后用本地 CPU 推理并分批计算每个符合范围的有效向量。分批限制峰值内存，库增大时查询耗时仍可能上升。基础全文检索可独立运行。 [可选语义索引](docs/ARCHITECTURE.md#retrieval)

## 项目来源与许可

本项目根据实际使用的本地记忆架构整理。感谢 **DeepSeek Harness 团队**提供会话宿主，**SQLite 与 Python 团队**提供本地数据库组件，**Model Context Protocol** 提供传输和工具规范，**Sentence Transformers、Xenova 与 ONNX Runtime** 提供可选语义层的模型和运行组件。上述同类项目列作方案对照。 [第三方组件、算法与参考来源](NOTICE.md)

参考代码、文档、示意图和虚构样例采用 [MIT 许可](LICENSE)。依赖与可选下载的模型遵循各自上游许可。
