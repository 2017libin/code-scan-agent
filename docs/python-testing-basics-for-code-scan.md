# Python 测试基础入门：帮你看懂 code-scan-agent 的测试执行命令

返回：[文档导航](./README.md) | [测试导航](./testing/README.md) | [测试脚本说明](./code-scan-tests-guide.md)

这篇现在只做“测试命令入门”的入口。详细解释已经拆成“快速上手”和“常见问题/速查”两篇，方便按需阅读。

## 先记住这 4 件事

- 这个项目的测试代码主要是 `unittest` 风格写的。
- 这个项目也支持用 `pytest` 运行这些测试。
- `python3 -m ...` 表示“把某个 Python 模块当程序运行”。
- 如果命令里需要直接导入 `code_scan_agent`，而项目又没提前安装，优先加 `PYTHONPATH=src`。

## 怎么往下读

- 想先看最常用命令和它们各自是什么意思：
  [`testing/python-test-quickstart.md`](./testing/python-test-quickstart.md)
- 想看常见报错、结果怎么读、最后的一页速查：
  [`testing/python-test-faq.md`](./testing/python-test-faq.md)
- 想知道“测什么”而不是“怎么跑”：
  [`code-scan-tests-guide.md`](./code-scan-tests-guide.md)

## 推荐阅读路径

- 第一次接触这个项目的测试：
  [`testing/python-test-quickstart.md`](./testing/python-test-quickstart.md) ->
  [`testing/python-test-faq.md`](./testing/python-test-faq.md)
- 已经会跑命令，只想对照测试内容：
  直接看 [`testing/test-inventory.md`](./testing/test-inventory.md)

## 什么时候回头看长文参考

只有在拆分后的两篇说明还不够时，再去 `docs/longform/python-testing-basics-for-code-scan-long.md` 补查细节。`docs/longform/` 下的长文仅供人类补查，agent 禁止整篇读取，只能按需局部查阅。
