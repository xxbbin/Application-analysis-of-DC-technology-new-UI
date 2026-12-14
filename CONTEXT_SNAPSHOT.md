# 区域交直流技术应用研判与电压等级序列规划工作台 — 上下文快照（V1.3 验收基线）

> **验收时间**：2026-12-15  
> **工作区路径**：`C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench`  
> **当前版本**：**V1.3 全量自动化验收 + 真实浏览器全流程验收通过（后端 32/32 + 前端 Vitest 37/37 + `vue-tsc` + 零公网 CDN 构建校验 + 横琴 16 片区真图缓存提速实测 + 真实浏览器端到端验收全通过）**  
> **冻结仓库隔离确认**：`DC-permeability-thermal-map` 与 `voltage-tools` 零修改、零反向依赖。

---

## 一、V1.3 新增升级（在 V1.2 基础上）

1. **换流造价系数顶部吸顶联动滑块 + 后端非造价参数缓存提速 (`multi_zone.py` / `single_zone.py` / `app.py` / `AnalysisPanel.vue` / `SensitivityCharts.vue` / `charts.ts`)**：
   - 后端新增线程安全有界 LRU 缓存（`_horizon_cache`，排除 `dc_converter_cost_scale` 与 `perspective`），在仅调节换流造价系数或切换口径时直接复用已裁剪地块、纯交流方案、混联几何拓扑与平价换流造价根，并供 `/api/sensitivity` 共享；横琴 16 片区真图双水平年评估从冷启动 **`23.99s`** 降至热重算 **`2.48s`**（近 10 倍提速），灵敏度接口热查询降至 `1.19s`，且数值与冷算保持 `< 1e-8` 严格一致；
   - 前端在 `经济对比` 顶部合并原平价提示为紧凑 **`sticky` 吸顶滑块条**（`0.20× ~ 1.50×`，步长 `0.05×`，含 `重置` 按钮与实时降幅预览），与 `参数设置` 双向同步；拖动松手即刻刷新三口径卡片、全域方案排名、六维拆解、电网侧相图当前系数虚线标记（`当前 0.55×`，不遮挡色块点击）、一维曲线与地图结论。
2. **极简静态初投资（`万元`）与年费用（`万元/年`）双列并排对照 (`schemas.py` / `single_zone.py` / `multi_zone.py` / `excel_export.py` / `AnalysisPanel.vue` / `presentation.ts`)**：
   - 后端在 `ZoneSequenceResult` / `NetworkPlanResult` 补齐 `static_station_investment_wan`、`static_line_investment_wan`、`static_interzone_investment_wan` 三项静态初投资分项（严格守恒求和等于 `static_total_investment_wan`，误差 `< 1e-8`），同步写入 Excel 第 6 表 `全域经济比选总表`；
   - 前端 `全域实施方案排名` 新增 `静态初投资(万)` 列，`六维年费用与静态初投资` 新增 `静态初投资(万元)` 列（站点/线路/联络与改造及底行合计填静态投资，非基建行填 `—`，光储子项留空），量纲分明、零文字冗余。
3. **修复「片区推荐」卡片纵向压扁截断 Bug (`styles.css` / `v11-presentation.test.ts`)**：
   - 将 `.zone-list` 由 `display: grid; max-height: 164px;` 改为 `display: flex; flex-direction: column; max-height: 280px; overflow-y: auto;`，并给 `.zone-card` 设置 `flex: 0 0 auto; min-height: auto;`，确保每张片区卡片完整展示全部 3 行（名称+档位 / 峰荷·直流占比·直供数 / 推荐序列名+灰区），并写入 CSS 回归守卫测试。
4. **首次进入不自动加载内置算例 (`App.vue` / `v11-presentation.test.ts`)**：
   - 页面启动仅拉取 `/api/spec`，直接进入干净的主工作台（左侧纯净底图，顶栏显示 `未加载项目`，右侧极简空态提供 `打开数据输入` 入口，不自动调用 `/api/evaluate`）；横琴演示与三片区基准算例仍保留在 `① 数据输入` 弹窗内供按需加载。

---

## 二、V1.3 最终实测验收基线

- **后端全量测试**：`.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v` → **32 / 32 通过**（83.03s）。
  - 横琴真实 PDF 不含 35kV 预设远期：`AC_WITH_POINT_DC`（138 处）总年费 **`26,308.26 万元/年`**（年省 `2,265.74 万元/年`，排名第 1），静态初投资 **`206,157.98 万元`**（站点 `156,222.55` + 线路 `47,446.82` + 跨区联络 `2,488.61`，守恒误差 `< 1e-8`）。
  - 横琴真图冷算 vs 滑块热算实测：冷算 `23.99s` → `scale=0.65` 热重算 `2.48s`（~10× 提速），热灵敏度 `1.19s`。
- **前端全量校验**：`npm.cmd run typecheck`（0 错）+ `npm.cmd run test`（**37 / 37 通过**）+ `npm.cmd run build`（含 `check-dist.mjs` 零公网 CDN 校验）→ **全部通过**。
- **真实浏览器全流程验收（`http://127.0.0.1:8531/`）**：
  - 0 控制台报错、0 服务端错误；
  - 首屏零自动 `/api/evaluate`、干净底图与右侧空态入口验证通过；
  - 横琴演示与三片区基准所有 `.zone-card` 实测高度 `82.58px`、3 行全部完整无截断；
  - `经济对比` 四列排名与三列年费/静态投资守恒对照验证通过；滑块拉至 `0.55×` 实测全域最优由 `交流主网 + 点状直供`（`7,699.5 万元/年` / `60,630.97 万元`）翻转为 `全域统一 · ±10kV/±375V`（`7,292.21 万元/年` / `43,194.17 万元`），`参数设置` 黄点与值同步、吸顶偏移 `0px`、电网侧相图 `当前 0.55×` 参考线不遮挡色块点击、`重置` 准确还原至 `1.00×`。
