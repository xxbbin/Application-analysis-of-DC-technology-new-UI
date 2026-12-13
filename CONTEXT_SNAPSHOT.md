# 区域交直流技术应用研判与电压等级序列规划工作台 — 上下文快照（V1.0 验收基线）

> **验收时间**：2026-12-14  
> **工作区路径**：`C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench`  
> **当前版本**：**V1.0 全量自动化验收通过（后端 25/25 + 前端 Vitest 16/16 + `vue-tsc` + 零公网 CDN 构建校验 + 8530 端口真实 HTTP 同源联调与三大导出通过）**  
> **冻结仓库隔离确认**：`DC-permeability-thermal-map` 与 `voltage-tools` 零修改、零反向依赖。

---

## 一、已落地核心能力与架构

1. **单一权威参数契约 (`spec/canonical_spec.json`, v1.1.0)**：
   - 收敛 63 类控规用地五分项白盒参数（31 组单一原型 + 8 组混合用地 + 82 个新旧国标/三调别名）、三档负荷密度预设（`v8_high_intensity`、`gb50293_ev_adjusted` 修复 `S4/S41=10.0, S42=6.0`、`gb50293_raw`）、V8 全部 8 组交直流导线库、5 条纯制式序列、新增 `HYBRID_AC_DC` 10kV/±10kV 模块化 VSC 参数及光储自消纳效率参数。
2. **Python 权威计算核心 (`backend/core/`)**：
   - 白盒荷侧引擎：严格遵守 `人工总负荷 > 平台总负荷 > 平台负荷密度 > 目录密度` 四级优先级、U14 集中供冷联动修正（B2 总荷降 35.56%、近 18.23% / 远 61.97%）、U31 远期 ≤15% 硬帽、可选片区同时率。
   - **M1 交直流混联分供求解器 (`hybrid_solver.py`)**：自动屏蔽低基数 `G1/G3/ROAD`、梯度剥离 + 孤远飞地剪枝、基于真实多边形边缘净距的 MST 干线与单极核专线、M1-a（10kV 同址挂模块化 VSC，严格将 `P_ac_10kv + P_dc_10kv` 统一计入 110/10kV 主变定容与损耗）与 M1-b（110kV 独立换流站）自动比选。
   - **存量改造费修复 + 光储自消纳 $\gamma_{\text{pv}}$ + 三口径账本**：区分电压制式与实际直流改造容量；$\gamma_{\text{pv}}$ 仅算变换链降损（全社会加逆变器投资差），绝不虚减峰荷装机；并行输出全社会综合 / 电网侧综合 / 电网侧纯财务三口径及平价换流造价系数二分反算。
   - **双水平年 + 四档研判**：自动联算近期（2026–2030）与远期（2030–2035），输出 T0~T3 + ±5% 临界灰区 + 30% 经验门槛冲突中文归因。
3. **双入口解析、天地图代理与专业导出 (`backend/ingest/`, `backend/export/`, `backend/app.py`)**：
   - 入口 A：同事平台 GeoJSON/JSON 导入（支持 `total_load_kw`、`load_density_mw_km2/kw_m2/w_m2`，显式 `zone_id` 优先 + 米制几何相交面积分摊）。
   - 入口 B：自主上传 PDF/JPG/PNG/DXF 控规图（CV+RapidOCR + 可选 OpenAI 兼容视觉大模型 + 半透明配准）及手工片区参数表 / V8 三片区基准算例。
   - 天地图直连代理严守非浏览器服务端 UA、`ProxyHandler({})` 绕过系统代理、`/v2/administrative` 兼容 WKT 三大铁律及 Key 脱敏。
   - 支持 GeoJSON（含 M1 极核与 MST 路径）、4 工作表 `.xlsx` 台账、6 章节 `.docx` 工程计算书一键导出。
4. **Vue 3 + TypeScript + OpenLayers 独立前端工作台 (`frontend/`) & 一键启动**：
   - 4 视图地图（地块渗透率 / 无网格守恒热力图 / 四档研判+灰区 / M1 极核与 MST 干线拆解图）+ 自由圈选 + 双水平年/三口径对比 + 6 维拆解 + 交互 SVG 相图 + 默认折叠高级调参。
   - 交付 Windows (`启动交直流规划工作台_Win.bat`) 与 macOS (`启动交直流规划工作台_Mac.command`) 一键启动脚本（默认同源 `http://127.0.0.1:8530/`）。

---

## 二、最终实测验收基线

- **后端全量测试**：`.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v` → **25 / 25 通过**（耗时 ~57s）。
  - 横琴真实 PDF 端到端：1,134 地块 / 63 图例 / 16 片区 / 供电面积 26.02 km²（入网研判 23.59 km²），E1 水域负荷 0；近期 10.13%（三口径 T0）→ 远期 49.39%（三口径全域 T1），全链路（预检+识图+双水平年研判+Excel/Word 导出）耗时 ~49.3s。
- **前端全量校验**：`npm.cmd run typecheck` + `npm.cmd run test`（**16 / 16**）+ `npm.cmd run build`（含 `check-dist.mjs` 零公网 CDN 校验）→ **全部通过**。
- **真实 8530 端口 HTTP 同源联调**：
  - `GET /` 与 `frontend/dist/index.html` 字节一致（HTTP 200）；`/api/health`、`/api/spec` 正常；
  - 横琴演示双网格同渗透率（远期 44.18%）实测：集聚区 `compact`（MST `0.092 km`）全社会判 **T2 (`HYBRID_AC_DC` M1-a)**（平价系数 `1.183`，110kV 主变 `45.3508 + 24.7169 = 70.0677 MW` 零误差守恒，电网纯财务平价系数 `0.849`）；弥散区 `dispersed`（MST `3.928 km`）判 **T1**（全社会平价系数 `0.900`）；
  - `/api/export/geojson`（25.3 KB）、`/api/export/excel`（15.4 KB）、`/api/export/docx`（46.4 KB）均实时下载成功。

## 三、已知边界（后续演进可选）
1. 天地图实景底图与视觉大模型接口已通过全量契约/Mock 单测，待配置真实服务端 Key 后在浏览器内点「检测连接」复核线上响应。
2. macOS 启动脚本已做语法核对，未在原生 macOS 机实机执行。
3. 下一阶段若需纳入 **M2 跨片区/馈线 SOP 柔性互联**（DL/T 2860-2024），可在 `backend/core/multi_zone.py` 的跨区联络层按典型日负荷错峰曲线直接拓展。
