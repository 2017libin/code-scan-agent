# Python 测试快速上手

返回：[测试导航](./README.md) | [测试基础入口](../python-testing-basics-for-code-scan.md) | [常见问题与速查](./python-test-faq.md)

这篇先回答“怎么跑”。如果你是第一次接触这个项目的测试，先看这里就够了。

## 1. 这个项目的测试框架是怎么组合的

`code-scan-agent` 目前采用的是一种常见组合：

- 测试代码主要按 `unittest` 风格编写
- 测试运行器既可以用 `unittest`，也可以用 `pytest`

你可以把它理解成：

- `unittest` 是 Python 标准库自带的基础测试框架
- `pytest` 是更常用、更灵活的测试运行器
- 这个仓库的测试“写法偏 `unittest`，运行方式兼容 `pytest`”

## 2. 为什么会同时看到 `unittest` 和 `pytest`

它们解决的问题不完全一样：

- `unittest`
  - Python 自带，不需要额外安装
  - 写法更传统，适合稳定的基础单元测试
- `pytest`
  - 需要额外安装
  - 筛选测试更方便，输出通常也更友好
  - 能直接运行很多 `unittest.TestCase` 测试

## 3. 进入哪个目录运行命令

默认都在 `code-scan-agent/` 目录执行：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
```

这是因为当前子项目自己的 `src/`、`tests/`、`configs/`、`scripts/` 都在这个目录下面。

## 4. `python3 -m xxx` 到底是什么意思

例如：

```bash
python3 -m unittest
python3 -m pytest
```

意思都是：

- 先启动 Python 解释器
- 再把对应模块当程序运行

这样能确保使用的是当前 `python3` 所在环境里的包。

## 5. 常用命令逐条解释

### 5.1 运行全部单元测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests/unit -q
```

这条命令可以拆成：

- `PYTHONPATH=src`
  - 临时把 `src/` 加进 Python 模块搜索路径
- `python3 -m unittest`
  - 用 Python 自带的 `unittest` 运行测试
- `discover`
  - 自动发现测试
- `-s tests/unit`
  - 从 `tests/unit` 开始找测试
- `-q`
  - 用更简洁的方式输出结果

### 5.2 运行全部测试

```bash
PYTHONPATH=src python3 -m pytest tests/unit tests/integration -q --capture=no
```

它的意思是：

- 用 `pytest` 跑测试
- 测试范围包括 `tests/unit` 和 `tests/integration`
- `-q` 让输出更简洁
- `--capture=no` 关闭输出捕获，让 `print()` 直接显示在终端

### 5.3 只运行某一个测试文件

```bash
PYTHONPATH=src python3 -m pytest tests/unit/test_code_scan_discovery.py -q
```

适合你只改了某个模块，想快速回归一个测试文件的时候。

### 5.4 只运行名字里带某个关键字的测试

```bash
PYTHONPATH=src python3 -m pytest tests/unit/test_code_scan_cli.py -q -k resume
```

这里的 `-k resume` 表示：

- 按关键字筛选测试名
- 只运行名字匹配 `resume` 的测试

### 5.5 手工运行 CLI

```bash
PYTHONPATH=src python3 -m code_scan_agent.cli scan --help
```

这不是“运行测试”，而是手工运行项目自己的命令行程序。很多测试最终都在验证这个 CLI 的行为。

## 6. `PYTHONPATH=src` 为什么这么常见

这个子项目使用 `src/` 布局，真正的 Python 包在：

- `src/code_scan_agent`

所以当你没有先安装项目、而是直接在源码目录里运行测试或 CLI 时，Python 默认未必知道要去 `src/` 里找包。这时最稳妥的做法就是临时写上 `PYTHONPATH=src`。

## 7. 我应该优先用哪条命令

### 情况 A：我只想确认基础测试能跑

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src python3 -m unittest discover -s tests/unit -q
```

### 情况 B：我想把集成测试也跑上

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src python3 -m unittest discover -s tests/integration -q
```

### 情况 C：我想更灵活地筛选测试

先安装开发依赖，再用 `pytest`：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
python3 -m pip install -e '.[dev]'
PYTHONPATH=src python3 -m pytest tests/unit tests/integration -q
```
