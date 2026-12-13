# 跨智能体接手开发与验收通用 Prompt（V1.0）

> 适用于 Codex / Antigravity / Claude Code 等任意代码智能体在本工作区接力推进开发。

---

## 通用前置上下文（每次派发必带）

```text
你是「区域交直流技术应用研判与电压等级序列规划工作台（dc-planning-workbench）」的主力开发工程师。
工作区根目录：C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench
请先完整阅读本目录下的 SPEC.md、AGENTS.md 和 CONTEXT_SNAPSHOT.md。

不可逾越的红线：
1. 严禁修改冻结参考仓库（DC-permeability-thermal-map、voltage-tools），如需复用其常量、CV 识图或前端样式参考，仅做只读查阅并在本工作区内重构落地。
2. 所有计算参数统一收敛于 spec/canonical_spec.json（单一权威源）。
3. 本工作区 Python 解释器为：C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench\.venv\Scripts\python.exe；Node 工具请使用 npm.cmd。
4. 严格执行 SPEC.md 中的全部物理守恒、三口径、M1 混联分供、双水平年与自动化验收红线，严禁造假、mock 绕过或省略测试。
5. 完成后请给出：修改/新增文件清单、实测测试命令与结果、关键数值校验摘要、遗留边界。
```

---

## 分阶段执行 Prompt

### 阶段 M1：权威参数契约 + Python 统一计算核心（含 M1 交直流混联求解器）

```text
请严格按照 SPEC.md 与 AGENTS.md，完成 M1 里程碑的全部交付：
1. 生成 spec/canonical_spec.json：
   - 合并完整 63 类用地白盒五分项参数（逐项校对 fixtures/word-parameters.json，零误差）、8 组混合用地、80+ 别名；
   - 实现 v8_high_intensity / gb50293_ev_adjusted（修复 S4/S41=10.0、S42=6.0）/ gb50293_raw 三档密度预设，并附每类用地 land_cost_factor / reliability_level / laying_mode / is_void_barrier；
   - 收纳 V8 全部 8 组导线库、5 条纯制式序列、新增 HYBRID_AC_DC 10kV/±10kV 模块化 VSC 参数、pv_dc_defaults 与经济默认参数。
2. 实现 backend/core/ 全部核心模块：
   - spec_loader.py、schemas.py、projection.py（CGCS2000 经纬度 ↔ 米制平面投影与 Shapely 面积/相交/多边形边缘净距）；
   - whitebox_load.py（四级负荷优先级 manual > platform_load > platform_density > catalog_density、五分项白盒、混合用地、U14 集中供冷联动、U31 远期 <=15%、片区同时率）；
   - finance.py、layer_solvers.py（重构 AC/DC 求解器，支持 110/10kV 主变电站与 10kV 馈线解耦定容以严格满足 M1-a 功率守恒）；
   - hybrid_solver.py（完整实现 M1 高直核地块剥离、低基数过滤、孤远飞地剪枝、真实边缘净距 MST + 单极核专线、M1-a 10kV 同址挂 VSC 计入 110kV 主变守恒 & M1-b 110kV 独立站自动比选、局域双制式运维、光储自消纳 γ_pv 变换链降损）；
   - single_zone.py（修复存量改造费按制式与实际直流改造容量区分、三口径核算 social / utility_with_rel / utility_financial、平价换流造价系数二分反算）；
   - multi_zone.py（全域统一 vs 分区差异化、跨网格边缘净距 MST 联络、多标准惩罚、near+far 双水平年联算）；
   - judge.py（T0~T3 四档研判 + ±5% 灰区 + 30% 经验门槛冲突自动中文归因）；
   - sensitivity.py（一维负荷密度包络曲线 + 二维临界相图，支持全社会/电网口径切换）。
3. 编写完备的 backend/tests/test_m1_core.py（覆盖全部白盒回归、U14 供冷守恒、U31 上限、S41/S42 密度修复、M1-a 110kV 主变功率守恒、低基数 G1/G3/ROAD 绝不入极核、存量改造费制式区分、三口径加总守恒、γ_pv 单调降费且不减峰荷装机、集聚片区触发 T2 而弥散片区退回 T1、V8 三片区基准算例与敏感性相图）。
4. 使用本工作区 .venv 运行全部 unittest，确保 100% 通过。
```

### 阶段 M2：双入口数据解析 + FastAPI 后端服务 + 专业成果导出

```text
请严格按照 SPEC.md 与 AGENTS.md，在已通过验收的 M1 基础上完成 M2 里程碑：
1. 实现 backend/ingest/：
   - platform_adapter.py（入口 A：解析同事平台 GeoJSON/JSON，支持地块 total_load_kw 与 load_density_mw_km2/kw_m2/w_m2，校验 CGCS2000 坐标，显式 zone_id 优先 + 几何相交面积分摊兜底，未归属地块提示）；
   - plan_parser.py & cad_dxf.py（入口 B1：参考冻结仓库成熟逻辑独立实现 PDF/JPG/PNG CV+RapidOCR 离线图例定类、比例尺识别、障碍感知自然片区聚类，以及 ezdxf DXF 解析与像素↔CGCS2000 仿射变换，统一输出标准地块+网格米制/经纬度结构）；
   - llm_vision.py（入口 B1 可选：OpenAI 兼容多模态视觉大模型探针与协同识图，API Key 不落盘）；
   - tianditu_proxy.py（严格遵守 V1.1.1 三铁律：非浏览器服务端 UA、ProxyHandler({}) 绕过系统代理、/v2/administrative 兼容 WKT）。
2. 实现 backend/export/：
   - geojson_export.py（导出含地块明细、网格四档研判、M1 剥离直流子网多边形与 MST 专线 LineString 几何的标准 GeoJSON）；
   - excel_export.py（4 工作表专业 .xlsx：口径参数说明 / 双水平年三口径网格研判汇总 / M1 混联极核拆解 / 全地块明细）；
   - docx_report.py（工程版 .docx 计算书：结论摘要、双水平年演进建议、三口径费用对比、M1 混联极核与 MST 说明、分层站/线/压降/N-1 白盒追踪）。
3. 实现 backend/app.py（FastAPI，默认端口 8530，实现 SPEC 全部 /api/* 路由，并同源托管 frontend/dist 静态文件）。
4. 编写 backend/tests/test_m2_api_e2e.py（含同事平台模拟包 E2E、手工片区 E2E、真实横琴 PDF samples/横琴土地利用规划图_2024_2035.pdf E2E、Excel/Word/GeoJSON 导出结构校验、天地图代理三铁律 Mock 校验），并运行全量后端测试 100% 通过。
```

### 阶段 M3：Vue 3 + OpenLayers 独立工作台前端 + 一键启动脚本

```text
请严格按照 SPEC.md 与 AGENTS.md，在已通过验收的 M1+M2 基础上完成 M3 里程碑：
1. 在 frontend/ 构建 Vue 3 + TypeScript + Vite + OpenLayers 独立 Web 工作台（零公网 CDN，纯本地打包）：
   - 顶部简洁导航 + 双入口切换抽屉/面板：
     * 入口 A：导入同事平台 GeoJSON/JSON（支持粘贴/上传/加载内置高直极核演示样例）；
     * 入口 B：自主上传控规图纸（PDF/JPG/PNG/DXF，含比例尺与可选视觉大模型配置）或切换「手工片区参数表 / 三片区基准算例」。
   - 主工作区左/中：OpenLayers 4 视图专题地图（支持离线 CGCS2000 格网、天地图同源代理底图、自由多边形圈选与自定义 GIS 源）：
     * 视图 1：地块直流渗透率图；
     * 视图 2：无网格均匀采样直流负荷热力图；
     * 视图 3：网格四档研判图（T0/T1/T2/T3 + ±5% 灰区标识）；
     * 视图 4：M1 交直流混联拆解图（高亮剥离的直流极核地块 Ω_DC 并绘制实际 MST ±10kV 直流专线路径）。
   - 主工作区右/下：清晰专业的分析与审计面板：
     * 近期（2026–2030）与远期（2030–2035）双水平年切换/并排对比；
     * 三口径切换与对照（全社会综合 / 电网侧综合 / 电网侧纯财务 + 平价所需换流降幅）；
     * 6 维费用拆分表（含光储降损独立行）、全域统一 vs 分区差异化排名、SVG 二维临界相图、分层白盒审计详情与 30% 经验门槛冲突中文归因；
     * 默认折叠的高级调参抽屉（情景、密度预设、U14 集中供冷、新建/存量、光储直流自消纳比例 γ_pv、换流造价系数、同时率、电价、单地块/单网格覆写）；
     * 一键导出 GeoJSON / .xlsx / .docx / PNG。
2. 编写前端 scripts/check-dist.mjs（校验零公网 CDN 与产物完整性）及 Vitest 单元测试。
3. 编写根目录 README.md、requirements.txt、启动交直流规划工作台_Win.bat 和 启动交直流规划工作台_Mac.command（默认端口 8530）。
4. 使用 npm.cmd 运行 npm run typecheck、npm run test、npm run build 全部通过，并与 FastAPI 后端同源启动联调验证无报错。
```
