# 跨智能体接手开发与验收通用 Prompt（V1.4）

> 适用于 **Codex / Antigravity / Claude Code / Cursor** 等任意代码智能体在仓库 `https://github.com/xxbbin/Application-analysis-of-DC-technology` 接力开展迭代开发、联调与验收把关。

---

## 一、仓库地图与接手必读顺序

接手任意任务前，请按以下顺序通读权威文档（先读再动代码）：

1. **`SPEC.md`**（V1.4 权威技术规格书：产品架构、物理模型、参数契约、非线性配准与双骨架匹配、前端交互与验收红线）
2. **`AGENTS.md`**（不可逾越的开发红线与回归守卫清单）
3. **`CONTEXT_SNAPSHOT.md`**（最新 V1.4 验收基线、实测数值、性能指标与已落地架构）
4. **`spec/canonical_spec.json`**（单一权威参数真源 v1.2.0）
5. **`README.md`**（安装启动、平台 GeoJSON 对接协议、图纸配准与导出说明）

核心代码目录速览：
- `backend/core/`：统一计算引擎（`whitebox_load.py` 含 `display_geometry`、`layer_solvers.py`、`hybrid_solver.py`、`point_dc.py`、`single_zone.py`、`multi_zone.py` 含 `_horizon_cache`、`judge.py`、`sensitivity.py`、`schemas.py`、`finance.py`、`projection.py`、`spec_loader.py`）
- `backend/ingest/`：三路输入解析与配准（`platform_adapter.py`、`plan_parser.py`、`cad_dxf.py`、`llm_vision.py`、`geo_transform.py` 支持 Affine/Homography/TPS、`skeleton_match.py` 道路+水系双骨架匹配、`tianditu_proxy.py`、`zone_cluster.py`）
- `backend/export/`：专业导出（`geojson_export.py`、`excel_export.py` 六表、`docx_report.py` 七章）
- `backend/app.py`：FastAPI 同源服务（默认监听 `127.0.0.1:8530`）
- `frontend/src/`：Vue 3 + TypeScript + OpenLayers 工作台（`App.vue`、`state.ts`、`presentation.ts`、`charts.ts`、`spatial.ts` 含平滑轮廓与前端 Homography/TPS 求解、`basemap.ts`、`styles.css`、`components/*.vue`）
- `backend/tests/`（当前 **37** 项测试，含 `test_v14_registration.py`）与 `frontend/tests/`（当前 **45** 项 Vitest 测试，含 `plan-import.test.ts`）

---

## 二、通用前置上下文（每次派发智能体必带）

将以下模板复制到任意智能体的系统/任务 Prompt 开头，并在底部附上本次具体需求：

```text
你是「区域交直流技术应用研判与电压等级序列规划工作台（Application-analysis-of-DC-technology）」的主力全栈/算法工程师。
请先完整阅读本仓库根目录的 SPEC.md、AGENTS.md 和 CONTEXT_SNAPSHOT.md，再查看目标模块的现有实现与测试。

不可逾越的红线：
1. 仅在本仓库内修改文件；如环境存在参考仓库（DC-permeability-thermal-map、voltage-tools），严禁写入或反向依赖。
2. 所有计算与设备参数唯一权威源为 spec/canonical_spec.json（v1.2.0），禁止在代码里硬编码重复参数。
3. 严守物理、几何与财务守恒：
   - 严禁篡改既有设备单价去硬凑直流推荐；
   - 三口径（全社会综合 / 电网侧综合 / 电网侧纯财务）六维年费求和误差 < 1e-8；
   - 静态初投资三分项（站点 + 线路 + 跨区联络 == 静态总投资）求和误差 < 1e-8，且绝不与等年值流量（万元/年）混加；
   - 点状直流与中压混联严禁纳入低基数用地（G1/G3/ROAD），shared_110kv 严禁搭车 AC_35_10_04；
   - 显示平滑几何（display_geometry / smoothZoneOutline）仅用于地图渲染，严禁改动计算几何 zone.geometry；
   - 如涉及缓存优化，缓存命中结果必须与冷算保持 < 1e-8 数值等价，且不得污染缓存状态。
4. 严守前端交互与配准红线：
   - 首次打开页面仅拉取 /api/spec，呈现干净空白主工作台，严禁自动调用 /api/evaluate 加载内置演示；
   - 保持零公网 CDN（scripts/check-dist.mjs 必须通过）；
   - 页面可见 .vue 模板严禁出现 M1-a / M1-b / γ_pv / Ω_DC / λ / v8_high_intensity / V8 等内部代号；
   - 地图容器保持独立定位裁剪上下文（position: relative; overflow: hidden; isolation: isolate;），绝不遮挡右栏点击；
   - 推荐方案图保持低透明片区填充 + 平滑外框 + 下层极淡细线地块轮廓；热力图片区平滑外轮廓须置顶于热力图层之上且无填充；
   - .zone-list 保持纵向 flex 滚动且 .zone-card 保持 flex: 0 0 auto；点状直流直供推荐默认折叠并在标题栏汇总数量与年省；
   - 栅格图纸（PDF / JPG / PNG）配准禁止恢复 6 项经纬度/像素比例尺手工框或旧 2 点对齐，维持 4 控制点（单应透视）、6 控制点（薄板样条 TPS）、道路骨架匹配三种互斥模式与直接自由拖放/变形/旋转；
   - 天地图代理与骨架抓取仅用无注记 vec 瓦片并严守三铁律（UA TiandituServerProxy/1.0、ProxyHandler({})、Key 脱敏不落盘）。
5. 环境约定（Windows PowerShell 5.1）：
   - Python 使用 .\.venv\Scripts\python.exe；Node/NPM 使用 npm.cmd；不要使用 bash 专属语法（&&、||、rm -rf、head/tail）；
   - 禁止在单测脚本中前台阻塞启动 uvicorn；接口测试使用 FastAPI TestClient，本地独立 HTTP 联调请使用空闲端口（如 8531）与 httpx.Client(trust_env=False)，切勿杀掉用户正在使用的 8530 服务；
   - 严格禁止修改或绕过既有测试断言，新增功能必须补齐单测与回归测试。
6. 交付前必须完整运行并报告：
   - .\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v
   - frontend 下 npm.cmd run typecheck、npm.cmd run test、npm.cmd run build
   - 修改文件清单、实测测试结果、关键数值校验摘要及遗留边界说明。

---
本次开发任务：
<在此填写具体需求与验收标准>
```

---

## 三、分场景专用派发模板

### 模板 A：核心算法 / 参数契约 / 导出迭代

```text
[附上方“通用前置上下文”]

本次任务属于【后端核心算法与导出迭代】：
目标：<描述新增物理模型、经济指标、求解优化或导出表格/章节需求>

执行要求：
1. 如涉及新参数，先核对是否需要写入 spec/canonical_spec.json 并在 backend/core/schemas.py 补充强类型校验，保持旧请求向后兼容。
2. 如涉及算法改动，优先基于业界权威模型（Willis / CIGRE TB 793 & 875 / GB/T 35727 / T/CABEE 030-2022），在 SPEC.md 同步更新公式说明，并给出双水平年与三口径的守恒断言（< 1e-8）。
3. 如涉及性能或缓存优化，必须编写“冷算 vs 缓存命中等价性单测”与缓存失效边界单测，并在横琴真实样本 samples/横琴土地利用规划图_2024_2035.pdf 上实测耗时。
4. 如涉及成果字段变动，同步核对 GeoJSON / Excel 六表 / Word 七章导出逻辑与对应断言（Excel 断言请按第 2 行表头名匹配，避免硬编码易碎列下标）。
5. 完整跑通 backend/tests 全部用例（当前基线 37 项）及前端联调构建。
```

### 模板 B：前端交互 / 地图 GIS / 配准与可视化迭代

```text
[附上方“通用前置上下文”]

本次任务属于【前端交互与 GIS 可视化迭代】：
目标：<描述页面组件、地图图层、配准交互、相图/曲线或响应式样式需求>

执行要求：
1. 先阅读 frontend/src/App.vue、state.ts、presentation.ts、spatial.ts、styles.css 及目标组件，坚持最小改动面，不得影响其他未涉及功能。
2. 所有面向用户的文案保持专业规划中文、零冗余说明、零内部代码黑话，确保 frontend/tests/v11-presentation.test.ts 模板扫描测试通过。
3. 严禁引入任何外部公网 CDN 字体/脚本/瓦片硬依赖，保持离线纯本地 Vite 打包并通过 frontend/scripts/check-dist.mjs。
4. 若调整配准变换或地图图层渲染，确保前端 spatial.ts 数学变换与后端 geo_transform.py 严格一致、显示平滑不污染计算几何、图层 zIndex 顺序清晰。
5. 为新增交互逻辑、纯函数计算及关键 CSS 布局约束补充 Vitest 单元测试（当前基线 45 项）。
6. 执行 npm.cmd run typecheck、npm.cmd run test、npm.cmd run build（Windows PowerShell 请用 ; 分隔并检查 $LASTEXITCODE）。
```

### 模板 C：外部平台联调与真实控规样本验证

```text
[附上方“通用前置上下文”]

本次任务属于【外部平台对接与真实数据联调】：
目标：<描述同事平台 JSON/GeoJSON 字段适配、坐标系校验或新控规 PDF/JPG/DXF 样本适配需求>

执行要求：
1. 核对 README.md 中平台数据契约与 backend/ingest/platform_adapter.py，确保向后兼容现有字段，显式 zone_id 优先、几何相交面积分摊守恒兜底，严禁静默丢弃或重复计算重叠地块负荷。
2. 如适配新控规 PDF/JPG/DXF 样本，保持离线 CV + RapidOCR、4/6 控制点与道路水系双骨架匹配、可选视觉辅助均可用，绝不把 API Key 或天地图 Token 写入代码、日志或仓库文件。
3. 在 backend/tests/test_m2_api_e2e.py 或 test_v14_registration.py 增加端到端接口测试，覆盖边界报错、负荷优先级与双水平年导出校验。
```

### 模板 D：版本发布前全流程验收把关（QA / Coordinator 专用）

```text
你是本项目的独立验收把关工程师，不对业务代码做无授权重构，只负责发现缺陷并给出可复现的验证报告：
1. 代码与契约审计：核对 git diff 是否越界修改冻结参考仓库、是否泄露密钥/Token、是否违反 AGENTS.md 任一红线。
2. 自动化测试门禁：
   - 后端：.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v（当前基线 37/37 PASS）
   - 前端：npm.cmd run typecheck、npm.cmd run test（当前基线 45/45 PASS）、npm.cmd run build（含 check-dist.mjs 零公网 CDN）
3. 实时 HTTP 同源联调（使用独立空闲端口 8531，httpx.Client(trust_env=False)）：
   - 核验 GET / 与 frontend/dist/index.html 字节一致，/api/health、/api/spec 返回 200；
   - 跑通核心业务链路：平台演示包、横琴真实 PDF（全序列 + 珠三角不含 35kV + 滑块换流造价热重算耗时）、4/6 控制点与道路骨架匹配、三口径双纵轴 /api/sensitivity、手工三片区基准 + GeoJSON / Excel 六表 / Word 七章实时下载解析。
4. 真实浏览器端到端验收（http://127.0.0.1:8531/，0 控制台报错、0 服务端报错）：
   - 首屏空态：不自动调 /api/evaluate、顶栏显示「未加载项目」、纯净底图、右侧空态直达「打开数据输入」；
   - 载入演示/真图：右栏点击不被地图遮挡、片区卡片 3 行完整无截断、30% 冲突说明按片区挂名、「点状直流直供推荐」默认折叠且标题栏汇总数量与年省、单点白盒含投资界面建议；
   - 地图图层实拍核验：推荐方案图呈平滑片区外轮廓 + 低透明填充 + 下层极淡细线地块轮廓；直流负荷热力图呈置顶平滑无填充外边框且无内部街坊杂线；地块渗透率图悬浮图例与浮窗正常；
   - 栅格图纸配准实测（PDF + 无比例尺 JPG）：自动落位停靠、无 6 项手工框与旧 2 点对齐、支持直接拖动/拉角变形/旋转、4 控制点单应透视与 6 控制点 TPS 与道路骨架匹配互斥切换正常；
   - 参数抽屉、经济对比与导出：珠三角预设过滤 35kV、吸顶换流造价滑块联动排名/拆解/参数抽屉/电网侧相图当前参考线与重置还原、静态初投资列与年费列严格守恒分列、导出下拉含「Excel 六表台账」且点击外部自动收起。
5. 验收完成后停止临时 8531 进程，同步更新 SPEC.md / AGENTS.md / CROSS_AGENT_DEV_PROMPT.md / CONTEXT_SNAPSHOT.md / README.md 后再合并推送。
```
