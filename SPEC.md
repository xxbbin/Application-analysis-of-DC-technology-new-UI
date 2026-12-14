# 区域交直流技术应用研判与电压等级序列规划工作台 — 权威技术规格书（SPEC V1.3）

> **修订时间**：2026-12-15（V1.3 全链路工程成熟版）  
> **GitHub 仓库**：`https://github.com/xxbbin/Application-analysis-of-DC-technology`  
> **本地开发目录**：`C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench`  
> **架构模式**：单一 Python 权威计算核心（FastAPI，默认端口 `8530`）+ Vue 3 / TypeScript / OpenLayers 极简三步流独立 Web 工作台（同源静态托管，零公网 CDN）  
> **仓库隔离红线**：本工程完全独立，严禁修改或反向依赖参考仓库 `DC-permeability-thermal-map` 与 `voltage-tools`。

---

## 一、产品定位与版本演进总览（V1.0 → V1.3）

本工作台面向城市控制性详细规划（控规）及供电网格规划场景，将「**地块五分项直流渗透率白盒测算**」与「**全寿命周期电压等级序列经济比选**」统一于同一套计算账本与空间地图，支撑近期（2026–2030）与远期（2030–2035）双水平年研判：

1. **V1.0–V1.1（「点 + 面」两级直流研判与物理修正）**：
   - **点级 · 点状/台区单级 `10kV/±375V` 直流直供 (`PointDCRecommendation`)**：在上级 10kV 交流网不变的公平前提下，对比常规 `10/0.4kV` 交流配变 + 末端分散整流与 `10kV/±375V` 单级集成整流台区，严格过滤低基数 `G1/G3/ROAD`；
   - **面级 · 片区中压 ±10kV 交直流混联分供 (`HYBRID_AC_DC`)**：双母线纯直流分流（$\lambda_{\text{dc,sub}} = 1.0$，零交流逆变税）、110kV 变电站同址合建两级直降（`shared_110kv`，严禁搭车无 110kV 站的 `AC_35_10_04`）与独立换流站（`dedicated_110kv`，$\ge 20\text{ MW}$）自动比选、真实多边形边缘净距 Prim MST 干线、局域仅计比例备品运维（防止片区与全域重复扣固定管理费）。
2. **V1.1-C（交互式控规配准与高对比渗透率专题图）**：
   - 控规图纸支持鼠标拖动平移、四角缩放、顶部旋转、比例尺自适应方向微调及两点地标相似变换配准（CGCS2000 误差 `< 1e-10°`）；
   - 解析完成后自动隐藏原控规 PDF 底图（右上角提供 `原控规图` 显隐与透明度快捷滑块）；
   - `地块渗透率图` 采用 5 档高对比色带（`<15%` / `15–30%` / `30–45%` / `45–60%` / `≥60%` + 淡灰无负荷）+ 地图悬浮图例 + 鼠标悬停地块读数浮窗。
3. **V1.2（珠三角城网适配、电网侧双纵轴相图、组合方案排名与高速精确求解）**：
   - **候选电压序列勾选开关**：支持自由勾选 6 条候选序列（至少保留 1 条）及 **`珠三角城网（不含 35kV）`** / **`全部序列`** 预设，全链路严格过滤；
   - **电网侧双纵轴临界相图**：全社会口径展示「负荷密度 × 直流渗透率」，电网侧综合/纯财务口径自动切换为「**负荷密度 × 换流造价系数（0.30×–1.20×）**」，点击色块联动刷新一维密度曲线；
   - **「交流主网 + 点状直流直供」并入全域排名与导出**：`AC_WITH_POINT_DC` 按同时率一致性守恒计入六维年费（误差 `< 1e-8`）并与全域统一/分区差异化同台排名；Excel 升级为 **6 表台账**（新增 `全域经济比选总表`），Word 保持 **7 章节**并纳入组合方案；
   - **三处界面可读性修补**：三口径卡片补齐 `万元/年` 单位、30% 经验门槛冲突说明显式挂片区名（当前片区 + 折叠其余片区可点击定位）、点状直流增加「投资界面建议」（全社会净省而电网侧亏时建议归用户红线内专变/综合能源投资）；
   - **多片区分区差异化全局求解器加速**：`_partitioned()` 升级为 BFS 连通序增量边界开销 + 可采纳小众标准增量下界 + 1-flip 上界播种精确分支定界，彻底消除剔除 35kV 后 16 片区组合爆炸。
4. **V1.3（吸顶联动滑块、非造价缓存提速、静态初投资并列对照、空态首屏与卡片修复）**：
   - **换流造价系数顶部吸顶联动滑块 + 后端快算缓存**：后端按除 `dc_converter_cost_scale` 与 `perspective` 外的请求规范哈希建立有界 LRU 缓存（`_horizon_cache`，`/api/evaluate` 与 `/api/sensitivity` 共享），横琴 16 片区真图双水平年评估冷算 `~24s` 降至热重算 `~2.5s`（近 10 倍提速），数值与冷算严格一致（`< 1e-8`）；前端「经济对比」顶部提供 `sticky` 吸顶滑块（`0.20×–1.50×`，步长 `0.05×`，含 `重置`）并与 `参数设置` 双向同步，同时在电网侧相图中绘制不遮挡点击的 `当前 x.xx×` 水平参考线；
   - **静态初投资（`万元`）极简并列对照**：`NetworkPlanResult` 输出 `static_station_investment_wan`、`static_line_investment_wan`、`static_interzone_investment_wan` 与 `static_total_investment_wan`（三项求和严格守恒 `< 1e-8`）；前端排名表加 1 列 `静态初投资(万)`，六维拆解表并列 1 列 `静态初投资(万元)`（严格隔离流量与存量量纲，零冗余文字），同步写入 Excel 第 6 表；
   - **片区卡片高度修复**：`.zone-list` 改纵向 `flex` 滚动（`max-height: 280px`）、`.zone-card` 设 `flex: 0 0 auto; min-height: auto;`，彻底消除 3 行信息被压扁截断问题；
   - **首次进入不自动加载内置算例**：启动仅拉取 `/api/spec`，直接进入干净主工作台（顶栏 `未加载项目`、左侧纯净底图、右侧紧凑空态含 `打开数据输入` 入口）；横琴演示与三片区基准算例保留在 `① 数据输入` 内按需加载。

---

## 二、权威理论依据与技术标准底座

| 模块 | 权威依据 |
| :--- | :--- |
| 用地五分项直流渗透率白盒反推 | DOE/LBNL/NREL 商业建筑用电拆解、`T/CABEE 030-2022`、深圳 `SJG 194-2025`、`docs/典型控规用地直流渗透率反推方法及推荐参数说明.docx` |
| 点状单级直流直供与楼内双母线 | `T/CABEE 030-2022`、深圳 `SJG 194-2025`、Nilsson & Sannino (IEEE PES 2004)、CIGRE TB 793 LVDC/MV-LV 分供案例 |
| 空间负荷密度与供电半径标度律 | H. Lee Willis《Power Distribution Planning Reference Book》（$R^* \propto \sigma^{-1/3}$）、`GB/T 50293`、`DL/T 5729-2023` |
| 中低压直流序列与双极物理方程 | `GB/T 35727-2017`《中低压直流配电电压导则》、Starke et al. (IEEE PES T&D 2008) |
| 换流器二次多项式损耗与可靠性 LCC | CIGRE B4 / IEEE 通用标准（$P_{\text{loss}}^{\text{vsc}} = c_0 S_N + c_1 P + c_2 P^2 / S_N$、`EENS × VOLL`）、`NB/T 11055-2023` |
| 交直流分区混联架构与可行性框架 | CIGRE WG C6.31 (TB 793, 2020) & JWG C6/B4.37 (TB 875)、盛万兴/马钊等《直流配电电压等级序列与典型网络架构初探》 |

---

## 三、单一权威参数契约 (`spec/canonical_spec.json`, v1.2.0)

1. **用地与负荷白盒库**：63 类控规用地五分项（EV/IT/AC/LT/OT）权重与近/远期直流直供系数、31 组单一原型、8 组混合用地、82 个别名、三档密度预设（`v8_high_intensity`、`gb50293_ev_adjusted` 含 S4/S41=10.0 与 S42=6.0 修复、`gb50293_raw`）、U14 集中供冷联动修正、U31 消防远期 ≤15% 硬上限、四级负荷优先级（`manual > platform_load > platform_density > catalog_density`）。
2. **经济与设备库**：折现率 `0.07`；设备寿命（交流变电站 `25` 年、交流线路 `30` 年、直流换流器 `20` 年、直流线路 `30` 年）；运维费率（交流站 `2.5%`、交流线 `2.0%`、直流换流站 `2.8%`、直流线 `2.0%`）；8 组导线库、5 条纯制式候选序列（`AC_110_10_04`、`AC_110_20_04`、`AC_35_10_04`、`DC_10_0375`、`DC_20_15_0375`）与 `HYBRID_AC_DC`、光储自消纳参数 `pv_dc_defaults`、跨区联络与多标准惩罚参数。
3. **点状 `10kV/±375V` 直流直供参数 (`point_dc_defaults`)**：
   - 常规准入门槛 `min_dc_load_mw = 0.30`；刚性直流地类 `["B42", "S4", "S41", "S42", "U15", "S2", "S3", "U14"]` 门槛 `rigid_min_dc_load_mw = 0.15`；
   - 固定费 `18.0 万元`、容量单价 `48.0 万元/MVA`（乘 `dc_converter_cost_scale`）、`k_rs = 1.30`、`unit_capacities_mva = [0.25, 0.5, 0.8, 1.0, 1.5, 2.0]`、`allowed_unit_counts = [1, 2, 3, 4]`、20 年寿命、`2.8%` 运维；
   - 交流基准台区复用 `AC_110_10_04` 配变参数（固定费 `24.0 万` 按直流负荷占比分摊 + 容量 `28.0 万/MVA`，`k_rs = 1.35`，25 年，`2.5%` 运维）。
4. **站内合建直降换流参数 (`hybrid_vsc_defaults`) 与混联规则 (`hybrid_rules`)**：
   - `110kV/±10kV` 同址模块化换流固定费 `480.0 万元`、容量单价 `56.0 万元/MVA`（乘 `scale`）、N-1 装机 `[5..50] MVA × [2, 3, 4]`、`k_rs = 1.50`、DCCB `110.0 万元/回`（乘 `scale`）；
   - `cutoffs = [0.60, 0.50, 0.45, 0.40, 0.35]`、`min_parcel_dc_mw = 0.20`、`min_subnet_mw = 2.0`、`min_ac_mw = 1.0`、`local_fixed_tools_factor = 0.0`。
5. **四档研判阈值 (`decision_defaults`)**：`t1_min_penetration = 0.20`、`experience_threshold = 0.30`、`gray_zone_fraction = 0.05`、`breakeven_min_scale = 0.20`、`breakeven_max_scale = 1.50`。

---

## 四、核心数学模型与后端架构 (`backend/`)

### 4.1 计算引擎 (`backend/core/`)
1. **点级直供 (`point_dc.py`)**：
   - 在上级 10kV 网相同的前提下比较常规交流台区 + 分散整流 vs `10kV/±375V` 单级集成整流台区；
   - 输出三口径费用、年节余、平价换流系数及六维分项增量（`delta_station/om/loss/interface/pv_loss/pv_inverter_wan_yr`）与设备初投资差（`delta_equip_investment_wan`），供全域合成 `AC_WITH_POINT_DC`。
2. **面级混联 (`hybrid_solver.py`)**：
   - 双母线纯直流分流守恒：$P_{\text{dc,sub}} = k_{\text{sim}}\sum_{i\in\Omega_{\text{DC}}} P_{\text{dc},i}$，$P_{\text{ac,sub}} + P_{\text{dc,sub}} = P_{\text{zone}}$，$P_{\text{dc,sub}} + P_{\text{ac,sub}}\lambda_{\text{ac,sub}} = P_{\text{dc,zone}}$；
   - `shared_110kv` 严格仅配对 `AC_110_10_04` / `AC_110_20_04`（禁搭车 `AC_35_10_04`），`dedicated_110kv`（$\ge 20\text{ MW}$）独立建站可配对全部交流底盘；严格审计 $P_{\text{110,total}} = P_{\text{ac,110}} + P_{\text{dc,110}}$；
   - 严格尊重 `request.candidate_sequence_ids` 过滤交流底盘。
3. **单区与多区比选、组合方案与静态初投资守恒 (`single_zone.py`, `multi_zone.py`, `judge.py`)**：
   - 三口径账本：`social_total_wan_yr`（全社会综合）、`utility_with_rel_wan_yr`（电网侧综合）、`utility_financial_wan_yr`（电网侧纯财务），六维求和严格等于对应总年费（误差 `< 1e-8`）；
   - 静态初投资三分项严格守恒：`static_station_investment_wan + static_line_investment_wan + static_interzone_investment_wan == static_total_investment_wan`（误差 `< 1e-8`），适用于全域统一、分区差异化与 `AC_WITH_POINT_DC`（点状直供设备投资差并入站点静态初投资，线路与跨区联络不变）；
   - 精确分支定界 `_partitioned()` 采用 BFS 连通序 + 增量异质边界 + 可采纳小众标准下界 + 1-flip 上界播种，保证与暴力枚举全局最优解零偏差；
   - 非造价参数有界 LRU 缓存（`_horizon_cache`，`maxsize=4`，线程安全，仅对 `default_spec()` 生效）：缓存键排除 `dc_converter_cost_scale` 与 `perspective`，保留其他全部字段；命中时复用空间裁剪、纯交流候选、混联几何与平价换流根，且输出与冷算完全等价（`< 1e-8`）。
4. **双纵轴灵敏度 (`sensitivity.py`)**：
   - `y_axis="auto"` 时：全社会口径输出 `dc_penetration`（0%–100%），电网侧口径自动切为 `dc_converter_cost_scale`（`0.30×–1.20×`）；支持 `candidate_sequence_ids` 过滤与点击色块刷新一维密度曲线；`/api/sensitivity` 共享 `prepared_horizon_zones` 缓存。

### 4.2 数据接入、代理与导出 (`backend/ingest/`, `backend/export/`, `backend/app.py`)
- **三路输入**：
  1. 平台 GeoJSON/JSON (`POST /api/ingest/platform`)，兼容 EPSG:4490/4326、显式 `zone_id` 优先 + 几何相交面积分摊兜底；
  2. 控规图纸上传（PDF/JPG/PNG `/api/ingest/plan/preflight` & `/analyze` & `/analyze-llm`；DXF `/api/ingest/plan/dxf`），离线 CV + RapidOCR + 可选 OpenAI 兼容视觉大模型（API Key 仅浏览器 `localStorage` 保存，后端不落盘）；
  3. 手工片区参数表（含三片区基准算例）。
- **天地图同源代理 (`tianditu_proxy.py`) 三铁律**：服务端非浏览器 UA (`TiandituServerProxy/1.0`)、`ProxyHandler({})` 绕过本地代理、`/v2/administrative` 兼容 WKT，访问日志严格脱敏 Key。
- **三类专业导出**：
  - **GeoJSON (`/api/export/geojson`)**：双水平年片区、地块、混联极核与 MST 干线、`point_dc` 单点直流要素；
  - **Excel 六表台账 (`/api/export/excel`)**：1) `参数与口径说明`、2) `双水平年网格研判汇总`、3) `混联分供与功率守恒`、4) `地块白盒明细`、5) `点状直流直供推荐`、6) `全域经济比选总表`（含六维年费 + 站点/线路/跨区联络/合计静态初投资）；
  - **Word 七章选型计算书 (`/api/export/docx`)**：结论与演进、片区输入与负荷溯源、三口径经济比选（含 `交流主网 + 点状直流直供`）与六维年费、中压混联分供与干线、分层配置与约束及公式审计、跨片区联络与多标准费用、点状直流直供示范节点。

---

## 五、前端工作台交互规格 (`frontend/`)

1. **首次进入状态**：启动仅请求 `/api/spec`，直接呈现干净主工作台（顶栏项目徽标 `未加载项目`，左侧纯净 CGCS2000 格网/底图，右侧紧凑空态含 `打开数据输入` 按钮，**绝不自动运行 `/api/evaluate` 加载演示**）；横琴演示与三片区基准算例保留在 `① 数据输入` 内按需手动加载。
2. **顶部唯一三步工作栏**：
   - `① 数据输入`（统一弹窗：`平台数据` / `上传控规图` 含停靠配准 / `手工片区表` + 快捷加载 `横琴演示` / `三片区基准算例`）；
   - `② 研判视角`：`近期 2026–30 / 远期 2030–35` + `全社会口径 / 电网投资口径`；
   - `③ 导出成果`（下拉：GeoJSON / `Excel 六表台账` / Word 选型计算书 / 当前地图 PNG，外部点击与切弹窗自动收起）；
   - 右侧：`底图定位` + `参数设置`（右侧滑抽屉：候选电压序列 6 项勾选 + `珠三角城网（不含 35kV）` / `全部序列` 预设 + 10 项高级参数；偏离默认值亮黄点）。
3. **主屏 65% 左图 + 35% 右结论（独立定位与裁剪上下文，地图绝不遮挡右栏）**：
   - **左图 3 图层**：`推荐方案图`（默认，叠加 T0–T3 + 灰区 + 中压混联极核/MST 干线 + 高亮点状直供点）、`直流负荷热力图`、`地块渗透率图`（5 档高对比色带 + 悬浮图例 + 悬停浮窗；解析后默认隐藏原 PDF 底图并提供显隐/透明度开关）。
   - **右栏 3 Tab**：
     * **`研判结论`**：4 项顶栏 KPI（反映含点状直供的最优方案）+ 近远期演进对照 + 按片区挂名的 `30% 经验门槛冲突说明` + 完整 3 行无截断的 `片区推荐` 列表 + `点状直流直供推荐` 清单与白盒详情（含 `投资界面建议` 与单地块覆写）；
     * **`经济对比`**：三口径对照卡（带 `万元/年` 单位）+ **吸顶 `换流造价系数` 联动滑块条**（`0.20×–1.50×` + `重置` + 实时平价降幅）+ **四列 `全域实施方案排名`**（含 `静态初投资(万)` 与 `交流主网 + 点状直流直供`）+ **三列 `六维年费用与静态初投资`** + 全页唯一可放大灵敏度图（全社会看渗透率、电网侧看换流造价系数并绘制 `当前 x.xx×` 水平参考线）；
     * **`计算明细`**：分层配置、110kV 功率守恒、约束审计与公式追踪。
4. **去黑话硬约束**：所有 `.vue` 模板禁止裸露 `M1-a`、`M1-b`、`γ_pv`、`v8_high_intensity`、`gb50293_ev_adjusted`、`gb50293_raw`、`shared_110kv`、`dedicated_110kv`、`Ω_DC`、`Ω_AC`、`λ`、`V8`，由自动化测试强制守卫。

---

## 六、自动化验收基线与命令

每次迭代完成后必须在工作区本地环境全部通过：

```powershell
# 1. 后端全量测试（当前基线：32 / 32 PASS）
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v

# 2. 前端类型检查 + 单元测试 + 生产构建与零公网 CDN 校验（当前基线：37 / 37 PASS）
Set-Location frontend
npm.cmd run typecheck
npm.cmd run test
npm.cmd run build
Set-Location ..
```

实测横琴真实 PDF（`samples/横琴土地利用规划图_2024_2035.pdf`，1,134 地块 / 63 图例 / 16 片区，不含 35kV 预设）验收基线：
- 近期（10.13%）：全区 16 片区 T0，推荐 18 处点状直流直供（合计年省 `205.94 万元/年`）；
- 远期（49.39%）：13/13 可行混联全部优于全直流；全社会口径最优交流主网 `28,574.00 万元/年`，叠加 138 处点状直流直供降至 **`26,308.26 万元/年`**（净省 `2,265.74 万元/年`，排名第 1），静态初投资 **`206,157.98 万元`**（站点 `156,222.55` + 线路 `47,446.82` + 跨区联络 `2,488.61`）；冷算 `~24s`、仅调换流造价系数热重算 `~2.5s`。
