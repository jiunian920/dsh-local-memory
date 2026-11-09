# 来源与第三方组件说明

本仓库的参考实现根据一个本地记忆系统的实际架构重新编写，涵盖 DSH 日志导入、SQLite 归档、全文搜索、证据回读和一致性备份。仓库由 AI 协助编写，人类提出需求、参与架构取舍与测试。项目代码、配套文档、示意图和虚构示例的许可见 [LICENSE](LICENSE)。

## 运行时组件与外部资源

下列软件和模型由使用者在自己的环境安装或下载。仓库包含依赖声明、接口调用和模型校验信息。各组件以使用者实际取得版本的许可文件和随附声明为准。

| 组件或来源 | 在本项目中的用途 | 上游许可或规范 |
|---|---|---|
| DeepSeek Harness 与 Cordis | DSH 宿主与 MCP 客户端配置示例 | [DeepSeek Harness 许可](https://github.com/deepseek-ai/deepseek-harness/blob/master/LICENSE) |
| Python 3.12 与 `sqlite3` | 标准库运行环境和 SQLite 连接 | [Python 许可](https://docs.python.org/3.12/license.html) |
| SQLite 与 FTS5 | 事务、备份、全文检索 | [SQLite 公有领域声明](https://sqlite.org/copyright.html) |
| Model Context Protocol | stdio JSON-RPC、工具发现与调用 | [MCP 规范](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) |
| python-zstandard | 可选的压缩会话解码 | [项目及随附许可](https://github.com/indygreg/python-zstandard) |
| ONNX Runtime | 可选的本地 CPU 推理 | [ONNX Runtime 许可](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) |
| Hugging Face Tokenizers | 可选的模型分词 | [Tokenizers 许可](https://github.com/huggingface/tokenizers/blob/main/LICENSE) |
| NumPy | 可选的向量计算 | [NumPy 许可](https://github.com/numpy/numpy/blob/main/LICENSE.txt) |
| Sentence Transformers · `paraphrase-multilingual-MiniLM-L12-v2` | 基础句向量模型 | [原模型卡及其 Apache-2.0 标注](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) |
| Xenova · 同名 ONNX 转换版 | 可选下载的量化权重和分词器，使用修订 `2c4055b12046f11709e9df2c122e59ffbdc2f900` | [转换版固定修订](https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/tree/2c4055b12046f11709e9df2c122e59ffbdc2f900) |

## 算法与相关工程

排序融合采用 Gordon V. Cormack、Charles L. A. Clarke、Stefan Büttcher 在 SIGIR 2009 提出的 Reciprocal Rank Fusion。阈值、分块大小和时间衰减是本项目的工程设置。 [RRF 原始论文](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf)

README 的「相关工程」收录用于对照的实现。QQ 部分只描述可选的账本接入方法和数据契约。公开包中的样例为虚构文本，公开包的内容以仓库文件为准。
