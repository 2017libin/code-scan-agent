# 代码扫描 Agent 架构设计文档

> 这是 `docs/longform/` 下的长文参考文件，仅供人类补查细节，不供 agent 直接整篇读取。agent 必须先从入口页开始，只能按需局部查阅本文件。

## 1. 背景

目标是设计一个面向代码接口安全分析的多 Agent 扫描系统，但其内核不应是“所有步骤都交给 Agent 对话推理”，而应更接近 AIPyApp 的思路：让 Python 运行时先完成机械、可复用、可验证的工作，再让 Agent 负责规划、修正、解释与裁决。系统围绕“代码执行层提取事实、Agent 基于事实做判断、结果结构化沉淀”三条主线展开，尽量降低上下文污染，提高扫描稳定性与结果可解释性。

你当前的核心思路可以归纳为：

1. 主 Agent 优先判断是否存在可复用的 Python 脚本或命令行能力，没有时再由子 Agent 生成脚本并执行接口提取。
2. 主 Agent 基于脚本输出生成任务队列，每个接口对应一个扫描任务。
3. 每个任务优先由 Python 检查器提取事实证据，再启动隔离的扫描子 Agent 基于这些事实进行漏洞分析。
4. 各扫描子 Agent 之间上下文完全隔离，避免分析噪声互相污染。
5. 主 Agent 先通过 Python 聚合层做去重、归并和规则校验，再交给验证子 Agent 进行综合研判。
6. 主 Agent 输出最终漏洞清单，并将结果持久化到 `jsonl` 文件。

## 2. 设计目标

### 2.1 核心目标

- 自动发现代码中的接口定义、路由、入口函数或 RPC/SDK 暴露面。
- 将机械、可重复的扫描步骤尽量沉淀为 Python 脚本或检查器。
- 将扫描任务细粒度拆分到“单接口”级别，便于隔离、重试和并发控制。
- 支持扩展漏洞扫描子 Agent，并根据用户输入动态激活不同扫描器。
- 让不同漏洞扫描子 Agent 在完全隔离的上下文中工作，并尽量基于代码执行层产出的事实进行分析。
- 通过 Python 聚合层和验证子 Agent 对多来源结果进行去重、佐证、降噪和风险定级。
- 将最终结果结构化持久化为 `jsonl`，方便后续接入检索、报表、复测和 CI。

### 2.2 非目标

- 不负责真正执行外部攻击流量或破坏性验证。
- 不强依赖某一种编程语言或框架。
- 不在第一版中追求复杂的多轮协同通信，优先保证流程清晰、结果可控。

## 3. 总体架构

```text
+----------------------+
|      主 Agent        |
| Orchestrator / Lead  |
+----------+-----------+
           |
           v
+----------------------+
| 脚本评估/生成子 Agent |
| Script Planner       |
+----------+-----------+
           |
           v
+----------------------+
| Python 执行层         |
| Discovery / Checks   |
+----------+-----------+
           |
           v
+----------------------+
|   任务生成与调度层     |
| Task Queue / Planner |
+----+------------+----+
     |            |
     | task[i]    | task[n]
     v            v
+----------------------+
| Python 事实提取器     |
| Per-task Checkers    |
+----+------------+----+
     |            |
     | facts[i]   | facts[n]
     v            v
+---------+   +---------+
| 扫描 Agent |   | 扫描 Agent |
| Scanner-1 |   | Scanner-N |
+----+----+   +----+----+
     |             |
     +------+------+ 
            |
            v
+----------------------+
| Python 聚合与规则层   |
| Merge / Dedup / Rank |
+----------+-----------+
           |
           v
+----------------------+
|    验证子 Agent       |
| Verification Agent   |
+----------+-----------+
           |
           v
+----------------------+
| 结果汇总与 JSONL 落盘  |
| Report + Persistence |
+----------------------+
```

## 4. Agent 分层设计

### 4.1 主 Agent

主 Agent 是唯一拥有全局视角的协调者，职责包括：

- 接收用户输入的扫描范围、代码目录、风险偏好和输出路径。
- 解析用户指定的漏洞扫描范围，例如仅扫 `SQL 注入`、`鉴权`、`SSRF`，或启用“全量扫描”。
- 在进入接口发现和任务创建之前，先校验用户要求的扫描类别是否已经在扫描器注册表中注册。
- 优先搜索并复用已有 Python 脚本、CLI 或静态分析能力。
- 在缺失能力时启动子 Agent 生成或修正脚本。
- 生成任务列表并维护任务状态。
- 根据用户输入和扫描器注册表，决定每个任务需要激活哪些漏洞扫描子 Agent。
- 先调度 Python 执行层提取事实，再启动漏洞扫描子 Agent，并控制并发度、超时和重试。
- 收集扫描结果，先交由 Python 聚合层预处理，再组织交由验证子 Agent 复核。
- 汇总最终漏洞报告并写入 `jsonl` 文件。

主 Agent 不直接做细粒度漏洞分析，也不承担机械扫描工作，重点放在编排、治理、修正和持久化。

### 4.2 接口发现子 Agent

接口发现子 Agent 的职责是枚举系统可扫描目标，输出统一接口清单。这里建议吸收 AIPyApp 的思路，把“发现接口”尽量沉淀为可执行的 Python 脚本，而不是完全依赖一次性对话推理。

推荐采用两阶段策略：

1. 先判断仓库里是否已有可复用的 Python 脚本、CLI 工具或静态分析脚本可用于接口枚举。
2. 如果没有，再由子 Agent 生成一个临时或项目内脚本，并执行该脚本提取接口。

这样做的好处是：

- 接口提取逻辑可以复用，而不是每次重新推理。
- 脚本输出更容易标准化，便于接入任务队列。
- 发现过程可调试、可复现、可单独迭代。
- 后续可以逐步从“Agent 驱动”过渡到“脚本主导，Agent 补强”。

它可以通过以下信号识别接口：

- Web 路由定义，如 `router.get/post`、`app.use`、`@RequestMapping`。
- RPC 服务定义，如 gRPC、Thrift、GraphQL resolver。
- SDK 或内部服务暴露方法。
- Controller、Handler、Service Entry 等约定目录。

建议输出的接口字段包括：

- `interface_id`
- `name`
- `method`
- `path`
- `module`
- `file_path`
- `line`
- `framework`
- `auth_hint`
- `input_schema_hint`

该 Agent 的输出应该尽量偏“事实枚举”，避免在此阶段做过多漏洞结论。

#### 4.2.1 脚本优先策略

接口发现阶段建议遵循下面的执行顺序：

```text
Step 1: 搜索仓库中已有的接口发现能力
Step 2: 评估是否可直接复用
Step 3: 若可复用，直接运行并解析输出
Step 4: 若不可复用，由 Agent 生成 Python 脚本
Step 5: 执行脚本，生成标准化接口清单
Step 6: 如有必要，由 Agent 对脚本输出做补充归并
```

主 Agent 或专门的“脚本评估/生成子 Agent”可以优先搜索以下对象：

- `scripts/`、`tools/`、`bin/` 目录下已有脚本
- Swagger/OpenAPI 导出工具
- 框架自带路由枚举命令
- AST 分析脚本
- 过往扫描产物中的接口清单文件

如果找到了已有脚本，优先复用，而不是重新生成。只有在以下情况才建议生成新脚本：

- 仓库中不存在可直接用于接口发现的脚本
- 已有脚本输出格式不稳定或缺少关键字段
- 项目框架特殊，需要定制规则
- 需要做跨语言、多目录的统一提取

#### 4.2.2 为什么沉淀为 Python 脚本

把接口发现能力沉淀为 Python 脚本，本质上是在“Agent 推理”之外增加一个可复用执行层，这和 AIPyApp 提倡的“代码即行动空间”是相通的。

具体收益包括：

- Python 更适合处理 AST、正则、目录遍历、JSON 输出等机械工作。
- 脚本可以独立测试，不必每次都依赖模型重新理解仓库。
- Agent 可以把精力放在“是否要生成脚本、如何修正脚本、如何解释结果”上，而不是亲自逐行做提取。
- 当项目规模变大时，脚本式提取通常比纯 prompt 推断更稳定。

#### 4.2.3 推荐脚本输入输出

建议接口发现脚本固定使用结构化输入输出。

输入参数示例：

- `--project-root`
- `--framework`
- `--output`
- `--include`
- `--exclude`

输出建议为 JSON 文件或 JSONL 文件，字段包括：

- `interface_id`
- `method`
- `path`
- `file_path`
- `line`
- `framework`
- `handler`
- `source`

推荐约定脚本路径，例如：

- `scripts/discover_interfaces.py`
- `artifacts/generated/discover_interfaces.py`

其中：

- 稳定沉淀版脚本可以放在 `scripts/`
- 由 Agent 临时生成的脚本可以放在 `artifacts/generated/`

#### 4.2.4 Agent 与脚本的职责分工

建议不要把接口发现完全交给脚本，也不要完全交给 Agent，而是做职责拆分：

- Agent 负责判断是否已有脚本可复用
- Agent 负责生成或修正脚本
- Python 脚本负责大规模、可重复的接口提取
- Agent 负责补齐脚本难以判断的语义信息，例如鉴权提示、输入结构提示、模块归类

### 4.3 任务生成器

任务生成器可以由主 Agent 内部实现，不一定单独拆成 Agent。按 AIPyApp 思路，这一层更适合由 Python 代码直接完成，而不是交给 Agent 在对话中临时编排。它负责把接口清单映射为可调度任务，并为每个任务绑定对应的代码执行步骤。

这里建议把任务生成也沉淀为独立 Python 脚本，而不是只做成主 Agent 的内联逻辑。推荐增加一个专门的任务生成脚本，例如：

- `scripts/build_tasks.py`
- `artifacts/generated/build_tasks.py`

其中：

- 稳定版本放在 `scripts/`
- 临时生成或实验版本放在 `artifacts/generated/`

主 Agent 的职责不是手工逐条拼任务，而是优先复用这个脚本；如果仓库里没有合适脚本，再由 Agent 生成或修正脚本。

这里建议显式引入“扫描器注册表”概念。主 Agent 维护一组可扩展的漏洞扫描子 Agent 定义，例如：

- `auth-bypass-scanner`
- `idor-scanner`
- `sqli-scanner`
- `cmdi-scanner`
- `path-traversal-scanner`
- `ssrf-scanner`
- `deserialization-scanner`

每个扫描器都包含最少这些元数据：

- `scanner_id`
- `category`
- `description`
- `prompt_template`

主 Agent 只根据用户输入要求决定激活哪些扫描器，例如“只扫描注入类问题”或“重点看鉴权和越权”。

#### 4.3.1 任务生成脚本说明

任务生成脚本负责把接口发现结果和已经通过主 Agent 校验的扫描类别列表组合成标准化任务列表。它应该只做结构化映射与规则编排，不负责实际漏洞分析。

建议脚本支持如下输入：

- `--interfaces`：接口发现结果文件路径，例如 `artifacts/interfaces.json`
- `--requested-categories`：用户要求扫描的类别列表
- `--output`：任务列表输出文件路径，例如 `artifacts/tasks.json`

建议脚本完成以下工作：

- 读取接口清单
- 为每个接口生成唯一 `task_id`
- 生成标准化任务列表
- 将任务列表写入 `tasks.json`

建议脚本不负责以下内容：

- 不负责校验扫描类别是否已经注册
- 不负责运行扫描子 Agent
- 不负责提取事实
- 不负责聚合漏洞结果
- 不负责最终定级

扫描类别校验应前置到主 Agent。推荐流程如下：

1. 主 Agent 读取扫描器注册表
2. 主 Agent 解析用户输入的扫描类别
3. 主 Agent 校验这些类别是否已注册
4. 如果校验失败，直接返回错误并终止流程
5. 如果校验通过，再继续接口发现、任务创建和后续扫描

#### 4.3.2 推荐输入输出

任务生成脚本输入示意：

```bash
python scripts/build_tasks.py \
  --interfaces artifacts/interfaces.json \
  --requested-categories authorization,injection \
  --output artifacts/tasks.json
```

任务生成脚本输出结果建议为 JSON 数组，主 Agent 读取后直接进入后续检查器和扫描流程。

一个任务建议包含：

```json
{
  "task_id": "scan-auth-login-post",
  "interface_id": "auth.login",
  "requested_categories": [
    "authorization",
    "injection"
  ],
  "target": {
    "method": "POST",
    "path": "/api/login",
    "file_path": "src/auth/controller.ts",
    "line": 42
  },
  "status": "pending",
  "retry_count": 0
}
```

任务生成阶段还应负责：

- 去重，避免同一接口被重复扫描。
- 归一化路径和方法名。
- 根据已经通过校验的用户输入生成任务中的扫描类别字段。
- 为每个任务分配对应的 Python 检查器或规则集。
- 记录用户要求扫描什么，便于审计和复现。
- 生成可持久化的任务快照，避免任务状态只存在于对话上下文中。

#### 4.3.3 任务生成脚本示例输出

```json
[
  {
    "task_id": "scan-auth-login-post",
    "interface_id": "auth.login",
    "requested_categories": [
      "authorization",
      "injection"
    ],
    "target": {
      "method": "POST",
      "path": "/api/login",
      "file_path": "src/auth/controller.ts",
      "line": 42
    },
    "status": "pending",
    "retry_count": 0
  }
]
```

### 4.4 漏洞扫描子 Agent

漏洞扫描不应完全依赖子 Agent 从零推理。更适合的方式是：每个任务先由 Python 执行层提取基础事实，再由漏洞扫描子 Agent 对事实进行语义分析和漏洞判断。这样更符合 AIPyApp 的“先执行、后修正、再总结”的闭环。

漏洞扫描子 Agent 仍然是核心分析单元，但它的输入应当是“接口上下文 + 代码执行层产出的事实”，而不是未经整理的全量代码。设计原则如下：

- 单任务单上下文：每个 Agent 只接收当前接口所需最小上下文。
- 不共享历史对话：不同扫描 Agent 之间完全隔离。
- 输出结构化结果：即使没有发现，也要返回显式结论。
- 限制职责边界：只做“提出发现和证据”，不做最终裁决。

建议先由 Python 检查器完成以下工作：

- 定位 handler、service、DAO 等调用链片段
- 提取参数来源、鉴权中间件、数据库调用、文件操作、外部请求等事实
- 标记可能的危险 API、敏感 sink、缺失校验点
- 生成面向当前接口的结构化上下文包

在此基础上，每个扫描 Agent 再基于统一提示词模板，叠加不同漏洞类型的分析视角，例如：

- 鉴权与越权
- 输入校验缺失
- SQL/NoSQL/命令注入
- 路径穿越与文件读写风险
- 敏感信息泄露
- SSRF、重定向、反序列化

#### 4.4.1 可扩展扫描子 Agent 机制

漏洞扫描子 Agent 不应写死为固定几类，而应支持注册和扩展。推荐做法是把扫描器看成一组可插拔的能力单元，由主 Agent 按用户输入动态激活。

例如，用户可能给出以下输入：

- “只扫描 SQL 注入和命令注入”
- “重点看鉴权绕过、越权和敏感信息泄露”
- “先全量扫描，再对高危接口补扫 SSRF 和反序列化”

系统处理逻辑建议如下：

1. 主 Agent 解析用户输入，得到 `requested_categories`
2. 主 Agent 校验这些类别是否已经注册
3. 主 Agent 将扫描类别解析为可执行的扫描子 Agent 列表
4. 依次或并发启动对应的扫描子 Agent

这样做的收益是：

- 扫描能力可以逐步扩展，而不必重写主流程
- 用户可以按需控制扫描范围、成本和深度
- 扫描结果更容易解释，因为每条发现都能追溯到具体扫描器

#### 4.4.2 用户输入驱动的激活策略

建议把用户输入拆成三层控制信号：

- `include_categories`：用户明确要求扫描的漏洞类别
- `exclude_categories`：用户明确排除的漏洞类别

推荐的激活规则：

- 如果用户明确指定 `include_categories`，优先只激活这些类别对应的扫描器
- 如果用户指定 `exclude_categories`，则强制剔除相关扫描器
- 如果用户未指定类别，则由主 Agent 请求用户补充

这样主 Agent 的行为更可控，也更符合“用户要求决定执行路径”的原则。

### 上下文隔离原则

扫描 Agent 只应看到以下内容：

- 当前接口元数据
- Python 检查器提取出的关键事实
- 与该接口直接相关的代码片段
- 所属模块的少量辅助上下文
- 预定义的漏洞检查清单

不应注入其他接口的扫描结果，也不应直接注入大量未过滤源码，避免模型被先验判断或噪声带偏。

### 4.5 验证子 Agent

验证阶段也应采用“代码先聚合，Agent 后裁决”的模式。验证子 Agent 的职责不是重新全量扫描，而是对经过 Python 聚合层预处理后的候选发现进行综合研判，重点解决以下问题：

- 多个扫描 Agent 对同一接口给出相似结论时的去重。
- 对证据不足、推理跳跃或高误报结果进行降噪。
- 对漏洞影响面、利用前提、风险等级进行统一口径整理。
- 判断哪些结论应升级为“确认风险”，哪些仅保留为“待人工复核”。

建议在验证 Agent 之前先增加一个 Python 聚合层，负责：

- 合并同一接口、同一漏洞类别的重复发现
- 基于规则补充严重级别、出现次数、命中文件数等统计信息
- 过滤明显不完整或字段缺失的结果
- 为验证 Agent 生成更紧凑的候选输入

验证子 Agent 的输入应该是“候选漏洞列表 + 聚合后的证据摘要”，而不是整个项目的全量代码。这样可以显著降低上下文成本。

## 5. 端到端执行流程

```text
Step 1: 主 Agent 接收扫描请求
Step 2: 主 Agent 加载扫描器注册表
Step 3: 主 Agent 解析并校验用户要求的扫描类别
Step 4: 如果校验失败，则直接终止流程
Step 5: 判断是否存在可复用的接口发现脚本
Step 6: 若不存在，则启动子 Agent 生成 Python 接口发现脚本
Step 7: 执行脚本，得到接口清单
Step 8: 主 Agent 标准化接口并创建任务队列
Step 9: 遍历任务队列，先为每个接口运行 Python 检查器提取事实
Step 10: 根据任务中的扫描类别启动对应扫描子 Agent
Step 11: 收集各扫描子 Agent 的结构化输出
Step 12: 主 Agent 调用 Python 聚合层做去重、归并、规则校验
Step 13: 验证子 Agent 输出确认结果、误报结果、待复核结果
Step 14: 主 Agent 生成最终漏洞报告并写入 JSONL
```

## 6. 数据流设计

### 6.1 接口发现结果

建议采用数组或临时 `jsonl` 形式缓存：

```json
{
  "interface_id": "user.updateProfile",
  "method": "POST",
  "path": "/api/user/profile",
  "module": "user",
  "file_path": "src/modules/user/controller.ts",
  "line": 88,
  "framework": "express",
  "auth_hint": "session-required"
}
```

### 6.2 任务列表结果

`tasks.json` 是任务生成脚本 `build_tasks.py` 的直接输出，也是后续 Python 检查器和扫描子 Agent 的输入之一。

建议采用 JSON 数组格式，每个元素表示一个待执行任务：

```json
[
  {
    "task_id": "scan-user-update-profile",
    "interface_id": "user.updateProfile",
    "requested_categories": [
      "authorization",
      "injection"
    ],
    "target": {
      "method": "POST",
      "path": "/api/user/profile",
      "file_path": "src/modules/user/controller.ts",
      "line": 88
    },
    "status": "pending",
    "retry_count": 0
  }
]
```

建议字段说明如下：

- `task_id`：任务唯一标识
- `interface_id`：关联的接口标识
- `requested_categories`：已经通过主 Agent 校验的扫描类别列表
- `target`：任务目标接口的基础定位信息
- `status`：任务当前状态
- `retry_count`：当前任务已重试次数

`tasks.json` 的职责边界应保持清晰：

- 它记录“要扫描什么”
- 不记录 Python 检查器的事实结果
- 不记录扫描 Agent 的漏洞发现
- 不记录最终验证结论

### 6.3 扫描结果

每个扫描任务建议拆成两段产物：先有 Python 检查器事实结果，再有扫描 Agent 分析结果。

Python 检查器事实结果示例：

```json
{
  "task_id": "scan-user-update-profile",
  "interface_id": "user.updateProfile",
  "status": "facts_ready",
  "facts": {
    "auth_middleware": ["sessionGuard"],
    "user_input_fields": ["userId", "nickname", "avatar"],
    "db_calls": ["userRepo.updateProfile"],
    "ownership_check_found": false,
    "relevant_files": [
      "src/modules/user/controller.ts:88",
      "src/modules/user/service.ts:131"
    ]
  }
}
```

扫描 Agent 返回的结构化结果：

```json
{
  "task_id": "scan-user-update-profile",
  "interface_id": "user.updateProfile",
  "status": "completed",
  "based_on_facts": true,
  "scanner_id": "idor-scanner",
  "requested_by_user": true,
  "findings": [
    {
      "category": "authorization",
      "title": "可能存在越权更新风险",
      "severity": "high",
      "confidence": "medium",
      "summary": "更新接口未看到资源归属校验逻辑。",
      "evidence": [
        "handler 直接根据 request body 中的 userId 更新数据",
        "调用链中未发现 owner 校验"
      ],
      "source_files": [
        "src/modules/user/controller.ts:88",
        "src/modules/user/service.ts:131"
      ],
      "next_action": "交由验证 Agent 复核是否存在上游鉴权中间件"
    }
  ]
}
```

### 6.4 验证结果

验证子 Agent 输出应显式区分结论状态：

```json
{
  "interface_id": "user.updateProfile",
  "verdict": "confirmed",
  "final_severity": "high",
  "confidence": "medium-high",
  "reason": "在接口、服务层和查询条件中均未发现资源归属限制。",
  "false_positive_risk": "存在统一中间件未纳入上下文的可能，建议抽样复核。",
  "merged_findings": ["authorization"]
}
```

### 6.5 最终 JSONL 持久化格式

最终建议每个漏洞结论写成一行，便于流式追加和后续处理：

```json
{"scan_id":"scan-20260329-001","interface_id":"user.updateProfile","method":"POST","path":"/api/user/profile","category":"authorization","severity":"high","confidence":"medium-high","verdict":"confirmed","title":"可能存在越权更新风险","summary":"接口缺少资源归属校验，攻击者可能修改其他用户资料。","evidence":["controller 直接使用 body.userId","service 未追加 owner 条件"],"source_files":["src/modules/user/controller.ts:88","src/modules/user/service.ts:131"],"recommendation":"在接口或服务层增加资源归属校验，并避免信任客户端传入的 userId。","timestamp":"2026-03-29T00:00:00Z"}
```

推荐同时保留以下辅助文件：

- `interfaces.json`：接口发现原始结果
- `tasks.json`：任务状态快照
- `scanner_registry.json`：扫描器注册表快照
- `task_facts.jsonl`：Python 检查器提取的任务事实
- `findings.raw.jsonl`：扫描子 Agent 原始发现
- `findings.final.jsonl`：验证后最终结论

## 7. 调度与执行策略

### 7.1 串行优先，受控并发演进

第一版建议采用“任务串行执行”或“小规模并发”，原因如下：

- 更容易定位哪一个接口导致误报或超时。
- 便于控制模型调用成本。
- Python 检查器可以与 Agent 调用分层观察，便于区分是执行问题还是推理问题。
- 更容易保证输出顺序和日志可读性。

后续如需提速，可以把任务执行升级为固定并发池，例如同时运行 3 到 5 个扫描 Agent；Python 检查器层则可以先并行跑完，作为统一的事实缓存。

### 7.2 任务状态机

建议任务状态包含：

- `pending`
- `running`
- `facts_ready`
- `completed`
- `aggregated`
- `failed`
- `verified`
- `discarded`

状态流转如下：

```text
pending -> running -> facts_ready -> completed -> aggregated -> verified
pending -> running -> failed -> retry/pending
completed -> discarded
```

### 7.3 重试与幂等

建议为每个任务记录：

- `retry_count`
- `last_error`
- `last_updated_at`

同一个 `task_id` 重跑时，允许覆盖中间状态，但不应覆盖已归档的最终结果，除非显式指定重新验证。

## 8. Prompt 与运行时治理

### 8.1 接口发现 Agent Prompt 特征

应强调：

- 优先复用已有脚本或命令
- 优先找“可被调用的入口”
- 输出结构化接口清单
- 不做过度安全推断
- 标记不确定项，但不要臆造

### 8.2 扫描 Agent Prompt 特征

应强调：

- 当前只分析一个接口
- 优先基于 Python 提取的事实和给定代码片段推断
- 明确区分“确认发现”“可疑发现”“无发现”
- 必须给出证据和置信度

### 8.3 验证 Agent Prompt 特征

应强调：

- 以审稿人角色复核候选漏洞
- 优先基于聚合后的证据摘要，而不是重复阅读原始大段代码
- 去重、降噪、统一风险分级
- 缺少关键证据时降级为待复核
- 不因单条可疑线索直接判定高危

## 9. 关键风险与控制点

### 9.1 误报风险

常见原因：

- Python 检查器漏掉了关键上下文。
- 扫描 Agent 没有看到全局中间件或统一鉴权层。
- 代码片段截断导致推理链不完整。
- 模型把“未看到校验”误判为“没有校验”。

控制措施：

- 对关键检查器输出做字段完整性校验。
- 验证子 Agent 必须复核高风险项。
- 对高危漏洞要求至少一条明确证据链。
- 保留 `confidence` 字段，避免二值化结论。

### 9.2 上下文污染

常见原因：

- 多接口结果混在同一会话中，导致后续分析被前序结果影响。
- Python 执行层没有先做裁剪，给 Agent 注入了过多原始代码和日志。

控制措施：

- 先由 Python 层做事实裁剪和字段归一化。
- 每个扫描任务使用独立子 Agent。
- 主 Agent 只接收子 Agent 的摘要化结构输出，不继承其完整推理过程。

### 9.3 成本与时延

常见原因：

- 接口数量较多时，逐接口分析成本迅速上升。
- 过多机械步骤仍由模型完成，导致无谓消耗。

控制措施：

- 先做接口去重和优先级筛选。
- 尽量把提取、归并、校验类工作下沉到 Python 执行层。
- 对低风险接口使用轻量扫描模板。
- 对“公共中间件已全局处理”的路径降低验证强度。

## 10. 推荐的最小实现版本

建议第一阶段只实现以下最小闭环：

1. 主 Agent 先搜索仓库中是否已有可复用的接口发现脚本。
2. 主 Agent 加载扫描器注册表并校验用户要求的扫描类别是否已注册。
3. 如果校验失败，则直接终止。
4. 如果没有，则生成一个 `discover_interfaces.py` 脚本。
5. 执行脚本并输出标准化接口列表。
6. 主 Agent 先搜索仓库中是否已有可复用的任务生成脚本。
7. 如果没有，则生成一个 `build_tasks.py` 脚本。
8. 执行任务生成脚本输出 `tasks.json`。
9. 先运行 Python 检查器，产出任务事实。
10. 串行启动被激活的扫描子 Agent，基于任务事实获取结构化发现。
11. 用 Python 聚合层对候选结果做去重和归并。
12. 启动一个验证子 Agent 对候选结果统一复核。
13. 将最终结果写入 `findings.final.jsonl`。

这样可以先验证整体架构是否成立，再逐步增加：

- 并发任务池
- 多漏洞模板
- 历史结果去重
- 增量扫描
- 与 CI/告警平台集成

## 11. 参考伪代码

```python
def run_security_scan(project_path: str):
    lead = MainAgent(project_path)

    scanner_registry = lead.load_scanner_registry()
    requested_categories = lead.parse_user_requested_categories()
    lead.validate_requested_categories(
        requested_categories,
        scanner_registry,
    )
    activated_scanners = lead.resolve_scanners_from_categories(
        requested_categories,
        scanner_registry,
    )

    script = lead.find_existing_interface_script()
    if not script:
        script = lead.generate_interface_discovery_script()

    interfaces = lead.run_interface_discovery_script(script)

    task_builder = lead.find_existing_task_builder_script()
    if not task_builder:
        task_builder = lead.generate_task_builder_script()

    tasks = lead.run_task_builder_script(
        script=task_builder,
        interfaces=interfaces,
        requested_categories=requested_categories,
    )

    task_facts = []
    raw_findings = []
    for task in tasks:
        facts = lead.run_python_checker(task)
        task_facts.append(facts)

        for scanner in activated_scanners:
            result = lead.run_scanner_subagent(
                task,
                scanner=scanner,
                facts=facts,
                isolated=True,
            )
            raw_findings.append(result)

    merged_findings = lead.merge_findings(raw_findings)
    verified_findings = lead.run_verifier_subagent(merged_findings)

    lead.persist_json("artifacts/interfaces.json", interfaces)
    lead.persist_json("artifacts/tasks.json", tasks)
    lead.persist_json("artifacts/scanner_registry.json", scanner_registry)
    lead.persist_jsonl("artifacts/task_facts.jsonl", task_facts)
    lead.persist_jsonl("artifacts/findings.raw.jsonl", raw_findings)
    lead.persist_jsonl("artifacts/findings.final.jsonl", verified_findings)

    return verified_findings
```

## 12. 结论

这个架构的核心不是“让一个 Agent 做完所有事”，也不是“把所有逻辑都塞进多 Agent 对话”，而是把代码扫描拆成多个高内聚、低耦合的阶段，并让 Python 执行层承担第一手事实提取：

- Python 发现脚本负责找目标
- 主 Agent 负责编排任务
- Python 检查器负责提取事实
- 扫描子 Agent 负责隔离分析
- Python 聚合层负责归并降噪
- 验证子 Agent 负责综合研判
- JSONL 持久化负责沉淀结果

如果后续你要继续往实现推进，这份设计可以直接展开成三个部分：

- Python 执行层与检查器设计
- Agent 类型与 Prompt 设计
- 结果 Schema 与 `jsonl` 落盘规范
