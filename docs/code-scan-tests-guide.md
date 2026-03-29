# code-scan-agent/tests 测试脚本说明与手工验证指南

返回：[文档导航](./README.md) | [测试导航](./testing/README.md) | [测试基础入门](./python-testing-basics-for-code-scan.md)

这篇现在是测试专题的入口页，不再把“测试清单”“手工验证”“排查顺序”全部堆在一页里。

## 先记住这 3 件事

- `tests/unit/` 主要保护单模块或单阶段行为。
- `tests/integration/` 主要保护 `scan -> resume -> verify` 闭环。
- 测试成功路径默认不访问真实网络，CLI 与集成测试会注入 fake OpenAI SDK。

## 怎么往下读

- 想知道每个测试文件在保护什么：
  [`testing/test-inventory.md`](./testing/test-inventory.md)
- 想按功能做手工验证：
  [`testing/manual-validation.md`](./testing/manual-validation.md)
- 想先搞懂命令怎么跑：
  [`python-testing-basics-for-code-scan.md`](./python-testing-basics-for-code-scan.md)

## 推荐阅读路径

- 第一次接触测试体系：
  [`python-testing-basics-for-code-scan.md`](./python-testing-basics-for-code-scan.md) ->
  [`testing/test-inventory.md`](./testing/test-inventory.md)
- 改完代码想快速回归：
  [`testing/test-inventory.md`](./testing/test-inventory.md) ->
  [`testing/manual-validation.md`](./testing/manual-validation.md)
- 排查 CLI、provider 或状态恢复：
  直接看 [`testing/manual-validation.md`](./testing/manual-validation.md)

## 什么时候回头看长文参考

只有当入口页和拆分后的专题页仍然不够时，再去 `docs/longform/code-scan-tests-guide-long.md` 查看细节。`docs/longform/` 下的长文仅供人类补查，agent 禁止整篇读取，只能按需局部查阅。
