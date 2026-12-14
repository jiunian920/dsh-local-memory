# SQLite MCP Memory · 跨会话本地记忆库 v2.0.0 先行预览版

> **状态：先行预览（Preview，v2.0.0-preview）。** 核心的按需联想、相邻原话与事件级情绪回读已在演示库上通过 `verify.py` 自检；长期召回、学习效果、真实宿主适配以及可选向量/压缩路径仍需持续验证。上一个稳定版本是 `v1.1.0` 标签。试用前请先备份数据库，不要把预览版当作唯一档案或唯一备份。

**这是一个许愿式编程的产物。我完全没有编程基础，是个门外汉。**

**让 Agent 在新会话中找回旧对话里的约定，并说清楚是谁、在什么时候、在哪场会话说的。** 本项目用 SQLite 保存对话档案，FTS5 做全文检索，stdio MCP 提供只读查询。命中后可以按记录 ID 回读原文，语义检索可按需开启。

**⚠️ 免责声明与 AI 生成标注。** 这是非科班开发者的个人实验，供学习、研究与已授权的小范围测试。代码与文档由 AI 协助生成和修改，人类提出需求、参与架构取舍并负责实际使用与测试。检索可能遗漏或失准，重要事项应回到来源核验。

## 这次更新解决了什么

在第一场对话里，你说过「离线备份每周三检查一次，验收用语是青色风筝」。开了新对话，你只记得那只风筝。用它做线索，智能体可以找回当时的原话，再看紧接着的回答，核对当初到底约好了什么。

**v2.0.0 先行预览版新增按需自然联想和事件级情绪回读。** 联想沿用现有原文、全文索引与可选向量，返回一段带出处的旧话，线索不足时可以留白。三个 MCP 工具沿用原名，普通检索保持原来的返回格式。程序没有增加常驻服务，也不会自动把记忆写进每轮提示。

[升级与回退](docs/UPDATE-2.0.0.md) · [联想和情绪示例](docs/QUICKSTART.md#association) · [架构与复建手册](docs/ARCHITECTURE.md)

![两场 DSH 会话通过独立 SQLite 档案按需找回原文](figures/01-cross-session.svg)

## 做到了哪里

| 状态 | 范围 | 已知边界 |
| --- | --- | --- |
| 已复测 | 同一身份的多会话归档、按线索联想、相邻原话回读 | 主查询最多返回一段 108 字的历史引文。相邻回读限定在同一来源和会话，跳过可识别的系统时钟行，保留“晚安”这样的短回复。 |
| 已复测 | 同一篇日志里，区分对幼苗受损的难过和对朋友陪伴的开心 | 依赖原文中的明确标注。没有事件依据时保留文档级标签，转述和推测按候选处理。 |
| 已复测 | 重复导入、坏文件回滚、重建索引、备份恢复、只读 MCP 调用 | 公开版 v1.1.0 数据库可继续使用。请在自己的客户端核对工具发现、权限和历史保留方式。 |
| 小范围试用 | 本地原型曾通过一条简短线索唤回一段旧对话 | 换个说法可能找不到相关经历。原型用 12 个改写问题回放，6 个相关问题找回 4 个，6 个无关问题均留白。这批问题用于开发，公开包尚无独立的大样本命中率。 |
| 等待长期检验 | 能否在合适的时候想起往事、少犯同类错误，能否在规则变化后放下旧经验 | 找回原话后由智能体判断是否采纳。当前公开版没有自动因果推断、训练模型或自动形成长期经验的功能。 |
| 等待实测 | 不同宿主的真实费用、缓存命中、长会话压缩与大库延迟 | 本地检索不调用云端模型。工具定义、调用和返回的文字都可能占用上下文，部分宿主还会在后续请求中携带旧结果。 |

**关于学习效果。** 开发阶段用本地 Qwen3 做过一次三选一试验。12 个虚构情景，每组每题试 3 次，共 108 次。只看当前情境答对 18/36，加入旧原话答对 17/36，加入已知更正答对 27/36。更正包含直接线索，实验也预先给出了事件关联。长期使用时智能体能否自己发现错误、找到更正并调整做法，仍需观察。公开包未附带该实验或模型权重，仓库自检验证软件行为。

## 一条命令体验

在仓库根目录，用 Python 3.12 执行。Windows 有多个 Python 时可用 `py -3.12 -X utf8 quickstart.py`。

```sh
python -X utf8 quickstart.py
```

它会导入两场**虚构 DSH 会话**，在 `runtime/demo/` 建好演示库，现场找回第一场里的测试短语，并生成 Claude Desktop 和 Cursor 的本机配置片段。重复执行会跳过已导入的消息。

可以再试一次按需联想。下面第二行使用全新演示库的首条记录编号，已有库请换成上一步返回的 `id`。

```sh
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo associate "青色风筝"
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo associate --after 1
```

第一条结果来自 `demo-session-a` 的用户，第二条是同会话里助手关于恢复检查的回复。返回 `null` 表示本次留白。短主题多次出现时，`mention: true` 表示命中的是其中一次。

### 让事件和感受对应起来

同一上午，移苗失手和得到朋友陪伴可以各写一行。下面两行共享经历名，各自保留感受指向。

```text
【事】碰伤幼苗｜经历：菜园｜情绪：难过｜指向：幼苗受损｜原话：有点心疼
【事】一起重种｜经历：菜园｜情绪：开心、踏实｜指向：朋友的陪伴｜原话：一下子松了口气
```

按情绪查询时，`mood` 保留整篇索引，`mood_scope` 标明命中范围。若命中事件，`feeling` 给出正文行号、原话和所指的具体方面。也可以记录感受者、时间和依据。参见[完整虚构样例](examples/diary/2026-12-01-example.md)。

原有的主题目录、项目现状卡、固定记录、全文和分批语义检索继续可用。参见[文档与目录快速开始](docs/QUICKSTART.md#document-import)。

## 客户端接入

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
