# 区域交直流技术应用研判与电压等级序列规划工作台 — 权威技术规格书（SPEC V1.0）

> **编制时间**：2026-12-14  
> **工程目录**：`C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench`  
> **架构模式**：单一 Python 权威计算核心（FastAPI，默认端口 `8530`）+ Vue 3 / TypeScript / OpenLayers 独立 Web 工作台（同源静态托管，零公网 CDN）  
> **仓库隔离红线**：本工程为独立新工程，严禁修改或反向依赖冻结参考仓库 `DC-permeability-thermal-map` 与 `voltage-tools`。所有参数、样本与代码均在本工程内闭环自洽。

---

## 一、建设目标与核心业务定位

本工具融合原「控规用地直流渗透率热力图」与「区域电网交直流电压等级序列规划 V8.0」两套能力，并补齐中压**交直流混联分供（`HYBRID_AC_DC`）**模型，形成面向配电网规划与前期投资评审的**直流技术应用分级研判与全寿命经济比选工作台**：

1. **双入口兼容**：
   - **入口 A（同事平台成果导入）**：接收外部/同事平台输出的控规地块多边形 + 用地代码 + 算好的地块负荷/负荷密度 + 供电网格划分（CGCS2000 GeoJSON/JSON）。
   - **入口 B（自主独立输入）**：支持不依赖同事平台，自主上传控规图纸（PDF/JPG/PNG/DXF/GeoJSON，含 CV+RapidOCR 离线定类、可选 OpenAI 兼容视觉大模型辅助、比例尺标定与半透明地图配准）或手工录入片区参数表 / 基准算例。
2. **统一物理与经济内核**：
   - 上游统一采用**纯荷侧工程直供五分项白盒模型**（近期 2026–2030 / 远期 2030–2035 双水平年、三情景、U14 集中供冷联动）；
   - 下游在 Willis 空间几何标度 + 全寿命等年值 LCC（CIGRE / IEEE / DL/T 5729 / GB/T 35727）底座上，补齐**基于真实地块剥离的高直核 + 交直流分供混联模型（M1）**与**本地光储直流自消纳效率收益模型**；
   - 输出**三口径经济账本（全社会综合 / 电网侧综合 / 电网侧纯财务 + 平价换流降幅反算）**与**四档直流应用研判（T0 / T1 / T2 / T3 + ±5% 临界灰区）**。

---

## 二、权威理论依据与技术标准底座

所有核心算法均严格依托公开可核查的业界标准与经典理论，禁止引入未经物理推导的黑盒魔数：

| 模块 | 权威依据 |
| :--- | :--- |
| 用地五分项直流渗透率白盒反推 | DOE/LBNL/NREL 商业建筑用电拆解、`T/CABEE 030-2022`、深圳 `SJG 194-2025`、本工程 `docs/典型控规用地直流渗透率反推方法及推荐参数说明.docx` |
| 空间负荷密度与供电半径标度律 | H. Lee Willis《Power Distribution Planning Reference Book》（$R^* \propto \sigma^{-1/3}$）、`GB/T 50293`、`DL/T 5729-2023` |
| 中低压直流电压等级序列与双极物理方程 | `GB/T 35727-2017`《中低压直流配电电压导则》、Starke et al. (IEEE PES T&D 2008) |
| 换流器二次多项式损耗与可靠性 LCC | CIGRE B4 / IEEE 通用标准（$P_{\text{loss}}^{\text{vsc}} = c_0 S_N + c_1 P + c_2 P^2 / S_N$、`EENS × VOLL`）、`NB/T 11055-2023` |
| 交直流分区混联架构与可行性框架 | CIGRE WG C6.31 (TB 793, 2020) & JWG C6/B4.37 (TB 875)、中国电科院盛万兴/马钊等《直流配电电压等级序列与典型网络架构初探》 |
| 光储直流变换链效率增益 | Nilsson & Sannino (IEEE PES 2004) *Efficiency analysis of low- and medium-voltage DC distribution systems* |

---

## 三、单一权威参数契约 (`spec/canonical_spec.json`)

全工程有且仅有一份权威参数文件 `spec/canonical_spec.json`，禁止在其他代码中硬编码重复参数表：

1. **63 项控规用地白盒模型**：
   - 完整覆盖 `fixtures/word-parameters.json` 全部 31 组单一原型（五分项 `EV / IT / AC / LT / OT`，$\sum w_i = 100\%$；`near` / `far` 标定 $\alpha_i$）及 8 组混合用地预设负荷权重、`80+` 新旧国标/三调别名 `code_aliases`。
   - 特殊规则冻结：
     - `U31` 消防用地远期 `OT = 2.5%` 且未人工覆写时渗透率硬上限 $\le 15\%$；
     - `U12` 供电用地：`status = "excluded"`（N/A，不计负荷分母，非物理障碍）；
     - `A7 / G2 / E1 / E2 / E9`：`status = "zero"`（0 MW / 0%；其中 `G2/E1/E2/E9` 设 `is_void_barrier = true`）；
     - `G1 / G3 / ROAD`：`status = "active"` 且 `low_load_base_warning = true`（严禁仅凭远期 73% 高占比进入中压直流极核；`G1` 面积 $\ge 35{,}000\text{ m}^2$ 时聚类视为隔断障碍）；
     - `H6` 发展备用地：默认 `status = "pending"`（不计负荷；可选配置 `h6_policy = "zone_mean"` 时按片区均值占位，或人工覆写）；
     - `U14` 区域集中供冷联动：开启时对 `B / B1 / B2 / A1 / B6 / H93` 将 $w_{\text{AC}}$ 降至 10% 并保持其余 4 项绝对负荷不变（`loadFactor = (1 - w_AC) / 0.9`），剥离负荷转计同片区最近 `U14` 能源站（如 `B2` 总负荷降 `35.56%`，近期渗透率升至 `18.23%`、远期升至 `61.97%`）。
2. **三档负荷密度预设（彻底修复原热力图 `S41/S42` 0.225 畸变）**：
   - `v8_high_intensity`（**默认规划测算预设**）：采用高强度远景开发密度（如 `R2=18`, `B2=38`, `M0=24`, `S41=10`, `S42=6 MW/km²`）；
   - `gb50293_ev_adjusted`（**国标充换电修正预设**）：常规用地取 GB/T 50293 区间中值，专项电动公交/停车场 `S4/S41=10.0`、`S42=6.0`、`B42=45.0`、`U15=25.0`、`S2=12.0`、`S3=20.0`、`U14=18.0 MW/km²`，消除 26~44 倍权重畸变；
   - `gb50293_raw`（**历史回归兼容预设**）：严格复现原热力图旧正则提取值（`S41=0.225`），仅用于历史单测对齐与对照。
   - 同时保留每类用地的 `land_cost_factor`、`reliability_level`、`laying_mode` 缺省属性，用于片区环境参数自动加权推导。
3. **废弃 V8 黑盒静态 `dc_penetration`**：不再作为默认计算源，仅保留于文档说明中作历史对比。
4. **设备库与候选电压序列库**：
   - 继承 V8 全部 8 组交直流导线/电缆库（`AC_10kV / AC_20kV / AC_35kV / AC_04kV / DC_20kV_LL / DC_40kV_LL / DC_3kV_LL / DC_075kV_LL`）；
   - 继承 5 条纯制式序列：`AC_110_10_04`、`AC_110_20_04`、`AC_35_10_04`、`DC_10_0375`、`DC_20_15_0375`；
   - 新增 **`HYBRID_AC_DC` 模块化 VSC 设备参数**：
     - 10kV/±10kV 站内同址模块化 VSC：单台容量 `[5.0, 10.0, 15.0, 20.0]` MVA，允许台数 `[2, 3, 4]`（强制 N-1 校核，停一台按 1.3 倍短时应急过载校核），站内扩建固定土建费 `420.0` 万元（不重复征地），容量单价 `50.0` 万元/MVA，每回 ±10kV 出线 DCCB `110.0` 万元/回，损耗系数 `c0=0.0026, c1=0.0068, c2=0.0038`，寿命 20 年，年运维率 `0.028`；
     - 末端 DC 层复用 `±10kV/±375V` 直流变压器参数；
     - 局域双制式运维与备品增量：按直流子网设备投资执行 `mix_penalty_defaults` 对应比率（工具基数按局域站点折减系数 `0.35`，防单区重复放大）。
   - 新增 **光储直流自消纳参数 `pv_dc_defaults`**：
     - `eta_pv_inverter = 0.96`、`eta_ac_rectifier = 0.95`、`eta_dc_dcdc = 0.98`；
     - `pv_inverter_cost_diff_wan_per_mw_yr = 4.2`（仅计入全社会口径，电网口径为 `0`）。

---

## 四、核心数学模型规范

### 4.1 统一地块负荷与白盒渗透率计算

1. **负荷来源严格优先级（逐地块记录 `load_source`）**：
   - ① `manual`：`custom_total_load_kw / 1000`
   - ② `platform_load`：`total_load_kw / 1000`
   - ③ `platform_density`：`load_density_mw_km2 * area_m2 / 1e6`（兼容 `load_density_kw_m2 * area_m2 / 1000` 或 `load_density_w_m2 * area_m2 / 1e6`）
   - ④ `catalog_density`：`catalog_density(code, density_preset) * area_m2 / 1e6`
2. **白盒渗透率公式**：
   - 单一原型：$\eta_{\text{model}} = \sum_{k \in \{\text{EV,IT,AC,LT,OT}\}} w_k \cdot \alpha_k(h)$
   - 混合用地：按有效份额 $s_j^{\text{eff}} = \frac{s_j \cdot f_j}{\sum s_m f_m}$ 加权（$f_j$ 为集中供冷负荷因子），再乘情景系数 $k_{\text{scen}} \in \{0.8, 1.0, 1.2\}$ 并截断至 $[0, \eta_{\max}]$。
   - **禁止使用不守恒的等权算术平均**处理混合用地或片区聚合。
3. **片区/网格聚合与同时率**：
   - 地块优先按显式 `zone_id` 归属；未提供 `zone_id` 时按与网格多边形的**米制几何相交面积比例**分摊总负荷与直流负荷；
   - 片区峰荷应用可选同时率 $k_{\text{sim}} \in [0.5, 1.0]$（默认 `1.0`）：$P_{\text{zone}} = k_{\text{sim}} \sum_i P_i$，$P_{\text{dc,zone}} = k_{\text{sim}} \sum_i P_{\text{dc},i}$，$\lambda_{\text{zone}} = P_{\text{dc,zone}} / P_{\text{zone}}$。

### 4.2 存量改造费 Bug 修复（区分电压制式与实际改造容量）

`compute_existing_retrofit_cost(zone, sequence_id, kb, r, dc_load_mw=None)`：
- 若 `planning_nature == "new"`：`0`；
- 若 `planning_nature == "existing"`：
  - `AC_110_10_04`（常规沿用既有 10kV 交流制式）：`0`；
  - `AC_35_10_04`（沿用 10kV 中压配网）：`0`；
  - `AC_110_20_04`（既有 10kV 升压 20kV）：按全区负荷 × 升压过渡系数 `0.50` 计年化改造费；
  - `DC_10_0375` / `DC_20_15_0375`（全直流替代）：按全区负荷 $P_{\text{zone}}$ 计 100% 过渡双压与提前退役残值年摊销；
  - `HYBRID_AC_DC`（局域直流分供）：**仅按实际直流子网负荷 $P_{\text{dc,sub}}$** 计过渡双压与提前退役残值年摊销。

### 4.3 `HYBRID_AC_DC`（M1：高直核地块剥离 + 交直流分供）完整求解算法

仅当片区具备地块明细时启用真实地块剥离（无地块明细的手工片区模式，自动标注为 `HYBRID_AC_DC` 需地块数据或按可选聚集度占位）。

#### 步骤 1：候选高直核筛选与梯度剥离
1. **准入过滤**：仅保留 `status == "active"` 且 `low_load_base_warning == False`（自动排除公园 `G1`、广场 `G3`、道路 `ROAD`）的地块。
2. **梯度候选集合**：对门槛 $\eta_{\text{cut}} \in \{0.60, 0.50, 0.40, 0.30\}$：
   - 选出 $\eta_i \ge \eta_{\text{cut}}$ 且单体直流负荷 $\ge 0.2\text{ MW}$（或 150m 邻域聚簇后总直流负荷 $\ge 1.5\text{ MW}$）的地块组成初选集 $\Omega_{\text{DC}}^{(0)}$；
   - **孤远飞地边际剪枝**：将 $\Omega_{\text{DC}}^{(0)}$ 中相距 $\le 50\text{ m}$ 的地块合并成连通簇 $\{C_1, \dots, C_m\}$，以直流负荷最大簇为主核，若某个小簇（$P_{\text{dc}}(C_j) < 3.0\text{ MW}$）接入主核/最近簇的边缘净距直流专线年费 $>$ 该簇免去交流整流的年收益（全社会口径上限），则将其剔除回 $\Omega_{\text{AC}}$；
   - 有效条件：剥离后 $P_{\text{dc,sub}} \ge 1.5\text{ MW}$ 且 $P_{\text{ac,sub}} \ge 1.0\text{ MW}$。
3. **LCC 择优**：对每个去重后的有效候选集合执行步骤 2–4，取主评估口径下可行总年费用最低者作为最优混联子网 $\Omega_{\text{DC}}^*$。

#### 步骤 2：真实米制几何 MST 增量直流干线计算（防重算）
1. 将 $\Omega_{\text{DC}}$ 中边缘距离 $\le 50\text{ m}$ 的地块聚合为直流极核簇 $C_1, \dots, C_m$；
2. 若 $m \ge 2$，计算所有簇对之间的真实**多边形边缘净距** $d_{\text{edge}}(C_u, C_v)$（连片地块为 0，绝不使用质心距重复计算内部供电半径），用 Prim 算法求最小生成树，得增量簇间互联干线长：
   $$L_{\text{mst}} = k_q \sum_{(u,v) \in \text{MST}} d_{\text{edge}}(C_u, C_v)$$
3. **单极核/小面积专线接入校正**：令片区总负荷加权质心为近似变电站站址 $O_{\text{hub}}$，若直流子网面积 $A_{\text{dc}} < 0.25 A_{\text{zone}}$，计算 $O_{\text{hub}}$ 到 $\Omega_{\text{DC}}$ 最近边缘的距离 $L_{\text{lead}} = k_q \cdot d_{\text{edge}}(O_{\text{hub}}, \Omega_{\text{DC}})$；总增量直流中压干线长度 $L_{\text{dc,trunk}} = L_{\text{mst}} + L_{\text{lead}}$。
4. 对 $L_{\text{dc,trunk}}$ 按 `DC_20kV_LL`（±10kV）标准电缆选满足热稳定与压降约束（$\Delta U\% \le 5.5\%$）的最优截面与回路数 $N_{\text{trunk}}$，计算干线静态投资、年折旧、年运维与直流电阻年损耗 $P_{\text{loss,trunk}} = N_{\text{trunk}} \cdot 2 \gamma (P_{\text{per}} / 20)^2 r_0 L_{\text{dc,trunk}}$。

#### 步骤 3：双电源接入层级自动比选（严格 110kV 主变功率守恒！）
- 记 $\Omega_{\text{AC}}$ 面积 $A_{\text{ac}} = \max(0.05, A_{\text{zone}} - A_{\text{dc}})$、总负荷 $P_{\text{ac}}$、剩余直流渗透率 $\lambda_{\text{ac}}$；
- 记 $\Omega_{\text{DC}}$ 面积 $A_{\text{dc}} = \max(0.05, \sum_{i\in\Omega_{\text{DC}}} A_i)$、总负荷 $P_{\text{dc}}$、内部直流渗透率 $\lambda_{\text{dc,sub}}$。

**子模式 M1-a（10kV 母线侧同址挂接模块化 VSC，适用 $P_{\text{dc}} \le 80\text{ MW}$）**：
1. 直流低压层（±10kV/±375V）：调用 `DCLayerSolver` 求解 $P_{\text{dc}}$（面积 $A_{\text{dc}}$），逆序传递得 ±10kV 负荷 $P_{\text{dc,mv}} = P_{\text{dc}} / \eta_{\text{dc,lv}}$；
2. 直流中压馈线与 MST 干线：求解 ±10kV 内部馈线 + MST 干线，逆序传递得 VSC 直流出口负荷 $P_{\text{vsc,out}} = P_{\text{dc,mv}} + P_{\text{loss,dc\_mv}} + P_{\text{loss,trunk}}$；
3. 同址 10kV/±10kV 模块化 VSC：按容载比 `1.50` 与 N-1 规则从 `[5, 10, 15, 20]` MVA × `[2, 3, 4]` 选离散模块组合，计站内扩建固定费 + 模块容量费 + DCCB 费 + 二次多项式换流损耗 $P_{\text{loss,vsc}}$，逆序得汇入 10kV 交流母线的总有功负荷：
   $$P_{\text{dc,10kV}} = P_{\text{vsc,out}} + P_{\text{loss,vsc}}$$
4. 交流低压层（10/0.4kV）与 10kV 交流馈线：调用 `ACLayerSolver` 仅对 $P_{\text{ac}}$（面积 $A_{\text{ac}}$）求解，得 10kV 交流侧所需母线负荷 $P_{\text{ac,10kV}}$；
5. **110/10kV 交流主变电站（严守功率守恒！）**：
   - 主变电站总承载负荷为 $P_{\text{110,total}} = P_{\text{ac,10kV}} + P_{\text{dc,10kV}}$（严格包含 AC+DC 全部功率！）；
   - 按 $P_{\text{110,total}}$ 统一计算 110/10kV 主变电站座数、离散主变台数与容量、主变固定与容量投资、主变空载与负载损耗，并校验单站容量上限与 N-1；
   - 10kV 交流出线间隔数与馈线长度仅按 $P_{\text{ac}}$ 核算，不重复计直流部分。

**子模式 M1-b（110kV/±10kV 独立换流站，适用 $P_{\text{dc}} \ge 20\text{ MW}$）**：
- $\Omega_{\text{AC}}$ 独立调用 `AC_110_10_04` 求解（$A_{\text{ac}}, P_{\text{ac}}$）；
- $\Omega_{\text{DC}}$ 独立调用 `DC_10_0375` 求解（$A_{\text{dc}}, P_{\text{dc}}$）+ 叠加 MST 增量干线投资与损耗。

在 $P_{\text{dc}} \in [20, 80]\text{ MW}$ 区间自动比选 M1-a 与 M1-b，取可行总年费用更低者。

#### 步骤 4：混联子网末端接口、光储自消纳与局域双制式运维
- 末端接口费：
  $$C_{\text{user}}^{\text{hyb}} = P_{\text{ac}} \lambda_{\text{ac}} c_{\text{ac}\to\text{dc}} + P_{\text{dc}} \left[(1 - \lambda_{\text{dc,sub}}) c_{\text{dc}\to\text{ac}} + \lambda_{\text{dc,sub}} \delta_{\text{match}} c_{\text{dc}\to\text{dc}}\right]$$
- 局域双制式运维/备品增量 $C_{\text{mix,local}}$：按直流子网静态设备投资套用 `mix_penalty_defaults`（`spare_ratio_dc`, `extra_om_rate_dc` 及折减后的 `tool_base_dc`/`mgmt_fixed_dc`），防微负荷盲目混联；
- 光储自消纳节余（$\gamma_{\text{pv}} \in [0, 0.5]$，默认 `0`）：
  - 对直流直供负荷 $P_{\text{dc,direct}}$（`HYBRID_AC_DC` 取 $P_{\text{dc}} \lambda_{\text{dc,sub}}$；全直流 `DC_*` 取 $P_{\text{zone}} \lambda_{\text{zone}}$；纯 `AC_*` 为 0）：
    $$\Delta C_{\text{pv,loss}} = 0.1 \cdot c_e \cdot (\gamma_{\text{pv}} P_{\text{dc,direct}} T_{\max}) \cdot (\eta_{\text{dcdc}} - \eta_{\text{inv}}\eta_{\text{rect}})$$
    $$\Delta C_{\text{pv,inv}} = \gamma_{\text{pv}} P_{\text{dc,direct}} \cdot c_{\text{pv,inv,diff}} \quad (\text{仅全社会口径计入，电网口径为 } 0)$$
  - 不扣减任何主变、换流器或馈线的峰荷定容容量。

### 4.4 三口径核算、平价反算与四档研判

对任一片区/全域方案，**同时计算并输出三套口径年费用**：
1. **全社会综合年费用 (`social_total_wan_yr`)** = 站建年费 + 线建年费 + 运维年费 + 网损年费 + 停电损失 VOLL + 末端接口 $C_{\text{user}}$ + 存量改造 + 跨区联络 + 多标准惩罚 − ($\Delta C_{\text{pv,loss}} + \Delta C_{\text{pv,inv}}$)
2. **电网侧综合年费用 (`utility_with_rel_wan_yr`)** = 站建年费 + 线建年费 + 运维年费 + 网损年费 + 停电损失 VOLL + 存量改造 + 跨区联络 + 多标准惩罚（不含用户侧接口 $C_{\text{user}}$ 与业主光储设备差；光储公网降损单列附注）
3. **电网侧纯财务年费用 (`utility_financial_wan_yr`)** = 电网侧综合年费用 − 停电损失 VOLL（仅供电局直接财务成本）

**平价换流造价降幅反算 (`breakeven_dc_cost_scale`)**：
- 在 `[0.20, 1.50]` 区间二分查找，使最优含直流方案（`HYBRID_AC_DC` 或 `DC_*`）打平最优纯交流方案的 `dc_converter_cost_scale` 临界值；若当前 `1.0` 已胜出，输出 `>= 1.0` 溢价裕度，若 `0.20` 仍不平价则标 `null`。

**四档直流技术应用研判（按当前选定评估口径执行，同时附其他两口径结论）**：
- **T3（全直流双极配网）**：最优可行方案为 `DC_10_0375` / `DC_20_15_0375`；
- **T2（中压交直流混联分供）**：最优可行方案为 `HYBRID_AC_DC`（区分 M1-a 10kV 挂接 / M1-b 110kV 独立站）；
- **T1（交流主网 + 低压/用户侧光储直柔）**：最优中压方案为 `AC_*`，且综合直流渗透率 $\eta_{\text{dc}} \ge 20\%$；
- **T0（常规纯交流配网）**：最优为 `AC_*` 且 $\eta_{\text{dc}} < 20\%$；
- **临界灰区**：最优含直流方案相对最优纯交流方案的年费用节余率落在 `[-5%, +5%]` 时，标 `is_gray_zone = true`；
- **30% 经验门槛冲突归因**：若（$\eta_{\text{dc}} \ge 30\%$ 但判 T0/T1）或（$\eta_{\text{dc}} < 30\%$ 但判 T2/T3），自动输出结构化中文归因原因（低负荷密度、空间弥散 MST 电缆过长、电网口径不含用户整流收益、局域极核高度集聚、多标准惩罚反超等）。

---

## 五、系统目录结构与 API 接口契约

```text
dc-planning-workbench/
├── AGENTS.md                        # Codex/智能体工程指令与不可逾越红线
├── SPEC.md                          # 本权威技术规格书
├── CROSS_AGENT_DEV_PROMPT.md        # 跨智能体分阶段开发与验收 Prompt
├── CONTEXT_SNAPSHOT.md              # 演进基线与实测验证快照
├── README.md                        # 使用手册 + 同事平台接口对接说明
├── 启动交直流规划工作台_Win.bat      # Windows 一键启动（默认端口 8530）
├── 启动交直流规划工作台_Mac.command  # macOS 一键启动（默认端口 8530）
├── requirements.txt                 # Python 依赖清单
├── spec/
│   └── canonical_spec.json          # 全工程唯一权威参数表
├── docs/                            # 冻结只读基准文档与图例
├── samples/                         # 冻结只读样本（横琴 2024–2035 PDF）
├── fixtures/                        # 冻结只读黄金回归夹具（word-parameters.json 等）
├── backend/
│   ├── app.py                       # FastAPI 入口 + 同源托管 frontend/dist
│   ├── core/
│   │   ├── spec_loader.py           # 权威参数加载与 Pydantic v2 模型校验
│   │   ├── schemas.py               # 统一输入/评估/三口径/四档研判/白盒追踪模型
│   │   ├── projection.py            # CGCS2000 经纬度 ↔ 本地米制平面几何投影与面积/净距计算
│   │   ├── whitebox_load.py         # 63 类白盒渗透率、负荷优先级、U14 集中供冷联动、同时率
│   │   ├── finance.py               # 资金回收系数 CRF、最大负荷损耗小时数 τ_max
│   │   ├── layer_solvers.py         # AC/DC 单层 Willis+LCC 求解器（含共享电源分摊与 110kV 主变守恒接口）
│   │   ├── hybrid_solver.py         # M1 高直核剥离 + 真实边缘净距 MST + M1-a/M1-b 比选 + 光储降损
│   │   ├── single_zone.py           # 单片区全序列求解（含存量改造费修复 + 三口径拆分 + 平价反算）
│   │   ├── multi_zone.py            # 全域统一 vs 分区差异化 + 跨网格 MST 联络 + 多标准惩罚 + 双水平年联算
│   │   ├── judge.py                 # T0~T3 四档研判 + ±5% 灰区 + 30% 门槛冲突自动归因
│   │   └── sensitivity.py           # 一维负荷密度曲线 & 二维 (σ × λ) 临界相图
│   ├── ingest/
│   │   ├── platform_adapter.py      # 入口 A：同事平台 GeoJSON/JSON 标准化解析与网格分摊
│   │   ├── plan_parser.py           # 入口 B1：PDF/JPG/PNG CV+RapidOCR 图例定类、比例尺、空洞分区
│   │   ├── llm_vision.py            # 入口 B1 可选：OpenAI 兼容多模态视觉大模型协同识图
│   │   ├── cad_dxf.py               # 入口 B1：ezdxf CAD 解析与像素↔CGCS2000 仿射变换
│   │   └── tianditu_proxy.py        # 天地图直连代理（严守 V1.1.1 三铁律）
│   ├── export/
│   │   ├── geojson_export.py        # 标准化 GeoJSON/JSON 回传包（含 M1 极核与 MST 路径）
│   │   ├── excel_export.py          # 4 工作表专业 .xlsx 台账导出
│   │   └── docx_report.py           # 工程版 .docx 选型计算书导出
│   └── tests/                       # 完整自动化单元测试与 E2E 测试套件
└── frontend/                        # Vue 3 + TypeScript + Vite + OpenLayers 独立工作台
    ├── index.html
    ├── package.json
    ├── vite.config.ts
    ├── scripts/check-dist.mjs       # 零公网 CDN 强校验
    └── src/                         # 4 视图地图 + 双入口导入 + 双水平年/三口径面板 + 白盒审计 + 相图
```

### 核心 REST API 契约（`/api/...`）
- `GET /api/health`：健康检查与权威参数版本
- `GET /api/spec`：获取权威参数表与基准算例模板
- `POST /api/ingest/platform`：入口 A — 导入同事平台 GeoJSON/JSON，返回标准化预览与地块校验摘要
- `POST /api/ingest/plan/preflight` & `POST /api/ingest/plan/analyze`（及 `analyze-llm`、`dxf`）：入口 B1 — 控规图纸/DXF 识图解析
- `POST /api/evaluate`：统一核心研判接口（支持地块模式与手工片区模式；固定返回 **near + far 双水平年** × **三口径** × **四档研判 T0~T3** + **M1 直流极核与 MST 几何** + **白盒审计追踪**）
- `POST /api/sensitivity`：一维负荷密度包络曲线与二维临界相图
- `POST /api/export/geojson`、`POST /api/export/excel`、`POST /api/export/docx`：成果包导出
- `GET /api/tianditu/tile`、`/api/tianditu/search`、`/api/tianditu/administrative`、`/api/tianditu/check`：同源天地图代理（严守非浏览器 UA、`ProxyHandler({})` 绕过系统代理、`/v2/administrative` 三铁律）

---

## 六、强制自动化验收红线（必须全部通过）

1. **白盒回归一致**：全部 31 组单一原型 + 8 组混合用地 + `B2` 供冷修正（总荷降 35.56%、近 18.23% / 远 61.97%）+ `U31` 远期 ≤15% 与 `fixtures/word-parameters.json` 误差 $< 10^{-4}$。
2. **物理守恒硬断言**：
   - `M1-a` 10kV 挂接 VSC 时，110/10kV 主变承载负荷严格等于 `P_ac_10kv + P_dc_10kv`；
   - 低基数地类（`G1/G3/ROAD`）绝不进入 M1 剥离直流子网；
   - 存量区改造费：`AC_110_10_04 == 0`、`HYBRID_AC_DC` 按直流子网容量计、`DC_*` 按全区负荷计；
   - 三口径分项之和严格等于各自总年费用（误差 `< 0.5 万/年`）；
   - $\gamma_{\text{pv}}$ 增大时含直流方案年费严格单调递减且主变/换流器装机容量不变；
   - `gb50293_ev_adjusted` 预设下 `S41=10.0`、`S42=6.0 MW/km²`，彻底修复 0.225 畸变。
3. **双入口 E2E 验证**：
   - 同事平台模拟 GeoJSON（含 `load_density_mw_km2` 与 `total_load_kw` 混合、极核集聚片区 vs 弥散片区对比）验证：集聚片区在远期能正确触发 **T2 混联分供** 并输出 MST 专线路径，弥散片区合理退回 **T1**；
   - 真实横琴 PDF（`samples/横琴土地利用规划图_2024_2035.pdf`）端到端解析 + 评估 + Excel/Word 导出全通过；
   - V8 基准三片区手工算例端到端全通过；
   - 前端 `typecheck` + `test` + `build` + 零公网 CDN 校验全通过，FastAPI 实际启动后同源访问与 API 联调全通过。
