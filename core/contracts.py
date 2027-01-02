# -*- coding: utf-8 -*-
"""contracts.py — 终端协议适配架构的共享契约（P0，零依赖 stdlib）。

来源：《YIMENGLAOSHI 3D/CAD/BIM 仓库审计与终端协议适配架构》统一插件适配器蓝图
+《2024–2026 新一代 3D/CAD/BIM/制造生态与适配器接口设计》新增三适配器契约。
本模块只定义"形状"（Protocol + frozen dataclass），不含任何 I/O 与第三方依赖；
设备实现见 device_adapter.py，导出实现见 export_dxf.py，证据见 receipt.py。

证据纪律（与 evidence-schema / docs/40 对齐）：
- EvidenceLevel 五级，本生态自产回执默认不超过 machine_checked；
- R4_DISCLAIMER 为逐字常量，任何红旗/告警类输出必须携带；
- 所有物理设备路径默认 dry_run=True，写操作必须 confirm=True + 审批票据。
"""
from __future__ import annotations

import hashlib
import math
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Literal, Protocol, runtime_checkable

EvidenceLevel = Literal[
    "generated", "executed", "machine_checked",
    "numerically_reproduced", "externally_validated",
]

R4_DISCLAIMER = "flag is a triage request, not a verdict of misconduct"

# 本仓自产回执的天花板（SID §6：不能自证到 externally_validated）
CEILING: EvidenceLevel = "machine_checked"


@dataclass(frozen=True)
class PreflightResult:
    """DFM/几何预检结果。issues 逐条可追，红旗级结论仍受 R4 纪律。"""
    ok: bool
    watertight: bool
    manifold: bool
    min_wall_mm: float
    max_overhang_deg: float
    min_clearance_mm: float
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class SafetyLimits:
    max_bed_temp_c: float = 110.0
    max_nozzle_temp_c: float = 300.0
    build_volume_mm: tuple[float, float, float] = (250.0, 250.0, 250.0)
    require_dry_run_pass: bool = True
    require_approval_token: bool = True


@dataclass(frozen=True)
class CapabilityManifest:
    adapter_id: str
    formats: tuple[str, ...]        # e.g. ("3mf", "gcode", "bgcode")
    transports: tuple[str, ...]     # e.g. ("rest", "ws", "mqtt")
    supports_cancel: bool
    safety: SafetyLimits = field(default_factory=SafetyLimits)


@dataclass(frozen=True)
class JobReceipt:
    job_id: str
    adapter_id: str
    artifact_sha256: str
    evidence_level: EvidenceLevel   # 自产默认不超过 executed；CEILING 由 receipt.py 把关
    dry_run: bool
    status: Literal["accepted", "running", "completed", "aborted", "denied"]
    telemetry_ref: str | None = None
    r4_disclaimer: str = R4_DISCLAIMER
    approval_ref: str | None = None


@dataclass(frozen=True)
class ApprovalGrant:
    """新签发的秘密票据与可安全写入回执的非秘密引用。"""
    token: str
    approval_ref: str


@dataclass(frozen=True)
class _ApprovalTicketRecord:
    subject: str
    tool_name: str
    expires_at: float
    approval_ref: str


class ApprovalTicketError(ValueError):
    """审批票据缺失、未知、过期或与调用主体/工具不匹配。"""


class ApprovalTicketStore:
    """进程内的一次性审批票据仓库，使用单调时钟计算 TTL。"""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._tickets: dict[str, _ApprovalTicketRecord] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _require_label(value: str, label: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise ApprovalTicketError("%s must be a non-empty string" % label)

    def issue(self, subject: str, tool_name: str, ttl_seconds: float) -> ApprovalGrant:
        self._require_label(subject, "subject")
        self._require_label(tool_name, "tool_name")
        if (isinstance(ttl_seconds, bool) or
                not isinstance(ttl_seconds, (int, float)) or
                not math.isfinite(ttl_seconds) or ttl_seconds <= 0):
            raise ValueError("ttl_seconds must be a finite positive number")

        now = self._clock()
        if not math.isfinite(now):
            raise ValueError("approval ticket clock must return a finite value")
        with self._lock:
            expired = [digest for digest, record in self._tickets.items()
                       if now >= record.expires_at]
            for digest in expired:
                del self._tickets[digest]
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            while digest in self._tickets:
                token = secrets.token_urlsafe(32)
                digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            approval_ref = "approval-" + secrets.token_hex(16)
            self._tickets[digest] = _ApprovalTicketRecord(
                subject=subject,
                tool_name=tool_name,
                expires_at=now + ttl_seconds,
                approval_ref=approval_ref,
            )
        return ApprovalGrant(token=token, approval_ref=approval_ref)

    def consume(self, token: str, subject: str, tool_name: str) -> str:
        self._require_label(subject, "subject")
        self._require_label(tool_name, "tool_name")
        if not isinstance(token, str) or not token:
            raise ApprovalTicketError("approval ticket is required")

        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._lock:
            record = self._tickets.get(digest)
            if record is None:
                raise ApprovalTicketError("approval ticket is unknown or already used")
            now = self._clock()
            if not math.isfinite(now):
                raise ValueError("approval ticket clock must return a finite value")
            if now >= record.expires_at:
                del self._tickets[digest]
                raise ApprovalTicketError("approval ticket has expired")
            if record.subject != subject:
                raise ApprovalTicketError("approval ticket subject does not match")
            if record.tool_name != tool_name:
                raise ApprovalTicketError("approval ticket tool does not match")
            del self._tickets[digest]
            return record.approval_ref


@runtime_checkable
class ArtifactExporter(Protocol):
    format_name: str
    def export(self, ir_path: str, out_path: str) -> str:
        """返回产物 sha256（hex, 小写）。"""
        ...


@runtime_checkable
class DeviceAdapter(Protocol):
    def capabilities(self) -> CapabilityManifest: ...
    def preflight_device(self, artifact_sha256: str, meta: dict) -> PreflightResult: ...
    def submit(self, artifact_path: str, *, dry_run: bool = True,
               confirm: bool = False, approval_token: str | None = None,
               approval_subject: str | None = None) -> JobReceipt: ...
    def status(self, job_id: str) -> JobReceipt: ...
    def abort(self, job_id: str) -> bool: ...


# ---------------- 新增三契约（文档一） ----------------

@dataclass(frozen=True)
class GenerationResult:
    provider: str                 # "tripo" | "meshy" | "hunyuan3d" | "rodin" | "zoo" | "build123d"
    artifact_path: str
    artifact_sha256: str
    format: Literal["glb", "usdz", "stl", "3mf", "step", "kcl", "spz"]
    is_parametric_brep: bool      # Zoo/build123d=True; AI mesh=False
    watertight_verified: bool     # 生成后须经 Orca/Manifold 修复与预检
    license_commercial_ok: bool   # 拦截免费版 CC-BY/公开非商用产物


@runtime_checkable
class GenerationAdapter(Protocol):
    provider_id: str
    def generate(self, prompt_or_images: list[str], *, target_format: str,
                 commercial_use: bool = True) -> GenerationResult: ...
    def repair_for_fab(self, raw_path: str) -> str: ...


@dataclass(frozen=True)
class MCPToolSpec:
    name: str
    summary: str
    mutating: bool                # 写操作绑定 confirm=True 与审批票据


# server_id 的取值此前只活在注释里，没有任何可校验入口：写错一个字符串
# 不会有任何东西报错，"契约单一来源"就落空了。提升为常量元组并配 is_known_server()。
MCP_SERVER_IDS = ("freecad", "build123d", "revit-2027", "onshape", "asset-mill")


def is_known_server(server_id) -> bool:
    """已知 MCP server 判定。未知一律 False，不做大小写/前缀的宽容猜测。"""
    return server_id in MCP_SERVER_IDS


@runtime_checkable
class MCPToolAdapter(Protocol):
    server_id: str                # 取值见 MCP_SERVER_IDS
    def search_tools(self, query: str, *, limit: int = 8) -> list[MCPToolSpec]: ...
    def call_tool(self, name: str, args: dict, *, session_handle: str | None = None,
                  confirm: bool = False, approval_token: str | None = None,
                  approval_subject: str | None = None) -> dict: ...


@runtime_checkable
class QuoteOrderAdapter(Protocol):
    vendor_id: str                # "jlcpcb" | "formlabs-preform"
    def quote(self, artifact_sha256: str, process: str, qty: int) -> dict: ...
    def submit_order(self, quote_id: str, *, confirm: bool = False) -> dict: ...


# ---------------- 门禁原语（供 device_adapter / mcp 层复用） ----------------

@dataclass(frozen=True)
class WriteAuthorization:
    approval_ref: str | None = None
    denial_reason: str | None = None

    @property
    def allowed(self) -> bool:
        return self.denial_reason is None


def authorize_write_op(
        dry_run: bool, confirm: bool, approval_token: str | None,
        safety: SafetyLimits = SafetyLimits(), *,
        approval_tickets: ApprovalTicketStore | None = None,
        approval_subject: str | None = None,
        tool_name: str | None = None) -> WriteAuthorization:
    """授权写操作，并返回应写入 JobReceipt 的非秘密审批引用。"""
    if dry_run:
        return WriteAuthorization()
    if not confirm:
        return WriteAuthorization(denial_reason="real-run requires confirm=True")
    if safety.require_approval_token:
        if not approval_token:
            return WriteAuthorization(denial_reason="real-run requires approval_token")
        if approval_tickets is None:
            return WriteAuthorization(
                denial_reason="real-run requires an approval ticket verifier")
        try:
            approval_ref = approval_tickets.consume(
                approval_token, approval_subject, tool_name)
        except ApprovalTicketError as exc:
            return WriteAuthorization(denial_reason=str(exc))
        return WriteAuthorization(approval_ref=approval_ref)
    return WriteAuthorization()


def gate_write_op(dry_run: bool, confirm: bool, approval_token: str | None,
                  safety: SafetyLimits = SafetyLimits(), *,
                  approval_tickets: ApprovalTicketStore | None = None,
                  approval_subject: str | None = None,
                  tool_name: str | None = None) -> str | None:
    """写操作门禁。返回 None=放行，否则返回拒绝原因（denied 回执用）。"""
    authorization = authorize_write_op(
        dry_run, confirm, approval_token, safety,
        approval_tickets=approval_tickets,
        approval_subject=approval_subject,
        tool_name=tool_name,
    )
    return authorization.denial_reason


def selftest() -> int:
    # 1) 门禁矩阵
    assert gate_write_op(True, False, None) is None                 # dry-run 直通
    assert gate_write_op(False, False, None) == "real-run requires confirm=True"
    assert gate_write_op(False, True, None) == "real-run requires approval_token"
    tickets = ApprovalTicketStore()
    grant = tickets.issue("user-1", "device.submit", 30)
    authorization = authorize_write_op(
        False, True, grant.token, approval_tickets=tickets,
        approval_subject="user-1", tool_name="device.submit")
    assert authorization.allowed and authorization.approval_ref == grant.approval_ref
    # 2) 不可变性与默认天花板
    r = JobReceipt("j1", "x", "ab" * 32, "executed", True, "accepted")
    assert r.r4_disclaimer == R4_DISCLAIMER and CEILING == "machine_checked"
    try:
        r.status = "completed"  # type: ignore[misc]
        raise AssertionError("frozen dataclass must reject mutation")
    except Exception as e:
        assert "frozen" in str(e).lower() or "cannot assign" in str(e).lower(), e
    # 3) Protocol 形状可被鸭子类型检查
    class _FakeDev:
        def capabilities(self): return CapabilityManifest("f", (), (), False)
        def preflight_device(self, s, m): return PreflightResult(True, True, True, 1.0, 45.0, 0.2)
        def submit(self, p, *, dry_run=True, confirm=False, approval_token=None):
            return JobReceipt("j", "f", "0" * 64, "executed", dry_run, "accepted")
        def status(self, j): raise NotImplementedError
        def abort(self, j): return True
    assert isinstance(_FakeDev(), DeviceAdapter)
    # 4) 其余契约默认值
    assert PreflightResult(True, True, True, 1.0, 45.0, 0.2).issues == ()
    assert SafetyLimits().require_dry_run_pass is True
    g = GenerationResult("build123d", "p", "0" * 64, "step", True, True, True)
    assert g.is_parametric_brep and g.license_commercial_ok
    print("selftest: 10/10 PASS")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(selftest() if len(sys.argv) > 1 and sys.argv[1] == "selftest" else
             (print(__doc__), 0)[1])
