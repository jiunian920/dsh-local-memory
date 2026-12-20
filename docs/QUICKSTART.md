
# 快速开始与 MCP 客户端配置

以下命令在仓库根目录执行。需要 Python 3.12，以及 Python 内置 SQLite 所支持的 FTS5 trigram。Windows 可以用 `py -3.12` 代替 `python`。

```sh
python -X utf8 quickstart.py
```

这条命令在 `runtime/demo/` 建立演示库，导入两场虚构 DSH 会话并检索第一场的测试短语。首次运行会新增四条可见消息，再运行应跳过四条重复消息。终端会打印命中的会话及记录 ID。脚本还会生成带本机绝对路径的 Claude Desktop 和 Cursor 配置片段。

<a id="clients"></a>

## 连接到一个客户端

把 `mcpServers` 下的 `local-memory` 项合并进现有配置，保留已经配置好的其他服务。生成文件是本机配置片段，适合先用虚构演示库测试。若更换到自己的库，请同时核对 `--db` 和 `--actor`。

| 客户端 | 从哪里开始 |
|---|---|
| DSH | 使用 [DSH 私有预设样例](../examples/dsh-profile.example.yml)。从生成的 JSON 抄入同一组解释器和参数，按[配置与双会话验收](ARCHITECTURE.md#dsh)加载 |
| Claude Desktop | 使用生成的 `runtime/demo/claude_desktop_config.example.json`。从应用的开发者设置找到当前使用的 `claude_desktop_config.json`，合并后退出并重开客户端。[Claude Desktop 指南](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) |
| Cursor | 使用生成的 `runtime/demo/cursor-mcp.example.json`。合并到受信任项目的 `.cursor/mcp.json`，确认配置包含 `"type": "stdio"`。[Cursor MCP 文档](https://prod.cursor.com/docs/mcp) |

如需手动填路径，使用 [通用 JSON 样例](../examples/config.example.json)。需要替换的三个值是 Python 可执行文件、`mcp_server.py` 和 SQLite 文件的绝对路径。Cursor 手填时在 `local-memory` 下再加 `"type": "stdio"`。在 JSON 中，Windows 路径可以写成使用正斜杠的形式，也可以把反斜杠写成 `\\`。路径含空格时直接作为一个 JSON 字符串填写。

<a id="document-import"></a>

## 增量导入日记和文档

使用演示库可直接试用主题、日记和固定记录。

```sh
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo topics examples/topics.json
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo import-docs examples/diary --source demo-diary --diary --event-log
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo import-docs examples/projects --source demo-project
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo directory 事 --topic 示例项目
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo search "按情绪查" --mood 踏实
```

`--source` 是自己为资料目录取的稳定标签。重复扫描同一目录时沿用它。文档按相对文件名定位，同一个文件更新后沿用记录 ID。扫描 Markdown 和纯文本，跳过文件名以 `_` 开头或含「模板」的文件。

文档可在开头的 `<!-- memory … -->` 注释中放 JSON 元数据。用 `--diary` 启用日记视图。用 `--event-log` 提取日志正文里 `- 【事】完成验证 ｜ 情绪：踏实｜期待` 这类标记。详情见[示例日记](../examples/diary/2026-12-01-example.md)和[现状卡样例](../examples/projects/current.md)。

<a id="sync"></a>

## 持续同步选定来源

先用演示库和样本路径测试。实际使用时，把参数换成有权导入的本机日志或文档目录，并沿用已有库的 `--actor` 和 `--source`。监听日志时，一并核对文件头里的会话 ID 和预设。

```sh
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo import-dsh examples/session-a.jsonl --source desktop --session demo-session-a --preset demo-private --watch
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo import-docs examples/diary --source demo-diary --diary --event-log --watch
```

两条命令分别在各自的终端运行。进程每约三秒检查一次选定来源。源文件变化后按原导入规则写入，事务提交后全文检索即可看见记录。遇到尚在写入或解析失败的文件，本轮回滚，之后重试。终端会记录成功提交时间或错误。压缩 DSH 日志仍需安装 [压缩支持依赖](../requirements-dsh.txt)，可选向量索引用原来的 `index` 命令重建或补写。

按 **Ctrl+C** 停止监听。已有记录和索引可继续使用。每个 `import-dsh --watch` 只关注指定日志；打开另一场 DSH 会话后，按新会话的日志路径和 ID 另行启动。删除源文件不会删除已归档的记录。

<a id="association"></a>

## 自然联想和事件情绪

先在根目录执行 `python -X utf8 quickstart.py`，再试下面的查询。相邻查询中的数字取自联想结果的 `id`。示例编号适用于新建的演示库。

```sh
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo associate "青色风筝"
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo associate --after 1
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo associate --before 2
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo import-docs examples/diary --source demo-diary --diary --event-log
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo search "幼苗" --mood 难过
python -X utf8 memory.py --db runtime/demo/memory.sqlite3 --actor demo search "重种" --mood 开心
```

最后两个结果应指向同一篇日记的两行，`feeling.aspect` 分别为「幼苗受损」和「朋友的陪伴」。只给整篇日记标注情绪时，`mood_scope` 为 `document`。

使用客户端时，下面是同一组工具的参数示例。读到的历史材料会进入客户端的对话流程，能否保留在后续上下文中由宿主决定。

| 工具 | 参数 | 返回 |
| --- | --- | --- |
| `search_memory` | `{"query":"青色风筝","associate":true}` | 一条历史引文或 `null` |
| `read_memory_context` | `{"id":1,"neighbor":"after"}` | 后一句或 `null` |
| `search_memory` | `{"query":"重种","mood":"开心"}` | 带情绪范围的文档列表 |

联想模式只接受 `query` 和 `associate`。相邻模式只接受 `id` 和 `neighbor`。普通检索时省略这两个新增选项。可选向量层沿用原有索引，详见[语义检索说明](ARCHITECTURE.md#retrieval)。

## 验收与排障

1. 在客户端确认看到 `search_memory`、`read_memory_context` 和 `browse_memory_directory`。名称可能带宿主命名空间。
2. 用虚构演示库试问「请用本地记忆工具找出此前约定的验收短语，再核对原文来自哪场会话。」预期短语为「青色风筝」，来自 `demo-session-a` 的用户原话。
3. 如果客户端看不到工具，检查解释器、脚本和数据库路径，以及宿主的 MCP 日志。命令行可用 `python -X utf8 verify.py` 独立检查 stdio 初始化、工具列表和调用。
4. 使用自己的资料时，按[导入真实 DSH 日志](ARCHITECTURE.md#quickstart)替换数据源。通过 MCP 可以读取已经导入的档案。要归档其他客户端自己的聊天记录，需要另外编写对应的导入适配器。
5. 这里提供的是配置格式和协议样例。真实客户端的工具发现及调用以各自安装版本为准。仅在受信任的私有入口启用；在线模型可能收到工具返回的片段。

[架构、可选向量索引、备份恢复和权限设计](ARCHITECTURE.md)
