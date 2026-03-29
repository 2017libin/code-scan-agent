# Python 测试基础入门：帮你看懂 code-scan-agent 的测试执行命令

> 这是 `docs/longform/` 下的长文参考文件，仅供人类补查细节，不供 agent 直接整篇读取。agent 必须先从入口页开始，只能按需局部查阅本文件。

返回：[文档导航](./README.md) | [测试导航](./testing/README.md) | [测试脚本说明](./code-scan-tests-guide.md)

这篇文档不是替代 [code-scan-tests-guide.md](./code-scan-tests-guide.md)，而是给它配一份“入门版说明”。

如果你刚接触 Python 测试，最容易卡住的地方通常不是“测试测了什么”，而是：

- 为什么同一个项目里同时出现 `unittest` 和 `pytest`
- `python3 -m ...` 这种命令到底在做什么
- `discover`、`-s`、`-q`、`-k`、`--capture=no` 分别是什么意思
- 为什么有的命令要写 `PYTHONPATH=src`

这篇文档就专门解释这些问题。

## 1. 先说结论：这个项目的测试框架是怎么组合的

`code-scan-agent` 目前采用的是一种很常见的组合：

- 测试代码主要按 `unittest` 风格编写
- 测试运行器既可以用 `unittest`，也可以用 `pytest`

这里的“按 `unittest` 风格编写”指的是：

- 测试文件里大量使用 `import unittest`
- 测试类写成 `class XxxTests(unittest.TestCase):`
- 断言写成 `self.assertEqual(...)`、`self.assertTrue(...)`
- 文件末尾常见 `if __name__ == "__main__": unittest.main()`

例如这个项目里的测试文件就是这种写法：

- [test_code_scan_config.py](/home/lb/source/learn-claude-code/code-scan-agent/tests/unit/test_code_scan_config.py)
- [test_code_scan_cli.py](/home/lb/source/learn-claude-code/code-scan-agent/tests/unit/test_code_scan_cli.py)
- [test_scan_pipeline.py](/home/lb/source/learn-claude-code/code-scan-agent/tests/integration/test_scan_pipeline.py)

但项目的开发依赖里又安装了 `pytest`：

- [pyproject.toml](/home/lb/source/learn-claude-code/code-scan-agent/pyproject.toml)

`pytest` 有一个优点：它可以直接运行很多 `unittest` 风格的测试。所以你会看到两套命令都能用。

你可以把它理解成：

- `unittest` 是 Python 标准库自带的基础测试框架
- `pytest` 是更常用、更灵活的测试运行器
- 这个仓库的测试“写法偏 `unittest`，运行方式兼容 `pytest`”

## 2. 为什么会同时看到 `unittest` 和 `pytest`

因为它们解决的问题不完全一样。

`unittest` 的特点：

- Python 自带，不需要额外安装
- 写法比较正式、传统
- 很适合稳定的基础单元测试

`pytest` 的特点：

- 需要额外安装
- 命令更好用，筛选测试更方便
- 输出通常更友好
- 能兼容很多 `unittest.TestCase` 测试

所以在这个项目里：

- 如果你只想“本地先跑起来”，`unittest` 很直接
- 如果你想“按文件、按关键字筛选”，`pytest` 更顺手

## 3. 进入哪个目录运行命令

旧文档里的命令默认都在 `code-scan-agent/` 目录执行：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
```

这是因为当前子项目自己的 `src/`、`tests/`、`configs/`、`scripts/` 都在这个目录下面。

如果你站在仓库根目录执行，有些相对路径就会变掉，所以初学时最稳妥的方式就是先 `cd` 进去再跑。

## 4. `python3 -m xxx` 到底是什么意思

这是 Python 很常见的一种运行方式。

```bash
python3 -m unittest
```

意思不是“执行一个叫 `unittest` 的文件”，而是：

- 先启动 Python 解释器
- 再把 `unittest` 当成一个 Python 模块来运行

同理：

```bash
python3 -m pytest
```

表示把 `pytest` 这个模块当作程序运行。

这样做的好处是：

- 能确保使用的是当前这个 `python3` 对应环境里的包
- 比直接敲 `pytest` 更明确

## 5. 逐条解释测试执行命令

下面把旧文档里那几条常用命令拆开说明。

### 5.1 运行全部单元测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests/unit -q
```

这条命令可以拆成 4 个部分：

`PYTHONPATH=src`

- 临时把 `src/` 加进 Python 模块搜索路径
- 这样测试里的 `import code_scan_agent...` 才能找到 [src/code_scan_agent](/home/lb/source/learn-claude-code/code-scan-agent/src/code_scan_agent)

`python3 -m unittest`

- 用 Python 自带的 `unittest` 运行测试

`discover`

- 让 `unittest` 自动发现测试，而不是手动一个个指定

`-s tests/unit`

- `-s` 是 `start directory`
- 表示“从 `tests/unit` 开始找测试”

`-q`

- `q` 是 `quiet`
- 表示输出更简洁，只显示比较精简的结果

你可以把整条命令翻译成一句人话：

“把 `src` 加到模块搜索路径里，然后让 `unittest` 自动去 `tests/unit` 目录找所有单元测试，并用简洁模式输出结果。”

### 5.2 运行全部测试

```bash
python3 -m pytest tests/unit tests/integration -q --capture=no
```

这条命令的意思是：

- 用 `pytest` 跑测试
- 测试范围包括 `tests/unit` 和 `tests/integration`
- `-q` 让输出更简洁
- `--capture=no` 关闭输出捕获，让 `print()` 之类的内容直接显示在终端

这里要注意两点：

第一，这条命令依赖先安装 `pytest`。从 [pyproject.toml](/home/lb/source/learn-claude-code/code-scan-agent/pyproject.toml) 来看，`pytest` 在 `dev` 依赖里：

```toml
[project.optional-dependencies]
dev = [
  "pytest>=8.0.0",
]
```

如果你还没装开发依赖，这条命令会报类似错误：

```text
No module named pytest
```

第二，虽然命令里没有写 `PYTHONPATH=src`，很多仓库环境里它依然可能工作；但如果你本地遇到导入失败，最稳妥的写法是：

```bash
PYTHONPATH=src python3 -m pytest tests/unit tests/integration -q --capture=no
```

### 5.3 只运行某一个测试文件

```bash
python3 -m pytest tests/unit/test_code_scan_discovery.py -q
```

意思很直接：

- 用 `pytest`
- 只跑这一个文件
- 简洁输出

这在你改了某个模块，只想快速回归一个测试文件时很有用。

### 5.4 只运行名字里带某个关键字的测试

```bash
python3 -m pytest tests/unit/test_code_scan_cli.py -q -k resume
```

这里最重要的是 `-k resume`。

`-k` 的作用是：

- 按关键字筛选测试名
- 只运行名字里匹配 `resume` 的测试

例如 [test_code_scan_cli.py](/home/lb/source/learn-claude-code/code-scan-agent/tests/unit/test_code_scan_cli.py) 里有一个测试：

- `test_resume_completes_remaining_tail_stages`

它名字里有 `resume`，所以这条命令会把它筛出来。

这非常适合你只想验证某一类场景，而不想把整个文件全跑一遍的时候。

### 5.5 手工运行 CLI

```bash
PYTHONPATH=src python3 -m code_scan_agent.cli scan --help
```

这不是“运行测试”，而是手工运行项目自己的命令行程序。

这里仍然要加 `PYTHONPATH=src`，原因和前面一样：

- `code_scan_agent` 包的源码在 `src/` 下面
- 如果不把 `src` 放进模块搜索路径，Python 可能找不到这个包

这条命令可以帮助你理解测试到底在测什么。因为很多测试最终就是在验证这个 CLI 的行为。

## 6. `PYTHONPATH=src` 为什么这么常见

这是 `src/` 布局项目里很常见的一件事。

这个子项目的源码目录是：

- [src/code_scan_agent](/home/lb/source/learn-claude-code/code-scan-agent/src/code_scan_agent)

也就是说，真正的 Python 包不在项目根目录，而是在 `src/` 里面。

所以当你没有执行安装，直接在源码目录里运行测试或 CLI 时，Python 默认未必知道要去 `src/` 里找包。这时就有两种常见做法：

- 临时写 `PYTHONPATH=src`
- 或者先安装项目，比如可编辑安装

如果你只是想先理解命令，记住一句就够了：

“只要命令里需要直接导入 `code_scan_agent`，而我又没有提前安装这个包，就优先加上 `PYTHONPATH=src`。”

## 7. 我应该优先用哪条命令

如果你现在的目标是“先看懂、先能跑”，推荐按下面顺序用。

### 情况 A：我只想确认基础测试能跑

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src python3 -m unittest discover -s tests/unit -q
```

这是最不依赖额外环境的一条。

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

如果你的 shell 对单引号处理有差异，也可以改成双引号：

```bash
python3 -m pip install -e ".[dev]"
```

## 8. 怎么读测试结果

你最常看到的几种结果大概是这些。

### 8.1 `unittest` 成功

```text
----------------------------------------------------------------------
Ran 37 tests in 1.089s

OK
```

意思是：

- 一共跑了 37 个测试
- 全部通过

### 8.2 `pytest` 成功

常见会看到类似：

```text
38 passed in 2.10s
```

意思一样，也是全部通过。

### 8.3 `pytest` 未安装

```text
/usr/bin/python3: No module named pytest
```

这不是测试失败，而是环境里没有装 `pytest`。

解决方式是先安装开发依赖，或者先改用 `unittest` 命令。

### 8.4 导入失败

如果你看到类似：

```text
ModuleNotFoundError: No module named 'code_scan_agent'
```

通常说明：

- 你当前目录不对
- 或者缺少 `PYTHONPATH=src`
- 或者项目还没安装

## 9. 这个项目里“测试框架”和“测试内容”分别是什么

很多初学者会把这两个概念混在一起。你可以这样区分：

测试框架/运行器：

- `unittest`
- `pytest`

测试内容：

- 配置加载
- 接口发现
- 任务规划
- Provider 选择
- CLI 的 `scan / resume / verify`
- 集成流程

也就是说，旧文档 [code-scan-tests-guide.md](./code-scan-tests-guide.md) 主要在讲“测什么”，而这篇文档主要在讲“怎么跑、这些命令是什么意思”。

## 10. 推荐你的阅读顺序

如果你现在看旧文档会晕，建议按这个顺序：

1. 先读这篇文档，搞懂命令结构
2. 再看 [code-scan-tests-guide.md](./code-scan-tests-guide.md) 的“如何运行测试”和“各测试脚本分别验证什么”
3. 最后随便挑一个测试文件，例如 [test_code_scan_discovery.py](/home/lb/source/learn-claude-code/code-scan-agent/tests/unit/test_code_scan_discovery.py)，把“测试命令”和“测试代码”对起来看

## 11. 一页速查版

如果你只想先记住最重要的几句，可以直接看这里。

- 这个项目的测试代码主要是 `unittest` 风格写的
- 这个项目也支持用 `pytest` 来运行这些测试
- `python3 -m xxx` 表示“把 `xxx` 当 Python 模块执行”
- `discover -s tests/unit` 表示“自动去 `tests/unit` 找测试”
- `-q` 表示输出简洁
- `-k resume` 表示只跑名字匹配 `resume` 的测试
- `--capture=no` 表示不要隐藏测试过程中的终端输出
- `PYTHONPATH=src` 是为了让 Python 找到 `src/code_scan_agent`

如果你想先用最稳的一条命令入门，就从这条开始：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src python3 -m unittest discover -s tests/unit -q
```
