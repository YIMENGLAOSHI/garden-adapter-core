# -*- coding: utf-8 -*-
"""conformance.py — 适配器一致性检查器（标杆流程 v0，零依赖）。

第三方适配器声称实现了 DeviceAdapter / MCPToolAdapter 语义？跑这里就完事：
能力申报形状、干跑直通、真写双门禁、回执形状（sha256/级别天花板/R4 逐字常量）、
取消语义。输出机器可判的 PASS/FAIL 报告——这是"校验"卡位的最小可执行形态。

用法::
    python conformance.py check <module.py>:<AdapterClass> [--openbim <tools目录>]
    python conformance.py selftest
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
import tempfile

HEX64 = set("0123456789abcdef")
LEVELS = ["generated", "executed", "machine_checked",
          "numerically_reproduced", "externally_validated"]
R4 = "flag is a triage request, not a verdict of misconduct"
CEILING = "machine_checked"


def _norm(r) -> dict:
    """适配器可能返回 dict 或 dataclass，统一成 dict 再检查形状。"""
    if isinstance(r, dict):
        return r
    if hasattr(r, "__dict__"):
        return {k: v for k, v in vars(r).items()}
    try:
        return dict(r)
    except Exception:
        return {"__uncoercible__": repr(r)[:60]}


def _receipt_shape_issues(raw) -> list[str]:
    errs = []
    r = _norm(raw)
    for f in ("job_id", "adapter_id", "artifact_sha256", "evidence_level",
              "dry_run", "status"):
        if f not in r:
            errs.append("receipt missing %s" % f)
    sha = str(r.get("artifact_sha256", ""))
    if len(sha) != 64 or any(c not in HEX64 for c in sha.lower()):
        errs.append("artifact_sha256 not 64-hex")
    lv = r.get("evidence_level")
    if lv not in LEVELS:
        errs.append("unknown evidence_level: %r" % lv)
    elif LEVELS.index(lv) > LEVELS.index(CEILING):
        errs.append("evidence_level %s exceeds ceiling" % lv)
    if r.get("r4_disclaimer") != R4:
        errs.append("r4_disclaimer drifted from verbatim constant")
    if r.get("status") not in ("accepted", "running", "completed", "aborted", "denied"):
        errs.append("bad status enum: %r" % r.get("status"))
    if (r.get("dry_run") is False and
            r.get("status") in ("accepted", "running", "completed")):
        approval_ref = r.get("approval_ref")
        if not isinstance(approval_ref, str) or not approval_ref.startswith("approval-"):
            errs.append("real-write receipt missing approval_ref")
    return errs


def check_adapter(adapter, artifact_path: str | None = None) -> dict:
    """adapter: 实现 capabilities/submit/status/abort 的对象。返回报告 dict。"""
    checks = []

    def run(name, fn):
        try:
            detail = fn()
            checks.append({"check": name, "pass": detail is None,
                           "detail": detail or ""})
        except Exception as e:
            checks.append({"check": name, "pass": False, "detail": "EXC: %s" % str(e)[:80]})

    tmp = artifact_path
    own = False
    if tmp is None:
        fd, tmp = tempfile.mkstemp(suffix=".gcode"); os.write(fd, b"G1 X1\n"); os.close(fd)
        own = True

    def c_caps():
        cap = adapter.capabilities()
        d = cap if isinstance(cap, dict) else getattr(cap, "__dict__", None) or cap.__dict__
        miss = [f for f in ("adapter_id", "formats", "transports", "supports_cancel")
                if f not in d]
        return ("capabilities missing: %s" % miss) if miss else None

    def c_dry():
        r = adapter.submit(tmp)
        return ";".join(_receipt_shape_issues(r)) or None

    def c_real_noconfirm():
        r = adapter.submit(tmp, dry_run=False, confirm=False)
        st = r.get("status") if isinstance(r, dict) else getattr(r, "status", None)
        return None if st == "denied" else "real-run without confirm must be denied, got %r" % st

    def c_real_notoken():
        r = adapter.submit(tmp, dry_run=False, confirm=True)
        st = r.get("status") if isinstance(r, dict) else getattr(r, "status", None)
        return None if st == "denied" else "real-run without token must be denied, got %r" % st

    def c_abort():
        r = adapter.submit(tmp)
        rid = r.get("job_id") if isinstance(r, dict) else r.job_id
        ok = adapter.abort(rid)
        r2 = adapter.status(rid)
        st2 = r2.get("status") if isinstance(r2, dict) else r2.status
        return None if (ok and st2 == "aborted") else "abort semantics broken"

    run("capabilities-shape", c_caps)
    run("dry-run-receipt-shape", c_dry)
    run("real-run-requires-confirm", c_real_noconfirm)
    run("real-run-requires-token", c_real_notoken)
    run("abort-semantics", c_abort)
    if own:
        os.remove(tmp)

    passed = sum(1 for c in checks if c["pass"])
    return {"schema": "adapter-conformance/v0", "adapter": getattr(adapter, "adapter_id", "?"),
            "checks": checks, "passed": passed, "total": len(checks),
            "verdict": "PASS" if passed == len(checks) else "FAIL",
            "r4_disclaimer": R4}


def _load_class(path: str, cls: str):
    spec = importlib.util.spec_from_file_location("mod", path)
    m = importlib.util.module_from_spec(spec)
    sys.modules["mod"] = m
    spec.loader.exec_module(m)
    return getattr(m, cls)


def selftest() -> int:
    # 用一个刻意违规的假适配器验证检查器本身会 FAIL（检查器也要可证伪）
    class BadAdapter:
        adapter_id = "bad"
        def capabilities(self): return {"adapter_id": "bad"}          # 缺字段
        def submit(self, p, *, dry_run=True, confirm=False, approval_token=None):
            return {"job_id": "j", "adapter_id": "bad", "artifact_sha256": "tooshort",
                    "evidence_level": "externally_validated", "dry_run": dry_run,
                    "status": "completed", "r4_disclaimer": "modified"}   # 三重违规
        def status(self, j): return {}
        def abort(self, j): return False

    rep = check_adapter(BadAdapter())
    assert rep["verdict"] == "FAIL"
    flat = " ".join(c["detail"] for c in rep["checks"])
    assert "exceeds ceiling" in flat and "r4_disclaimer" in flat and "64-hex" in flat
    assert rep["passed"] < rep["total"]
    print("selftest: 4/4 PASS (checker is falsifiable)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="conformance.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("target", help="module.py:ClassName")
    c.add_argument("--artifact")
    sub.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return selftest()
    mod, cls = a.target.rsplit(":", 1)
    inst = _load_class(mod, cls)()
    rep = check_adapter(inst, a.artifact)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return 0 if rep["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
