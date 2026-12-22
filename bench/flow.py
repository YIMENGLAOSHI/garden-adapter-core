# -*- coding: utf-8 -*-
"""flow.py — 端到端标杆流程 v0：需求 → 建模出图 → 回读对账 → 干跑报价 → 胶囊回执。

一条命令跑硬接口标准（蓝图原话的机器化形态）：
  requirement.json → BIM-IR → ir_validate → IFC(STEP文本) → DXF
  → IFC→IR' 回读体积对账（可证伪判据）→ 打印计划[ESTIMATE] → 报价[ESTIMATE]
  → conformance 门禁（对真实 DeviceAdapter）→ capsule（sha256 链 + 证据分级）

诚实分级：解析/校验/对账 = machine_checked；切片与报价是公式化干跑 =
ESTIMATE（不冒称 Orca 真切片、不冒称云工厂真报价）；全链无任何
externally_validated（无外部锚点）。

用法::
    python flow.py run --req requirement.example.json [--openbim <tools目录>] [--out <dir>]
    python flow.py selftest        # 跑两遍，全部产物哈希必须逐字节一致（确定性）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import types

DEFAULT_OPENBIM = r"D:\github-music\garden-openbim-adapter\tools"
R4 = "flag is a triage request, not a verdict of misconduct"


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha_file(p: str) -> str:
    return _sha_bytes(open(p, "rb").read())


def _bootstrap(openbim: str):
    """注入确定性 guid 的 ifcopenshell 桩（仅 ir_to_ifc 模块级需要 guid 生成器），
    然后加载 openbim 工具链。桩是刻意的：本流程只写/读本仓 STEP 子集，不真用内核。"""
    fake = types.ModuleType("ifcopenshell")
    guid_mod = types.ModuleType("ifcopenshell.guid")
    counter = [0]
    ALPHA = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz"  # base23-ish, 22ch

    def _new():
        counter[0] += 1
        n, out = counter[0], []
        for _ in range(22):
            out.append(ALPHA[n % 23])
            n = n // 23 + counter[0] * 97
        return "".join(out)
    guid_mod.new = _new
    fake.guid = guid_mod
    sys.modules["ifcopenshell"] = fake          # 每次重置：guid 计数器必须跨 run 归零
    sys.modules["ifcopenshell.guid"] = guid_mod
    if openbim not in sys.path:
        sys.path.insert(0, openbim)
    import export_dxf, ir_import, ir_validate  # noqa: E402
    import ir_to_ifc  # noqa: E402
    ir_to_ifc._guid_new = _new                  # 重绑定，覆盖首次 import 的旧计数器闭包
    return export_dxf, ir_import, ir_validate, ir_to_ifc


def _vol_box(g):
    if g["kind"] == "box":
        return g["dims"]["x"] * g["dims"]["y"] * g["dims"]["z"]
    if g["kind"] in ("extrusion", "polyline_prism"):
        pts = g["profile"]; a = 0.0
        for i in range(len(pts)):
            x1, y1 = pts[i][:2]; x2, y2 = pts[(i + 1) % len(pts)][:2]
            a += x1 * y2 - x2 * y1
        return abs(a) / 2.0 * g["height"]
    return None


def _footprint(g):
    if g["kind"] == "box":
        d = g["dims"]
        return [(0, 0), (d["x"], 0), (d["x"], d["y"]), (0, d["y"])]
    return [tuple(p[:2]) for p in g.get("profile", [])]


def _area(pts):
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]; x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def run(req_path: str, openbim: str, outdir: str) -> dict:
    export_dxf, ir_import, ir_validate, ir_to_ifc = _bootstrap(openbim)
    os.makedirs(outdir, exist_ok=True)
    req = json.load(open(req_path, encoding="utf-8"))
    steps = []

    def step(name, verdict, evidence, **extra):
        row = {"step": name, "verdict": verdict, "evidence": evidence}
        row.update({k: v for k, v in extra.items() if v is not None})
        steps.append(row)
        return row

    # 1) 需求 → IR
    ir = {"meta": {"project": req["name"], "units": req.get("units", "m"),
                   "provenance": "flow.py from requirement sha256=%s" % _sha_file(req_path)},
          "storeys": req["storeys"], "elements": req["elements"]}
    irp = os.path.join(outdir, "model.ir.json")
    json.dump(ir, open(irp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    errs = ir_validate.validate(ir)
    step("requirement→IR", "FAIL" if errs else "OK", "machine_checked",
         errors=";".join(errs) if errs else None, sha256=_sha_file(irp))
    if errs:
        return _finish(outdir, req, steps, False)

    # 2) IR → IFC（STEP 文本，确定性桩 guid）
    S = ir_to_ifc.build_step(ir)
    ifc_txt = ir_to_ifc.serialize(S)
    ifcp = os.path.join(outdir, "model.ifc")
    open(ifcp, "w", encoding="utf-8").write(ifc_txt)
    step("IR→IFC", "OK", "machine_checked", sha256=_sha_file(ifcp),
         bytes=len(ifc_txt.encode("utf-8")))

    # 3) IR → DXF
    dxfp = os.path.join(outdir, "plan.dxf")
    dxf_sha = export_dxf.export(irp, dxfp)
    step("IR→DXF", "OK", "machine_checked", sha256=dxf_sha)

    # 4) IFC → IR' 回读对账（可证伪判据：逐元素体积相对误差 ≤1e-6）
    ir2 = ir_import.ifc_to_ir(ifcp)
    v0 = {e["id"]: _vol_box(e["geom"]) for e in ir["elements"]}
    v1 = {e["id"]: _vol_box(e["geom"]) for e in ir2["elements"]}
    fails = []
    if set(v0) != set(v1):
        fails.append("element-id mismatch: -%s +%s" %
                     (sorted(set(v0) - set(v1)), sorted(set(v1) - set(v0))))
    else:
        for k in v0:
            if v0[k] is None or abs(v1[k] - v0[k]) / max(v0[k], 1e-12) > 1e-6:
                fails.append("vol %s: %s vs %s" % (k, v0[k], v1[k]))
    rptp = os.path.join(outdir, "roundtrip.json")
    json.dump({"volumes_src": v0, "volumes_readback": v1, "fails": fails},
              open(rptp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    step("IFC→IR'对账", "OK" if not fails else "FAIL", "machine_checked",
         errors=";".join(fails) if fails else None, sha256=_sha_file(rptp))

    # 5) DXF 足迹对账（2D 环）
    ir3 = ir_import.dxf_to_ir(dxfp, height=1.0)
    a0 = sorted(round(_area(_footprint(e["geom"])), 6) for e in ir["elements"])
    a1 = sorted(round(_area(e["geom"]["profile"]), 6) for e in ir3["elements"])
    step("DXF足迹对账", "OK" if a0 == a1 else "FAIL", "machine_checked",
         errors=None if a0 == a1 else "%s vs %s" % (a0, a1))

    # 6) 打印计划：先探真引擎（OrcaSlicer），不可用/未产出 → 公式干跑 [ESTIMATE]
    plan = {"schema": "print-plan-estimate/v0"}
    try:
        import slicer_adapter
        eng = slicer_adapter.detect()
        probe = {"binary": bool(eng),
                 "note": "引擎已装但全新 profile 未配置，headless 需 GUI 预设一次"
                         if eng else "OrcaSlicer 未安装"}
    except Exception as e:
        probe = {"binary": False, "note": "probe failed: %s" % str(e)[:40]}
    dens = {"petg": 1.27, "pla": 1.24, "abs": 1.04}
    mat = str(req.get("print", {}).get("material", "petg")).lower()
    vol_m3 = sum(v for v in v0.values() if v) or 0.0
    grams = vol_m3 * 1e9 / 1e6 * dens.get(mat, 1.27)      # m3→cm3→g
    fill = float(req.get("print", {}).get("infill", 0.2))
    material_g = round(grams * (0.3 + 0.7 * fill), 1)
    hours = round(max(1.0, vol_m3 * 1e9 / 4.4e6), 2)       # ~4.4 cm3/h 喷嘴干跑模型
    plan = {"schema": "print-plan-estimate/v0", "material": mat,
            "material_g": material_g, "machine_h": hours,
            "slicer_probe": probe,
            "note": "ESTIMATE: 公式干跑，非 OrcaSlicer 真切片；真切片属 P1 设备链"}
    planp = os.path.join(outdir, "print_plan.json")
    json.dump(plan, open(planp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    step("打印计划[干跑]", "ESTIMATE", "generated", sha256=_sha_file(planp))

    # 7) 报价：走 QuoteOrderAdapter 接口（沙箱厂商；真云工厂=凭据门后 P1）
    q = req.get("quote", {})
    try:
        import quote_adapter
        vend = quote_adapter.SandboxVendor(float(q.get("g_rate", 0.06)),
                                           float(q.get("h_rate", 2.5)),
                                           float(q.get("setup", 8.0)))
        quote = vend.quote(_sha_file(planp), process=str(q.get("process", "fdm")),
                           qty=int(q.get("qty", 1)),
                           volume_cm3=round(vol_m3 * 1e6, 1), hours=hours)
        quote["note"] = "SANDBOX 公式价（QuoteOrderAdapter 接口），未接 JLCPCB/Xometry"
    except Exception as e:
        cost = round(material_g * float(q.get("g_rate", 0.06))
                     + hours * float(q.get("h_rate", 2.5))
                     + float(q.get("setup", 8.0)), 2)
        quote = {"schema": "quote-estimate/v0", "currency": "USD",
                 "unit_qty": int(q.get("qty", 1)), "unit_cost": cost,
                 "note": "ESTIMATE fallback: 本地公式 (%s)" % str(e)[:40]}
    qp = os.path.join(outdir, "quote.json")
    json.dump(quote, open(qp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    step("报价[公式]", "ESTIMATE", "generated", sha256=_sha_file(qp))

    # 8) conformance：对真实 MoonrakerAdapter 跑门禁矩阵
    conf = None
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core"))
        import conformance
        import device_adapter
        rep = conformance.check_adapter(device_adapter.MoonrakerAdapter(), planp)
        conf = rep
        confp = os.path.join(outdir, "conformance.json")
        json.dump(rep, open(confp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        step("适配器一致性", rep["verdict"], "machine_checked", sha256=_sha_file(confp),
             errors=None if rep["verdict"] == "PASS" else "见 conformance.json")
    except Exception as e:
        step("适配器一致性", "FAIL", "generated", errors=str(e)[:80])

    return _finish(outdir, req, steps, all(s["verdict"] in ("OK", "PASS", "ESTIMATE")
                                           for s in steps))


def _finish(outdir: str, req: dict, steps: list, green: bool) -> dict:
    chain = []
    for s in steps:
        chain.append({k: s[k] for k in s if k != "errors"})
    capsule = {
        "schema": "delivery-capsule/v0",
        "project": req["name"],
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "steps": chain,
        "artifacts": {f: _sha_file(os.path.join(outdir, f))
                      for f in sorted(os.listdir(outdir))
                      if os.path.isfile(os.path.join(outdir, f)) and f != "capsule.json"},
        "verdict": "PASS" if green else "FAIL",
        "evidence_note": "全链最高 machine_checked；无 externally_validated（无外部锚点）；"
                         "ESTIMATE 步骤为公式干跑，不冒称真切片/真报价",
        "r4_disclaimer": R4,
    }
    json.dump(capsule, open(os.path.join(outdir, "capsule.json"), "w",
                            encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"verdict": capsule["verdict"],
                      "steps": [(s["step"], s["verdict"]) for s in steps],
                      "capsule": os.path.join(outdir, "capsule.json")},
                     ensure_ascii=False, indent=1))
    return capsule


def selftest() -> int:
    import tempfile
    req = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirement.example.json")
    hashes = []
    for i in (1, 2):
        with tempfile.TemporaryDirectory() as td:
            cap = run(req, DEFAULT_OPENBIM, os.path.join(td, "run%d" % i))
            assert cap["verdict"] == "PASS", cap["steps"]
            hs = {k: v for k, v in cap["artifacts"].items() if k != "capsule.json"}
            hashes.append(hs)
    assert hashes[0] == hashes[1], "flow not deterministic across runs"
    assert len(hashes[0]) >= 6, hashes[0]
    print("selftest: 3/3 PASS (两遍全链 PASS + %d 产物哈希逐字节一致 + 确定性)" % len(hashes[0]))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="flow.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--req", required=True)
    r.add_argument("--openbim", default=DEFAULT_OPENBIM)
    r.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                 "out", time.strftime("%Y%m%d-%H%M%S")))
    sub.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return selftest()
    cap = run(a.req, a.openbim, a.out)
    return 0 if cap["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
