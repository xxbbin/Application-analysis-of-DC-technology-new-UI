# AGENTS.md — 区域交直流技术应用研判与电压等级序列规划工作台（V1.1）

本仓库严格遵循 [SPEC.md](./SPEC.md)（V1.1）作为唯一架构、物理与交互权威规范。所有开发智能体（含 Codex）必须遵守以下红线：

1. **严禁越界修改冻结参考仓库**：
   - 只读参考目录 `DC-permeability-thermal-map` 与 `voltage-tools` 严禁写入或修改任何文件；所有改动仅限于 `C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench`。
2. **单一参数真源**：
   - 所有用地白盒参数、设备库、点状直流台区参数 `point_dc_defaults`、混联站内合建参数 `hybrid_vsc_defaults` 与光储效率参数统一维护在 `spec/canonical_spec.json`（v1.2.0）。
3. **V1.1 物理守恒与公允造价红线（绝不作弊降价硬凑推荐）**：
   - 严禁篡改 V8 原有换流器/交流设备单价去硬凑推荐；
   - 点状单级直流直供（10kV/±375V）必须在上级 10kV 网一致的前提下公允对比 10/0.4kV 交流台区，低基数 `G1/G3/ROAD` 严禁入推荐；
   - 片区中压混联（`HYBRID_AC_DC`）采用双母线纯直流分流（$P_{\text{ac,sub}} + P_{\text{dc,sub}} = P_{\text{zone}}$，消除楼内交流负荷陪葬逆变）、110kV 站内合建两级直降（消除三级套娃，$P_{\text{110,total}} = P_{\text{ac,110}} + P_{\text{dc,110}}$），局域仅计比例备品运维（禁止片区与全域重复扣固定管理基数）；
   - 存量改造费按电压制式与实际直流容量区分；光储自消纳只计变换链降损（全社会加逆变器差），绝不虚减峰荷装机；三口径与六维年费守恒误差 `< 1e-8`。
4. **前端极简三步流与去黑话红线**：
   - 打开直接加载默认演示进入主工作台（不做空白引导页）；
   - 严格落实顶部三步条 + 右侧滑高级调参抽屉 + 左侧 3 图层地图（默认 `推荐方案图`）+ 右侧 3 Tab（`研判结论` / `经济对比` / `计算明细`）；
   - 页面可见中文文案禁止裸露 `M1-a`、`M1-b`、`γ_pv`、`v8_high_intensity`、`gb50293_ev_adjusted`、`Ω_DC` 等代码内部代号。
5. **天地图实测三铁律与零公网 CDN**：
   - 服务端 UA `TiandituServerProxy/1.0`（禁 `Mozilla/5.0`）、`ProxyHandler({})` 绕过系统代理、`/v2/administrative` 兼容 WKT、Key 脱敏；前端产物零公网 CDN。
6. **真测试、真数据、零敷衍**：
   - 每个阶段完成后必须在本工作区 `.venv` / `npm.cmd` 下跑通全量测试并报告真实实测指标。
