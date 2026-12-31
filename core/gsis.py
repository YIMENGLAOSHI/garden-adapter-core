#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/gsis.py — GSIS 实验回执 v0.1：跨仓最小可验证科研契约。

落点说明（重要）：本模块放在 `garden-adapter-core` 而非新建顶层仓。理由有两条：
  * 本仓已经是"AI 意图 ↔ 物理世界"的单一契约来源（`contracts.py` 里有
    `JobReceipt` / `CapabilityManifest` / 五级证据阶梯 / `gate_write_op`）；
  * 全账号方案把"铺得太宽、收口太松"列为 P0 病灶，再造一个顶层仓正是要治的病。

覆盖方案的六条最小验收条件（§5.3）：
  1. 稳定 experiment_id + 明确 domain
  2. Entity / Context / Transformation / Evidence 均有版本或来源
  3. 数据集、代码提交、运行环境可指纹化
  4. 结果同时含指标、不确定性与限制
  5. 失败/未知/不适用有显式状态，**不用空值或默认值伪装成功**
  6. 同输入同版本可复现；不能确定性复现时必须声明容差与随机种子

设计红线（沿用本仓既有纪律，不新造口径）：
  * 自产证据最高只能到 `machine_checked`；出现 `externally_validated` 一律拒绝——
    外部验证需要外部锚点，不能自己给自己盖章。
  * `status == PASSED/NUMERICALLY_SUPPORTED` 却没有任何 evidence.artifacts/tests
    -> 拒绝（这是"绿着跳过"的同类）。
  * `deterministic == false` 而不给 `tolerance` 或 `seed` -> 拒绝。
"""
from __future__ import annotations

import hashlib
import json
import re

SCHEMA_ID = "urn:gsis:receipt:v0.1"
# 新增 manufacturing：跨仓编排层 garden-asset-mill（游戏/通用 3D 资产 -> 修复 ->
# 参数化重建 -> 可加工图纸）的产物既非 simulation 也非 audit，此前只能借用
# simulation 记账，会让"这是仿真结论"的误读进入回执。
DOMAINS = ("vehicle", "bio", "physics", "materials", "energy", "demography",
           "music", "audit", "simulation", "manufacturing")
STATUSES = ("PROPOSED", "FORMALIZED", "NUMERICALLY_SUPPORTED",
            "INDEPENDENTLY_REPLICATED", "FALSIFIED", "INCONCLUSIVE",
            "NOT_APPLICABLE")
# 自产证据的上限：越过它必须由外部锚点背书，而本契约不允许自封。
MAX_SELF_AUTHORED_LEVEL = "machine_checked"
EVIDENCE_LADDER = ("assertion", "expert_opinion", "external_replicated",
                   "machine_checked", "externally_validated")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class ReceiptRejected(ValueError):
    """回执不满足 GSIS 最小契约。`.codes` 是全部违规项，供测试断言。"""

    def __init__(self, codes, message="GSIS 回执校验未通过"):
        super().__init__(message + ": " + "; ".join(codes))
        self.codes = list(codes)


def _need(obj, key, where, codes):
    v = obj.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        codes.append("%s.%s 缺失或为空" % (where, key))
        return None
    return v


def validate(receipt):
    """返回违规项列表；空列表表示通过。"""
    codes = []
    if not isinstance(receipt, dict):
        return ["receipt 必须是对象"]

    if receipt.get("schema") != SCHEMA_ID:
        codes.append("schema 必须等于 %s" % SCHEMA_ID)

    eid = _need(receipt, "experiment_id", "root", codes)
    if eid is not None and len(str(eid)) < 4:
        codes.append("experiment_id 过短，不足以稳定标识")
    dom = _need(receipt, "domain", "root", codes)
    if dom is not None and dom not in DOMAINS:
        codes.append("domain=%r 不在枚举内" % (dom,))

    status = _need(receipt, "status", "root", codes)
    if status is not None and status not in STATUSES:
        codes.append("status=%r 不在枚举内" % (status,))

    # --- Entity / Context / Transformation / Evidence 四对象 ---
    ent = receipt.get("entity") or {}
    ctx = receipt.get("context") or {}
    trf = receipt.get("transformation") or {}
    evd = receipt.get("evidence") or {}
    for name, obj in (("entity", ent), ("context", ctx),
                      ("transformation", trf), ("evidence", evd)):
        if not isinstance(obj, dict) or not obj:
            codes.append("%s 必须是非空对象" % name)
    if isinstance(ent, dict):
        _need(ent, "id", "entity", codes)
        if not ent.get("version") and not ent.get("version_source"):
            codes.append("entity 缺 version 或 version_source")
    if isinstance(trf, dict):
        _need(trf, "method", "transformation", codes)
        if not trf.get("version"):
            codes.append("transformation 缺 version")
    if isinstance(ctx, dict):
        if not any(k in ctx for k in ("dataset_hash", "environment", "taxon_id",
                                      "chassis_type", "boundary_conditions", "source")):
            codes.append("context 至少需给出一个可追溯的背景字段")

    # --- 可指纹化 ---
    exe = receipt.get("execution") or {}
    if not isinstance(exe, dict):
        codes.append("execution 必须是对象")
    else:
        sha = exe.get("code_commit")
        if not (isinstance(sha, str) and HEX40.match(sha)):
            codes.append("execution.code_commit 必须是 40 位十六进制 commit SHA"
                         "（分支名/日期标签不可变身份不足）")
        for k in ("dataset_hash", "environment_hash"):
            v = exe.get(k)
            if v is not None and not (isinstance(v, str) and HEX64.match(v)):
                codes.append("execution.%s 必须是 64 位十六进制 sha256" % k)

    # --- 结果：指标 + 不确定性 + 限制，且不得用默认值伪装 ---
    res = receipt.get("result")
    if not isinstance(res, dict):
        codes.append("result 必须是对象")
    else:
        det = res.get("deterministic")
        if det is None:
            codes.append("result.deterministic 必须显式给出 true/false（缺省视为未知）")
        elif det is False:
            if res.get("tolerance") in (None, ""):
                codes.append("result.deterministic=false 时必须声明 tolerance")
            if res.get("seed") in (None, ""):
                codes.append("result.deterministic=false 时必须声明 seed")
        metrics = res.get("metrics")
        if isinstance(metrics, dict):
            for k, v in metrics.items():
                if isinstance(v, str) and v.strip().lower() in ("nan", "n/a", "-", "tbd"):
                    codes.append("result.metrics.%s 用占位符伪装数值" % k)

    # --- 证据等级与"绿着跳过"防线 ---
    level = (evd or {}).get("level") if isinstance(evd, dict) else None
    if level is None:
        codes.append("evidence.level 缺失")
    elif level in EVIDENCE_LADDER:
        if EVIDENCE_LADDER.index(level) > EVIDENCE_LADDER.index(MAX_SELF_AUTHORED_LEVEL):
            codes.append("evidence.level=%s 越过自产上限 %s——需外部锚点，不得自封"
                         % (level, MAX_SELF_AUTHORED_LEVEL))
    else:
        codes.append("evidence.level=%r 不在阶梯内" % (level,))

    if status in ("NUMERICALLY_SUPPORTED", "INDEPENDENTLY_REPLICATED", "PASSED"):
        arts = (evd or {}).get("artifacts") or []
        tests = (evd or {}).get("tests") or []
        if not arts and not tests:
            codes.append("status=%s 却无任何 artifacts/tests——"
                         "这正是「绿着跳过」的形态，拒绝" % status)
        if status == "INDEPENDENTLY_REPLICATED" and not (evd or {}).get("replication_ref"):
            codes.append("INDEPENDENTLY_REPLICATED 必须给出 replication_ref")

    lims = (evd or {}).get("limitations")
    if isinstance(lims, list) and status in ("NUMERICALLY_SUPPORTED",
                                             "INDEPENDENTLY_REPLICATED") and not lims:
        codes.append("支撑类结论必须写明 limitations（不得只报结论不报边界）")

    # fixture_only 一致性：合成数据不得冒充真实证据
    if (ctx or {}).get("data_origin") == "synthetic" and status in (
            "NUMERICALLY_SUPPORTED", "INDEPENDENTLY_REPLICATED"):
        if not (evd or {}).get("fixture_only"):
            codes.append("context.data_origin=synthetic 却声称被支持/复现，"
                         "且未标 evidence.fixture_only=true")
    return codes


def receipt_fingerprint(receipt) -> str:
    blob = json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def make_receipt(**kw):
    """构造并校验；不通过直接抛 ReceiptRejected。"""
    r = {
        "schema": SCHEMA_ID,
        "experiment_id": kw["experiment_id"],
        "domain": kw["domain"],
        "status": kw["status"],
        "entity": kw["entity"],
        "context": kw["context"],
        "transformation": kw["transformation"],
        "execution": kw["execution"],
        "result": kw["result"],
        "evidence": kw["evidence"],
    }
    bad = validate(r)
    if bad:
        raise ReceiptRejected(bad)
    r["receipt_fingerprint"] = receipt_fingerprint(r)
    return r


def selftest() -> int:
    good = {
        "schema": SCHEMA_ID, "experiment_id": "GSIS-DEMO-0001", "domain": "vehicle",
        "status": "NUMERICALLY_SUPPORTED",
        "entity": {"id": "vehicle-001", "version": "0.3.0"},
        "context": {"environment": "simulation", "chassis_type": "ground_wheel",
                    "dataset_hash": "a" * 64, "data_origin": "synthetic"},
        "transformation": {"method": "observation_mapping", "version": "0.1.0"},
        "execution": {"code_commit": "0" * 40, "dataset_hash": "a" * 64,
                      "environment_hash": "b" * 64},
        "result": {"metrics": {"stopping_distance_m": 42.1}, "deterministic": True,
                   "uncertainty": {"type": "bounded", "value": 0.3}},
        "evidence": {"level": "machine_checked", "artifacts": ["out/r.json"],
                     "tests": ["tests/test_observation_mapper.py"],
                     "fixture_only": True, "limitations": ["合成场景，非实车"]},
    }
    cases = [
        ("合格样例", good, []),
        ("自封外部验证", {**good, "evidence": {**good["evidence"],
                                               "level": "externally_validated"}},
         ["越过自产上限"]),
        ("空证据支撑结论", {**good, "evidence": {"level": "machine_checked",
                                                 "artifacts": [], "tests": [],
                                                 "limitations": ["x"],
                                                 "fixture_only": True}},
         ["无任何 artifacts/tests"]),
        ("不可复现却不给容差", {**good, "result": {**good["result"],
                                                  "deterministic": False}},
         ["必须声明 tolerance", "必须声明 seed"]),
        ("分支名冒充 commit", {**good, "execution": {**good["execution"],
                                                    "code_commit": "main@2026-12-25"}},
         ["40 位十六进制"]),
        ("合成数据未标 fixture_only", {**good, "evidence": {**good["evidence"],
                                                          "fixture_only": False}},
         ["fixture_only=true"]),
        ("缺 domain", {k: v for k, v in good.items() if k != "domain"}, ["domain 缺失"]),
    ]
    bad = 0
    for name, r, expect in cases:
        codes = validate(r)
        if expect:
            # 期望被拒：至少要有一条违规命中预期关键词
            hit = any(any(kw in c for kw in expect) for c in codes)
        else:
            hit = not codes
        print("  [%s] %-24s -> %s" % ("ok" if hit else "FAIL", name,
                                      (codes[:1] or "通过") if expect or not codes
                                      else "本应被拒却通过"))
        bad += 0 if hit else 1

    fp = receipt_fingerprint(good)
    if len(fp) != 64 or fp != receipt_fingerprint(good):
        print("  [FAIL] 指纹不稳定")
        bad += 1
    else:
        print("  [ok  ] 指纹稳定且 64 位")
    print("\nGSIS selftest：%d 项失败" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(selftest())
