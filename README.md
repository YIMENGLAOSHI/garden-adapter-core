# garden-adapter-core

> [!NOTE]
> **📌 仓库状态** · 🟢 活跃 · `Python` · 最近推送 2026-12-24 · 提交历史见 [commits](https://github.com/YIMENGLAOSHI/garden-adapter-core/commits/main) · **工程枢纽与生态**
> 🏠 [账户主页](https://github.com/YIMENGLAOSHI) ｜ 🗂 [全目录 garden-index](https://github.com/YIMENGLAOSHI/garden-index) ｜ 📜 [运营登记 garden-registry](https://github.com/YIMENGLAOSHI/garden-registry)

**"AI 意图 ↔ 物理世界"的可验证中间层——单一契约来源 + 能力注册表 + 一致性检查器 + 端到端标杆流程。**

卡位一句话：不和软件卷建模、不和模型卷生成，只垄断**连接、校验、可信交付**。

## 现在仓库里有什么（全部零依赖，Python ≥3.10）

| 件 | 作用 | 状态 |
|---|---|---|
| `core/contracts.py` | 契约单一来源：五级证据阶梯（自产封顶 `machine_checked`，越级 ValueError）、`JobReceipt`/`CapabilityManifest`/`SafetyLimits`、一次性 TTL/主体/工具绑定审批票据、写授权与回执审批引用、R4 逐字常量 | selftest 10/10 |
| `core/registry.py` | CapabilityManifest 注册表（JSON 存储、形状校验、幂等注册、按格式/传输检索）——第三方按此申报即可被发现 | selftest 8/8 |
| `core/conformance.py` | 适配器一致性检查器：能力形状、干跑回执形状、真写双门禁、取消语义；**检查器自身带反例夹具可证伪** | selftest 4/4 |
| `bench/flow.py` | 端到端标杆流程（见下） | selftest 3/3，两遍 7 产物哈希逐字节一致 |
| `core/registry.example.json` | 首批 4 个能力申报（moonraker / octoprint / bambu-lan / garden-freecad） | 申报含代际与网络模式 |

## 标杆流程（接口标准在这里"跑硬"）

```
requirement.json → BIM-IR → ir_validate → IFC(STEP) → DXF
  → IFC→IR' 逐元素体积对账(≤1e-6) → DXF 足迹闭环
  → 打印计划[引擎探测: OrcaSlicer 2.5.4 detected / 公式 ESTIMATE]
  → 报价[QuoteOrderAdapter·SandboxVendor 确定性夹具]
  → conformance 门禁(真实 MoonrakerAdapter) → delivery-capsule(sha256 链)
```

```bash
python bench/flow.py run --req bench/requirement.example.json
python bench/flow.py selftest   # 确定性：两遍全链产物哈希逐字节一致
```

实跑证据在 `bench/runs/2026-12-22-pump-skid/`（capsule.json 含 7 产物哈希链）。

### 证据分级纪律（本仓的存在理由）

- 解析/校验/对账 = `machine_checked`（当场可复算）
- 切片与报价 = **`ESTIMATE`**——公式干跑，capsule 里明写"非 Orca 真切片、未接云工厂 API"，不冒称
- 全链**无** `externally_validated`：没有外部锚点就是没有，代码层面拒绝越级
- 每条回执带 R4 逐字常量：告警是核查请求，不是指控

## 与 MCP 2026-07-28 规范的对齐（已核验，2026-12-22）

AAIF/Linux 基金会新版规范的三个机制与本仓契约**语义同构**：

| MCP 2026-07-28 | 本仓对应 |
|---|---|
| MRTR `input_required`（Server 返回问题、Client 带答案重试；`requestState` 须 HMAC/AEAD 防篡改） | `authorize_write_op` + 一次性审批票据（单调时钟 TTL、绑定主体与工具名，成功消费即失效；`JobReceipt.approval_ref` 不包含票据秘密） |
| Tasks 扩展五态（`working/input_required/completed/failed/cancelled`） | `JobReceipt.status` 五枚举 |
| "隐藏工具≠权限控制，每次 tools/call 重新鉴权" | 桥层每次调用独立过门禁，不做列表级信任 |
| 两段式发现 + `ttlMs`/确定性排序 | `search_tools`/catalog-invoke（实测省 ~98% token 的路线） |

`ApprovalTicketStore` 是进程内实现，适用于本地/模拟门禁；进程重启后票据失效，不提供跨进程或持久化存储。

**缺口已闭合（2026-12-22 v0.2.0）**：`garden-freecad-adapter/tools/server_stdio.py` 已对齐 2026-07-28——`server/discover`、每请求 `_meta` 自描述（缺 caps → -32021）、MRTR `input_required`+HMAC `requestState`（篡改/过期 → -32020）、Tasks 映射、确定性排序+ttlMs+private 作用域、旧时代 `initialize` 兼容保留。自检 14/14。

## 时间窗（已核验的外部事实）

- **欧盟电池数字护照**：(EU) 2023/1542，**2027-02-18 强制**（EV/LMT/>2kWh 工业电池）。行业拆解的"五链"中第四链**可信存证**（写入/变更全轨迹、可审计证据链）正是 capsule/回执的主场。
- **MCP 2026-07-28**：发布即"最大修订"，Tier-1 SDK 已跟进、Client 实现参差——企业迁移窗口正当时。

## 五条产业主线与本仓的关系

智能制造（首选楔子，本仓 bench 即其最小验证）· AEC 预制（garden-openbim-adapter）· 具身智能/孪生（同一 IR 双出 URDF/USD，P2）· 高合规行业（capsule 即审计包雏形，Part 11/13485 映射 P2）· 空间计算文创（ir_import 已吃 PLY/GLB）。**楔子只打第一条**，其余挂账不铺开。

## 反模式（写死在纪律里）

不自研 CAD/切片器/ERP；不绑定单一云厂；AI 控物理设备默认 `dry_run`+人工签核；插件标准克制（现契约共 4 个 Protocol，不无限膨胀）。

---

*上游依赖：`garden-openbim-adapter`（IR 核+输入输出层+设备 dry-run 适配器）、`garden-freecad-adapter`（吸收 freecad-mcp）、`evidence-schema`（五级量表源）。本仓是它们的契约收敛点。*

## GSIS-0：实验回执契约（core/gsis.py）

跨仓统一的实验回执最小契约与校验器：身份（domain/code_commit 40 位 SHA）、
上下文（data_origin 与 fixture_only）、转换（deterministic 必须给 tolerance）、
证据（level 不得越过自产上限 `machine_checked`）、状态（NUMERICALLY_SUPPORTED
不得没有 artifacts/tests —— 即「绿着跳过」形态）。

- 校验器：`python core/gsis.py`（内置 8 例自检，含负例；CI 中作为 gating 步骤运行）
- JSON Schema 不单独提供：仓库无 jsonschema 依赖，Python 校验器即唯一可执行契约，
  导出一份无人验证的 Schema 只会制造"看起来有约束"的错觉。
- 与 `core/contracts.py` 的证据阶梯同源；`execution.code_commit` 拒绝分支名/日期标签
  与 TOE-CX 的 T1 门禁（ci/check_pins.py）是同一条规则的两处落地。
