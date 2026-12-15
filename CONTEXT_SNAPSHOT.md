# 区域交直流技术应用研判与电压等级序列规划工作台 — 上下文快照（V1.4 验收基线）

> **验收时间**：2026-12-16  
> **V1.4 独立工作区路径**：`C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench-v1.4`（Git 分支 `v1.4`，与 `dc-planning-workbench` `main` V1.3 隔离）  
> **当前版本**：**V1.4 全量自动化验收 + 真实浏览器端到端验收通过（后端 37/37 + 前端 Vitest 45/45 + `vue-tsc` + 零公网 CDN 构建校验 + PDF/JPG/道路骨架匹配/16 片区平滑外轮廓实测全通过）**  
> **隔离确认**：`dc-planning-workbench`（V1.3 `main`）、`DC-permeability-thermal-map`、`voltage-tools` 零修改。

---

## 一、V1.4 核心升级（在 V1.3 基础上）

1. **供电片区平滑外轮廓展示与分层视觉优化 (`whitebox_load.py` / `schemas.py` / `spatial.ts` / `MapWorkspace.vue`)**：
   - **计算与显示严格分离**：片区原始精确 `geometry` 及面积/负荷分摊/MST 保持零改动；对多洞或高顶点密度的控规聚类片区新增仅用于渲染的平滑外包轮廓 `display_geometry`（米制形态学闭运算封堵内部次干道空洞 + 邻区边界轻裁 + 抽稀圆角），配合前端 `smoothZoneOutline` 与确定性 `zIndex` 图层堆叠；
   - **`推荐方案图`**：片区呈柔和半透明填充（~19%）+ 圆润双层外框，下层保留极淡细线地块轮廓与清晰底图注记；
   - **`直流负荷热力图`**：片区外轮廓置顶于热力图层之上（`zIndex: 4` > `heat: 3`）、**无填充**、白底光晕 + 深藏青外边框并隐藏内部地块杂线，16 片区格局一目了然。
2. **点状直流负荷直供推荐栏目默认折叠 (`ConclusionPanel.vue` / `styles.css`)**：
   - 改为默认收起的 `<details class="point-details">`，折叠态标题栏直接呈现 `点状直流直供推荐 · N 处 · 年省 XX 万元/年`，点击展开看清单；地图直接点推荐点照常弹出地块白盒详情。
3. **栅格控规图纸（PDF / JPG / PNG）配准彻底重构 (`geo_transform.py` / `plan_parser.py` / `skeleton_match.py` / `app.py` / `PlanImport.vue` / `MapWorkspace.vue` / `spatial.ts`)**：
   - 彻底取消 `图心经度 / 图心纬度 / 比例尺 m/px / 顺时针旋转 / 实际图幅宽 / 实际图幅高` 6 项手工输入与旧 `两点精准对齐`；无比例尺 JPG 上传后自动按当前视野落位并停靠进入配准态；
   - **不论 PDF 还是 JPG/PNG**，均支持直接在地图上拖动平移、自由拉四角透视变形（按住 `Shift` 等比缩放）、拖动顶部手柄旋转与实时 12×12 网格变形渲染；
   - 提供三种互斥配准方式，**选择哪种仅显示对应操作按钮**：
     * **`4 控制点`**：8 自由度单应透视变换（`cv2.findHomography` + 前端 DLT 实时预览，纠拍屏/扫描梯形畸变，防共线与折叠反转，支持拖点微调并展示残差）；
     * **`6 控制点`**：薄板样条 TPS 局部弹性纠偏（`SciPy RBFInterpolator(kernel="thin_plate_spline", degree=1)` + 前端牛顿迭代反算与实时网格变形，控制点精确钉死且平滑无飞边）；
     * **`道路骨架匹配`**（`POST /api/ingest/plan/skeleton-match`）：人工粗拖大致落位后，后端提取控规与底图（优先天地图无注记矢量瓦片 `vec_w`，遵循天地图代理三铁律与 Key 脱敏；离线支持上传参考路网 GeoJSON）的「道路 + 水系岸线」双骨架，以截断欧氏距离变换 + 粗细寻优自动吸合，地图叠加青/橙双骨架与重合度评分并支持一键撤销。

---

## 二、V1.4 最终实测验收基线

- **后端全量测试**：`.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v` → **37 / 37 PASS**（含 5 项新增 V1.4 测试：4 点透视、6 点 TPS、离线道路骨架匹配、天地图 `vec` 瓦片脱敏 Mock、缺参考源 400 校验；横琴真实 PDF E2E 全部数值与 V1.3 零偏差）。
- **前端全量校验**：`npm.cmd run typecheck`（0 错）+ `npm.cmd run test`（**45 / 45 PASS**）+ `npm.cmd run build`（`check-dist.mjs` 零公网 CDN 外链）。
- **真实浏览器全流程验收（`http://127.0.0.1:8531/`）**：0 控制台报错、0 服务端报错；逐项验证空态首屏、横琴演示、`点状直流直供推荐` 默认折叠、无比例尺 JPG 自动落位与自由变换/旋转、4 控制点单应透视生效、6 控制点切态、参考路网 GeoJSON 骨架匹配与双骨架显隐/撤销、以及横琴真实 PDF 16 片区平滑外轮廓（推荐图与热力图均已实拍复验通过）。
