# -*- coding: utf-8 -*-
"""registry.py — CapabilityManifest 注册表（标杆流程 v0，零依赖）。

蓝图卡位句：只垄断"连接、校验和可信交付"。注册表是"连接"的最小形态：
第三方适配器只要按 CapabilityManifest 申报能力（格式/传输/取消/安全限制），
即可被检索、被 conformance 检查、被流程编排消费。JSON 文件存储，无服务依赖。

用法::
    python registry.py add <manifest.json>
    python registry.py search --format 3mf --transport rest
    python registry.py selftest
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

FIELDS = ("adapter_id", "formats", "transports", "supports_cancel", "safety")
DEFAULT_STORE = os.path.join(os.path.dirname(__file__), "registry.json")


def validate_manifest(m: dict) -> list[str]:
    errs = []
    for f in FIELDS:
        if f not in m:
            errs.append("missing field: %s" % f)
    if not isinstance(m.get("adapter_id"), str) or not m.get("adapter_id"):
        errs.append("adapter_id must be non-empty string")
    for lst in ("formats", "transports"):
        v = m.get(lst)
        if not isinstance(v, list) or any(not isinstance(x, str) for x in v):
            errs.append("%s must be list[str]" % lst)
    if not isinstance(m.get("supports_cancel"), bool):
        errs.append("supports_cancel must be bool")
    s = m.get("safety") or {}
    for k in ("require_dry_run_pass", "require_approval_token"):
        if k in s and not isinstance(s[k], bool):
            errs.append("safety.%s must be bool" % k)
    return errs


def load(store: str) -> dict:
    if os.path.exists(store):
        return json.load(open(store, encoding="utf-8"))
    return {"schema": "capability-registry/v0", "updated": None, "entries": []}


def save(store: str, reg: dict) -> None:
    reg["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(store, "w", encoding="utf-8") as fh:
        json.dump(reg, fh, ensure_ascii=False, indent=1)


def register(store: str, manifest: dict) -> str:
    errs = validate_manifest(manifest)
    if errs:
        raise ValueError("manifest invalid: " + "; ".join(errs))
    reg = load(store)
    reg["entries"] = [e for e in reg["entries"]
                      if e["adapter_id"] != manifest["adapter_id"]]   # 幂等覆盖
    reg["entries"].append(manifest)
    save(store, reg)
    return manifest["adapter_id"]


def search(store: str, fmt: str | None = None, transport: str | None = None,
           cancel: bool | None = None) -> list[dict]:
    out = []
    for e in load(store)["entries"]:
        if fmt and fmt not in [x.lower() for x in e["formats"]]:
            continue
        if transport and transport not in [x.lower() for x in e["transports"]]:
            continue
        if cancel is not None and e["supports_cancel"] != cancel:
            continue
        out.append(e)
    return sorted(out, key=lambda x: x["adapter_id"])


def selftest() -> int:
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        store = os.path.join(td, "r.json")
        ok = {"adapter_id": "moonraker-x", "formats": ["gcode", "3mf"],
              "transports": ["rest", "ws"], "supports_cancel": True,
              "safety": {"require_dry_run_pass": True, "require_approval_token": True}}
        assert register(store, ok) == "moonraker-x"
        assert register(store, ok) == "moonraker-x"                  # 幂等
        assert len(load(store)["entries"]) == 1
        bad = dict(ok, adapter_id="y", formats="gcode")
        try:
            register(store, bad); raise AssertionError("must reject")
        except ValueError as e:
            assert "formats" in str(e)
        assert [e["adapter_id"] for e in search(store, fmt="3mf")] == ["moonraker-x"]
        assert search(store, fmt="step") == []
        assert search(store, transport="mqtt") == []
        assert search(store, cancel=True) and not search(store, cancel=False)
    print("selftest: 8/8 PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="registry.py")
    ap.add_argument("--store", default=DEFAULT_STORE)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add"); a.add_argument("manifest")
    s = sub.add_parser("search")
    s.add_argument("--format"); s.add_argument("--transport")
    s.add_argument("--cancel", choices=["true", "false"])
    sub.add_parser("selftest")
    args = ap.parse_args()
    if args.cmd == "selftest":
        return selftest()
    if args.cmd == "add":
        m = json.load(open(args.manifest, encoding="utf-8"))
        print("registered:", register(args.store, m))
        return 0
    hits = search(args.store, args.format, args.transport,
                  None if args.cancel is None else args.cancel == "true")
    print(json.dumps(hits, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
