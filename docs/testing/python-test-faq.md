# Python 测试常见问题与速查

返回：[测试导航](./README.md) | [测试基础入口](../python-testing-basics-for-code-scan.md) | [快速上手](./python-test-quickstart.md)

这篇保留“怎么看结果、常见报错是什么、最后记住哪几条”。

## 1. 怎么读测试结果

### `unittest` 成功

```text
----------------------------------------------------------------------
Ran 37 tests in 1.089s

OK
```

意思是：

- 一共跑了 37 个测试
- 全部通过

### `pytest` 成功

常见会看到类似：

```text
38 passed in 2.10s
```

意思一样，也是全部通过。

## 2. 常见报错

### `pytest` 未安装

```text
/usr/bin/python3: No module named pytest
```

这不是测试失败，而是环境里没有装 `pytest`。解决方式是先安装开发依赖，或者先改用 `unittest` 命令。

### 导入失败

如果你看到类似：

```text
ModuleNotFoundError: No module named 'code_scan_agent'
```

通常说明：

- 你当前目录不对
- 或者缺少 `PYTHONPATH=src`
- 或者项目还没安装

## 3. “测试框架”和“测试内容”分别是什么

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

也就是说：

- [`../python-testing-basics-for-code-scan.md`](../python-testing-basics-for-code-scan.md) 这组文档主要回答“怎么跑”
- [`../code-scan-tests-guide.md`](../code-scan-tests-guide.md) 这组文档主要回答“测什么”

## 4. 推荐你的阅读顺序

1. 先读 [`python-test-quickstart.md`](./python-test-quickstart.md)，搞懂命令结构
2. 再看 [`test-inventory.md`](./test-inventory.md)，确认每组测试保护什么
3. 最后随便挑一个测试文件，把“测试命令”和“测试代码”对起来看

## 5. 一页速查版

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
