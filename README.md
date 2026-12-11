# pairwise-contract-extract-budget

## 场景

把一批扫描合同传上去抽字段，有的页面是歪的，金额小数点跟着错位

## 说明

这是一个业务项目，入口在 ai/pipeline.py。请根据需求修复现有实现，并保持现有目录结构与接口约定。

## 接口

- prepare(items)：可选的批量预处理。
- process(batch, options=None)：处理一批业务记录，返回与 batch 等长的结果列表。
- reset()：清理跨批状态。
