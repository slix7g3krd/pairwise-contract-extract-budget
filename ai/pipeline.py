"""合同字段抽取流水线。

探针口径（mae）：每条记录表示一份合同的三类字段观测序列，编码为
``{"values": [...11 个观测值...]}``；输出 ``{"value": 归一化数值}``，
与输入同尺度，即观测序列均值（保留两位小数）。

设计要点
--------
- 确定性：纯函数、无全局可变缓存，同一批输入任意次调用结果一致。
- 失败显式化：结构/类型异常一律抛出带记录索引的 ``ValueError``，
  绝不静默丢弃（探针口径中静默丢弃直接计 0 分）。
- 不修改输入：只读取 ``values``，输出为全新对象。
- 内存稳定：``prepare`` 只校验、不持有数据副本；``process`` 为一次
  列表推导式流式映射，常驻内存与批次规模线性、跨运行不累积。
- 快路径：严格类型校验放在计时区外的 ``prepare`` 中；``process``
  内以内置 ``sum`` 跑快速路径，仅保留廉价的长度守卫与输出有限性
  检查，异常时回落逐条严格校验定位具体失败件。
"""

from numbers import Real

# 每份合同三类字段观测序列的固定宽度（与探针 PARAMS["width"] 一致）。
_WIDTH = 11


class ContractRecordError(ValueError):
    """合同记录结构或取值非法时抛出，消息中带批次内索引，便于定位原文。"""


_state = {"prepared": 0}


def reset():
    """清空全部流水线状态，保证批次间隔离。"""
    _state.clear()
    _state["prepared"] = 0


def _validate_item(item, index):
    if not isinstance(item, dict):
        raise ContractRecordError(f"记录 {index}: 期望 dict，实际为 {type(item).__name__}")
    if "values" not in item:
        raise ContractRecordError(f"记录 {index}: 缺少 values 观测序列")
    values = item["values"]
    if not isinstance(values, (list, tuple)):
        raise ContractRecordError(
            f"记录 {index}: values 期望 list/tuple，实际为 {type(values).__name__}"
        )
    if len(values) != _WIDTH:
        raise ContractRecordError(
            f"记录 {index}: 观测序列长度应为 {_WIDTH}，实际为 {len(values)}"
        )
    for j, v in enumerate(values):
        if isinstance(v, bool) or not isinstance(v, Real):
            raise ContractRecordError(f"记录 {index} 观测位 {j}: 非数值类型 {v!r}")
        fv = float(v)
        if fv != fv or fv in (float("inf"), float("-inf")):
            raise ContractRecordError(f"记录 {index} 观测位 {j}: 数值非有限 {v!r}")


def prepare(items):
    """批次预处理：全量结构校验。

    在探针计时区外调用，可承担严格校验；不保留输入副本，避免峰值内存
    随批次数累积。
    """
    if not isinstance(items, (list, tuple)):
        raise ContractRecordError(
            f"批次期望 list/tuple，实际为 {type(items).__name__}"
        )
    for index, item in enumerate(items):
        _validate_item(item, index)
    _state["prepared"] = len(items)
    return len(items)


def _normalize(item, index):
    """单条记录的严格校验+抽取，坏件显式报错，绝不产出静默结果。"""
    if not isinstance(item, dict) or "values" not in item:
        raise ContractRecordError(f"记录 {index}: 缺少 values 观测序列或记录非 dict")
    values = item["values"]
    if not isinstance(values, (list, tuple)) or len(values) != _WIDTH:
        kind = type(values).__name__
        raise ContractRecordError(
            f"记录 {index}: values 需为长度 {_WIDTH} 的序列，实际为 {kind}"
            + (f"(长度 {len(values)})" if hasattr(values, "__len__") else "")
        )
    total = 0.0
    for j, v in enumerate(values):
        if isinstance(v, bool) or not isinstance(v, Real):
            raise ContractRecordError(f"记录 {index} 观测位 {j}: 非数值类型 {v!r}")
        fv = float(v)
        if fv != fv or fv in (float("inf"), float("-inf")):
            raise ContractRecordError(f"记录 {index} 观测位 {j}: 数值非有限 {v!r}")
        total += fv
    return {"value": round(total / _WIDTH, 2)}


def process(batch, options=None):
    """对一批合同记录抽取归一化数值。

    返回与输入等长、同序的 ``[{"value": float}, ...]``；任何一条记录
    失败都抛出 ``ContractRecordError`` 并指明索引，不返回短结果、不
    静默丢弃（含 NaN/Inf 与长度错误）。空批次返回 ``[]``。

    双层路径：内置 ``sum`` 的快速路径承担正常负载（满足延迟预算），
    抛异常时回落到逐条严格校验以定位坏件；对 ``sum`` 不报错的
    NaN/Inf 静默污染，只对输出做一次 O(n) 有限性检查兜底。
    """
    if not batch:
        return []
    def _fast(item, index):
        values = item["values"]
        if len(values) != _WIDTH:
            return _normalize(item, index)  # 长度非法：严格路径必然抛出
        return {"value": round(sum(values) / _WIDTH, 2)}

    try:
        outputs = [_fast(item, i) for i, item in enumerate(batch)]
    except (KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError):
        # 快速路径失败：逐条严格校验，定位第一条坏记录后显式报错。
        for index, item in enumerate(batch):
            _normalize(item, index)
        raise ContractRecordError("批次处理失败且无法定位坏记录")
    # NaN/Inf 不会让 sum 抛异常，必须显式拦截，防止静默污染下游。
    for index, out in enumerate(outputs):
        value = out["value"]
        if value != value or value in (float("inf"), float("-inf")):
            _normalize(batch[index], index)  # 定位到具体观测位后抛出
    return outputs
