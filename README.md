# Code Scan Agent

这个目录是独立的 `code-scan` v1 实现工作区。

## 当前状态

- 运行时现在仅支持 OpenAI。
- `llm.provider` 必须设置为 `openai`。
- `mock`、`anthropic` 和 `dashscope` 不再是合法的 provider 取值。
- 如果缺少 OpenAI SDK、API key，或客户端初始化失败，程序会立即以 `configuration error: ...` 启动失败，CLI 退出码为 `2`。

## 文档

- 建议先从渐进式阅读导航开始：[`docs/README.md`](./docs/README.md)
- 项目总览：[`docs/code-scan-project-overview.md`](./docs/code-scan-project-overview.md)
- 架构导航：[`docs/code-scan-agent-architecture.md`](./docs/code-scan-agent-architecture.md)
- 发现流程导航：[`docs/code-scan-discovery-framework-analysis.md`](./docs/code-scan-discovery-framework-analysis.md)
- 实现细节导航：[`docs/code-scan-implementation-details.md`](./docs/code-scan-implementation-details.md)

不要一次性把长篇设计文档整体加载进上下文。请从 [`docs/README.md`](./docs/README.md) 开始，沿着入口页逐步阅读，只查看当前任务需要的主题文件。
`docs/longform/` 下的文件是供人工抽查细节时使用的长文参考。代理不应整篇读取这些文章；应先从入口页进入，再只查阅所需章节。

## 仓库结构

项目将所有运行产物放在固定目录下：

- `configs/`：存放配置文件。
- `prompts/scanners/`：存放扫描器提示词和注册表输入。
- `scripts/`：存放发现脚本和能力元数据。
- `artifacts/generated/`：存放生成的辅助文件。
- `artifacts/runs/<scan_id>/`：存放单次扫描运行及其完整产物链。

每次成功完成的运行预期会生成：

- `scanner_registry.json`
- `architecture_profile.json`
- `script_match.json`
- `interfaces.json`
- `validation_report.json`
- `tasks.json`
- `task_facts.jsonl`
- `findings.raw.jsonl`
- `findings.candidates.json`
- `findings.final.jsonl`
- `run_state.json`
- `events.jsonl`
- `summary.json`

## 安装

安装包本体以及 OpenAI 依赖：

```bash
python3 -m pip install -e '.[openai]'
```

## 配置

最小配置如下：

```yaml
llm:
  provider: openai
  model: glm-5
  verifier_model: glm-5
  api_key:
  base_url:
  temperature: 0.1
```

凭据解析顺序如下：

- 优先使用 `llm.api_key`。
- 如果它为空，程序会读取 `OPENAI_API_KEY`。
- 如果两者都不可用，扫描流程开始前就会启动失败。

如果你使用的是兼容 OpenAI 的网关，请保持 `provider: openai`，并通过设置 `base_url` 来接入，而不是改成其他 provider 名称：

```yaml
llm:
  provider: openai
  model: glm-5
  verifier_model: glm-5
  api_key:
  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1
  temperature: 0.1
```

## CLI 用法

在当前目录下本地运行整条流水线：

```bash
PYTHONPATH=src OPENAI_API_KEY=your-key python3 -m code_scan_agent.cli scan \
  --project-root tests/fixtures/apps/fastapi_auth_demo \
  --categories authorization \
  --scan-id demo-fastapi-auth
```

```bash
PYTHONPATH=src OPENAI_API_KEY=your-key python3 -m code_scan_agent.cli resume --scan-id demo-fastapi-auth
```

```bash
PYTHONPATH=src OPENAI_API_KEY=your-key python3 -m code_scan_agent.cli verify --scan-id demo-fastapi-auth
```

## 测试

自动化测试不需要真实网络访问。测试套件会注入一个假的 OpenAI SDK 来覆盖成功路径。

推荐执行以下校验命令：

```bash
python3 -m unittest discover -s tests/unit -q
```

```bash
python3 -m pytest tests/unit tests/integration -q --capture=no
```

如果你使用的是规格文档中推荐的 Conda 环境，请将 `python3` 替换为：

```bash
/home/lb/miniconda3/bin/conda run -n code-scan-agent python
```
