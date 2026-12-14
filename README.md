# 区域交直流技术应用研判与电压等级序列规划工作台

工作台用于控制性详细规划开展配电技术研判和全寿命周期经济比选。它将地块直流负荷、片区网格、跨区联络和电压等级方案放在同一张地图与同一套计算账本中，对比近期（2026–2030）与远期（2030–2035）的实施路径。

FastAPI 提供计算、图纸解析、导出和同源静态托管。Vue 3、TypeScript、Vite 和 OpenLayers 在本地打包。计算规范见 [SPEC.md](SPEC.md)，权威参数见 [spec/canonical_spec.json](spec/canonical_spec.json)。首次打开工作台呈空白待导入状态，可在「数据输入」中按需载入内置横琴演示（负荷与布置为模拟输入）或三片区基准算例，真实横琴控规样本见 [samples](samples/)。

## 安装与启动

使用 Python 3.11+，以及 Node.js 20.19+（20.x）或 22.12+。在项目根目录执行相应平台的命令。

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location frontend
npm.cmd install
npm.cmd run build
Set-Location ..
.\启动交直流规划工作台_Win.bat
```

**macOS**

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
cd frontend
npm install
npm run build
cd ..
chmod +x ./启动交直流规划工作台_Mac.command
./启动交直流规划工作台_Mac.command
```

环境准备完成后双击相应的启动文件即可。两个脚本优先使用项目内的虚拟环境，检查构建产物与 8530 端口，启动 `backend.app:app`，待 `/api/health` 健康检查通过后打开浏览器。服务仅监听 `http://127.0.0.1:8530/`，可在启动窗口按 Ctrl+C 停止。

手动启动时可执行 `.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8530`。前端开发时另在 `frontend` 运行 `npm.cmd run dev`，Vite 将 `/api` 请求转给 8530 端口。

## 三步工作流

1. **数据输入**。首次进入默认展示空白工作台（不自动加载内置算例）。点击顶部「数据输入」或右侧空态按钮，集中提供「平台数据」「上传控规图」「手工片区表」，也可按需一键载入横琴演示或三片区基准算例。
2. **研判视角**。顶栏切换近期或远期、全社会或电网投资口径。地图默认显示「推荐方案图」，可切换「直流负荷热力图」和「地块渗透率图」。右栏依次提供「研判结论」「经济对比」「计算明细」。在「经济对比」可切换至电网侧纯财务口径、拖动顶部吸顶「换流造价系数」滑块实时联动全域排名与六维年费/静态初投资对照，并将「交流主网 + 点状直流直供」纳入全域方案同台排名。底图与高级参数（含候选电压序列勾选及「珠三角城网（不含 35kV）」预设）分别在「底图定位」和「参数设置」中调整。
3. **导出成果**。导出双水平年 GeoJSON、Excel 六表台账、Word 七章选型计算书或当前地图 PNG。经济附件按当前评估口径生成。

### 平台数据

上传或粘贴 UTF-8 GeoJSON / JSON。也可点击「加载横琴演示」，从 `GET /api/spec` 取 `platform_demo`，经 `POST /api/ingest/platform` 校验，再提交返回的 `planning_request` 给 `POST /api/evaluate`。预览会给出覆盖率、地块数和未归属或待核对提示。下面是两地块、一个网格的最小对接示例。

```json
{
  "crs": "EPSG:4490",
  "config": { "project_name": "平台对接示例" },
  "parcels": [
    {
      "id": "P01", "land_code": "B2", "zone_id": "Z01", "total_load_kw": 6200,
      "geometry": { "type": "Polygon", "coordinates": [
        [[113.500,22.100],[113.503,22.100],[113.503,22.102],[113.500,22.102],[113.500,22.100]]
      ] }
    },
    {
      "id": "P02", "land_code": "R2", "load_density_mw_km2": 18,
      "geometry": { "type": "Polygon", "coordinates": [
        [[113.503,22.100],[113.505,22.100],[113.505,22.102],[113.503,22.102],[113.503,22.100]]
      ] }
    }
  ],
  "grids": [
    {
      "zone_id": "Z01", "zone_name": "核心片区", "laying_mode": "cable", "planning_nature": "new",
      "geometry": { "type": "Polygon", "coordinates": [
        [[113.499,22.099],[113.506,22.099],[113.506,22.103],[113.499,22.103],[113.499,22.099]]
      ] }
    }
  ]
}
```

| 字段 | 要求与含义 |
| --- | --- |
| `crs` / `epsg` | EPSG:4490 或 EPSG:4326，经度在前。坐标环闭合，支持 Polygon / MultiPolygon 与孔洞。 |
| `parcels` | 必需，可用对象数组或 FeatureCollection。`id` 唯一，`land_code` 必填，`land_name` 可选。也支持顶层 FeatureCollection，以 `feature_kind: "grid"` 或 `"zone"` 标识网格。 |
| `grids` / `zones` | 二选一，可选。网格通过 `zone_id` 或 Feature ID 标识，`zone_name` 用于显示。无几何时可填 `area_km2` 或 `area_m2`。 |
| `parcels[].zone_id` | 可选，显式指定网格优先。省略时按几何相交面积分摊；未覆盖部分单列，重叠分摊触发校验。 |
| `parcels[].area_m2` | 可选，地块面积。省略时由几何计算。 |
| `custom_total_load_kw` / `total_load_kw` | 可选，人工总负荷优先于平台总负荷。 |
| `load_density_mw_km2` | 可选，也接受 `load_density_kw_m2` 或 `load_density_w_m2`。未提供负荷或密度时应用规范用地库。 |
| `custom_dc_penetration` / `mix_components` | 可选，渗透率用 0–1 或 `{"near":0.2,"far":0.6}`；混合用地可传 `[{ "code": "R2", "share": 0.6 }, { "code": "B2", "share": 0.4 }]`。 |
| 网格参数 | 可选，支持 `planning_nature`、`coincidence_factor`、`gamma_pv`、`land_cost_factor`、`laying_mode`、`cable_ratio` 与 `reliability_level`。 |
| `config` | 可选的全局 `PlanningRequest` 参数，支持项目名、情景、密度预设、同时率、经济参数等。 |

JSON 也可直接 POST 到预览接口，文件使用表单字段 `file`。完整请求结构可在同源的 `/docs` 查看。

### 控规图纸、手工片区与底图

- **自主上传图纸**支持 PDF 首页、JPG、PNG 和 DXF，最大 64 MiB。栅格预检显示缩略图、比例尺与图例统计，可设置图心经纬度、图幅或米/像素、旋转角与透明度，点击「配准预览」可将图纸表单停靠在地图左侧。修改参数时可实时查看叠加效果。四角按左上、右上、右下、左下逐行录入。可覆写图例编码或补录颜色规则。DXF 按闭合地块分析，支持核对 CAD 锚点或指定 EPSG。当前 CAD 坐标识别范围由 API 错误说明与 SPEC 定义。
- **可选视觉辅助**通过 OpenAI 兼容服务帮助识别未分类图例，可先测试连通性。密钥保存在当前浏览器的 localStorage 中，显式调用时由同源后端转发给配置的模型服务。清空密钥字段即可删除本地记录。模型失败时仍可使用离线识图或人工定类。
- **手工片区**支持增删片区、录入近远期峰荷与直流渗透率、设置面积、地价系数、敷设、可靠性、建设性质及跨区联络。峰荷填已考虑同时性的值。「加载三片区基准算例」直接读取规范中的基准数据并评估。纯数值片区的地图提供「查看经济对比」入口。中压混联分供计算需要地块空间数据。
- **底图与地图**默认使用离线 CGCS2000 格网，可切换天地图代理、直连或内网 XYZ/WMS/WMTS。天地图检测与地名/行政区检索走同源代理。可在地块图检查五分项并覆写，圈选按相交面积分摊地块总负荷及直流负荷。热力采样在地块内部生成点阵，点权重之和等于源地块直流负荷。跨源瓦片须允许浏览器读取其画布像素才能随地图导出 PNG，离线与同源代理可直接导出地图。

## 研判与工程审计

片区按照 T0 纯交流、T1 低压直柔、T2 中压混联分供、T3 全直流呈现。相对年费用优势在 ±5% 内以灰区标记，经验 30% 门槛与实际研判冲突时给出归因。可在任一水平年查看片区决策，也可在「研判结论」展开近远期演进对照。

全社会综合口径包含全链条年费用、可靠性及用户接口和光储差异。电网侧综合口径计入电网成本与可靠性，电网侧纯财务以电网投资和运营成本计量。方案排名支持全域统一、分区差异化及「交流主网 + 点状直流直供」组合方案，可在「经济对比」选择全域方案查看六维年费，并在「计算明细」检查分层配置、约束与公式。灵敏度相图在全社会口径显示「负荷密度 × 直流渗透率」，在电网侧口径自动切为「负荷密度 × 换流造价系数（0.3–1.2）」，点击色块可联动更新下方负荷密度曲线，也可放大审阅。平价降幅按当前换流系数与后端反算值计算。显示「—」时，当前反算区间内没有可用的平价值。

**点级研判**在上级 10kV 交流网一致的条件下，比较常规交流台区和 10kV/±375V 单级整流直供。地图与清单按当前口径标出推荐地块，清单按节余降序显示。可从地图或清单打开地块白盒，查看五分项、三口径年费、平价换流系数、投资界面建议，并对原始地块覆写负荷与直流占比。当存在推荐单点时，「交流主网 + 点状直流直供」同步并入全域方案经济比选排名并核算守恒的六维年费。

**面级研判**比较四档片区应用方案。地图标出可行中压混联方案的直流分供核心区、按真实端点绘制的最小生成树干线、接入专线与换流站位置。交流通道覆盖全片区，直流通道供应核心区的纯直流负荷。站内合建与独立换流两种方式均展示 110kV 侧交流、直流和合计受电功率。光储自消纳的经济收益按变换链差异核算，峰荷与装机按实际负荷及物理约束定容。

## 导出内容

- **GeoJSON**包含双水平年片区和地块、混联分供走廊、点状直流直供成果。
- **Excel 六表**依次为参数与口径说明、双水平年网格研判汇总、混联分供与功率守恒、地块白盒明细、点状直流直供推荐、全域经济比选总表。
- **Word 七章**依次为研判结论与演进建议、片区输入与负荷溯源、三口径经济比选与六维年费、中压混联分供与干线、分层配置与约束及公式审计、跨片区联络与多标准费用、点状直流直供示范节点。

## 自动化验收

在项目根目录使用 PowerShell 执行以下命令。macOS 使用 `./.venv/bin/python` 和 `npm`。

```powershell
Set-Location frontend
npm.cmd run typecheck
npm.cmd run test
npm.cmd run build
Set-Location ..
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v
```

前端构建内置 `frontend/scripts/check-dist.mjs`，校验 HTML 引用的本地 JS/CSS 产物与零公网 CDN 外链。服务启动后检查同源 `/`、`/api/health`、`/api/spec` 均返回 HTTP 200，再从工作台加载横琴演示与三片区基准算例。真实 PDF 验收使用 [横琴土地利用规划图](samples/横琴土地利用规划图_2024_2035.pdf)。
