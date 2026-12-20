# 来时路

**v2.0.0-preview.3 · 预览版**　[快速开始](docs/QUICKSTART.md) · [升级与回退](docs/UPDATE-2.0.0.md#preview-3) · [架构与复建](docs/ARCHITECTURE.md)

在上一场聊天里，你说过「离线备份每周三检查一次，验收用语是青色风筝」。换了一个对话窗口，你问「之前说好每周几检查离线备份？」《来时路》可以按这句话找回当时的记录，再沿着出处读到对方紧接着的回答。

**这是一个许愿式编程的产物。我完全没有编程基础，是个门外汉。**

**让 Agent 在新会话中找回旧对话里的约定，并说清楚是谁、在什么时候、在哪场会话说的。** 本项目用 SQLite 保存对话档案，FTS5 做全文检索，stdio MCP 提供只读查询。命中后可以按记录 ID 回读原文，语义检索可按需开启。

**⚠️ 免责声明与 AI 生成标注。** 这是非科班开发者的个人实验，供学习、研究与已授权的小范围测试。代码与文档由 AI 协助生成和修改，人类提出需求、参与架构取舍并负责实际使用与测试。检索可能遗漏或失准，重要事项应回到来源核验。

## 一分钟试用

用 Python 3.12 在仓库根目录运行。基础功能使用标准库，SQLite 需要支持 FTS5 trigram。Windows 装了多个 Python 时，可把 `python` 换成 `py -3.12`。

```sh
python -X utf8 quickstart.py
```

这条命令用两场虚构会话建好 `runtime/demo/` 演示库，打印原话、会话和记录编号，并生成客户端配置样例。再试一次普通检索和一次相邻回读。第二行的编号适用于新建的演示库。

```sh
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo search "之前说好每周几检查离线备份？"
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo associate --after 1
```

第一条应找回 `demo-session-a` 里的「每周三」。第二条沿同一会话读到助手当时关于恢复检查的答复。

![两场 DSH 会话通过独立 SQLite 档案按需找回原文](figures/01-cross-session.svg)

## 日常使用

| 想做的事 | 入口 | 工作方式 |
|---|---|---|
| 查找以前的约定 | `search` 或 MCP 的 `search_memory` | 先找精确短语，命中少时再用问句里的线索和二字对象补找。按主题筛选时，在选定范围内统计和排序。可选本地向量。 |
| 想起一段旧话 | `associate` 或 `search_memory` 加 `associate: true` | 最多返回一段带来源的原话，线索不足时可留白。可以再读相邻一句。 |
| 让新会话、日记、资料入库 | [持续同步](docs/QUICKSTART.md#sync) | 启动 `sync` 后自动发现匹配的 DSH 会话和文档。先提交原文与全文索引，选配模型后优先补新片段。 |
| 聊天时偶尔想起旧事 | [DSH 私人桌面插件](docs/QUICKSTART.md#desktop-recall) | 默认关闭。开启后按当前消息和最近两条有效输入筛选，每回合最多一条引文，最长 30 字。 |
| 记录一件事带来的不同感受 | [日记和事件](docs/QUICKSTART.md#document-import) | 按事件查询原话、所指和行号，支持文档级标签和候选情绪。 |

### 试用持续同步

先运行上面的演示命令，再执行下面这一行。它检查两份虚构会话、一份示例日记和一份项目文档，然后退出。

```sh
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo sync examples/sync.example.json --once
```

去掉 `--once` 即持续运行，约每三秒检查一次。按 **Ctrl+C** 停止。换成自己的资料时，请单独建库，核对身份、会话预设、工作目录和来源。实际可查时间取决于宿主落盘、文件大小和本机负载。压缩会话需安装 [Zstandard 依赖](requirements-dsh.txt)。[配置示例](examples/sync.example.json) · [可选向量模型](docs/ARCHITECTURE.md#retrieval)

### 从上一预览版升级

先备份，再让新版程序读取原公开版 `schema 2` 数据库。原库路径、身份和三个 MCP 工具名沿用旧配置，原有的单来源 `--watch` 命令仍可用。需要换回旧版时先停同步、关闭可选插件，再把客户端指回原程序。[升级与回退步骤](docs/UPDATE-2.0.0.md#preview-3)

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

搜索可以跨同一库的多场会话。按记录 ID 展开上下文时，只从同一个 `source + session` 取邻近记录。多个来源提到同一件事时，第一条可能只是相关的说明文档。问「每周几检查备份」时，先找到明确写着日期的原话，再作答。

### 让事件和感受对应起来

同一上午，移苗失手和得到朋友陪伴可以各写一行。下面两行共享经历名，各自保留感受指向。

```text
【事】碰伤幼苗｜经历：菜园｜情绪：难过｜指向：幼苗受损｜原话：有点心疼
【事】一起重种｜经历：菜园｜情绪：开心、踏实｜指向：朋友的陪伴｜原话：一下子松了口气
```

按情绪查询时，`mood` 保留整篇索引，`mood_scope` 标明命中范围。若命中事件，`feeling` 给出正文行号、原话和所指的具体方面。也可以记录感受者、时间和依据。参见[完整虚构样例](examples/diary/2026-12-01-example.md)。

原有的主题目录、项目现状卡、固定记录、全文和分批语义检索继续可用。参见[文档与目录快速开始](docs/QUICKSTART.md#document-import)。

## 已验证的范围

```sh
python -X utf8 verify.py
python -X utf8 verify.py --desktop
```

第一条在临时库验证双会话检索、自然问句、范围内排序、同步、重试、回读、备份恢复和只读 MCP。第二条另需 Node.js，用模拟的 DSH 事件核对桌面插件。可选压缩日志和本地模型另有[复验方法](docs/UPDATE-2.0.0.md#preview-3)。

真实客户端的插件兼容性、长期命中率和自动提示的打扰程度仍需在各自环境观察。旧经历可供智能体判断，经验纠错与长期学习效果尚待验证。命中记录后可以回到原文核对。

## 同类工程与方案取舍

SQLite、MCP 和混合检索已经有不少公开实现。下面按公开资料概括各工程的侧重点。

| 工程 | 公开资料中的侧重点 |
|---|---|
| [agentmemdb](https://pypi.org/project/agentmemdb/) | 多个 Agent 读写同一 SQLite 库，提供编辑历史、线程和实体工具 |
| [janbjorge / rekal](https://github.com/janbjorge/rekal) | 跨会话本地记忆，融合 BM25、向量与时效 |
| [omnidb-server](https://pypi.org/project/omnidb-server/) | SQLite WAL、FTS5 与稠密向量的 RRF 融合，再按时效和频率重排 |
| [semantic-memory-mcp](https://pypi.org/project/semantic-memory-mcp/1.0.2/) | 单文件 Python MCP 服务，用 FTS5、sqlite-vec 和 RRF 查询记忆 |
| [ad64001 / dsh-conversation-memory](https://github.com/ad64001/dsh-conversation-memory) | DSH 单场会话的原文归档、检索和上下文压缩后的引用回读 |
| **来时路** | 可独立迁移的跨会话原文档案，强调证据分类、同源同会话回读，以及可重复的验收和恢复 |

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
