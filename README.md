# 区域交直流技术应用研判与电压等级序列规划工作台

工作台用于控制性详细规划开展配电技术研判和全寿命周期经济比选。它将地块直流负荷、片区网格、跨区联络和电压等级方案放在同一张地图与同一套计算账本中，对比近期（2026–2030）与远期（2030–2035）的实施路径。

FastAPI 提供计算、图纸解析、导出和同源静态托管。Vue 3、TypeScript、Vite 和 OpenLayers 在本地打包。计算规范见 [SPEC.md](SPEC.md)，权威参数见 [spec/canonical_spec.json](spec/canonical_spec.json)。工作台启动时载入横琴演示，演示负荷和工程布置为模拟输入，真实横琴控规样本见 [samples](samples/)。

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

## 入口 A · 同事平台成果

上传或粘贴 UTF-8 GeoJSON / JSON。也可点击「横琴演示」，从 `GET /api/spec` 取 `platform_demo`，经 `POST /api/ingest/platform` 校验，再提交返回的 `planning_request` 给 `POST /api/evaluate`。预览会给出覆盖率、地块数和未归属或待核对提示。下面是两地块、一个网格的最小对接示例。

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

## 入口 B · 控规图纸与手工片区

- **自主上传图纸**支持 PDF 首页、JPG、PNG 和 DXF，最大 64 MiB。栅格预检显示缩略图、比例尺与图例统计，可设置图心经纬度、图幅或米/像素、旋转角与透明度，在地图上预览配准。四角按左上、右上、右下、左下逐行录入。可覆写图例编码或补录颜色规则。DXF 按闭合地块分析，支持核对 CAD 锚点或指定 EPSG。当前 CAD 坐标识别范围由 API 错误说明与 SPEC 定义。
- **可选视觉辅助**通过 OpenAI 兼容服务帮助识别未分类图例，可先测试连通性。密钥保存在当前浏览器的 localStorage 中，显式调用时由同源后端转发给配置的模型服务。清空密钥字段即可删除本地记录。模型失败时仍可使用离线识图或人工定类。
- **手工片区**支持增删片区、录入近远期峰荷与直流渗透率、设置面积、地价系数、敷设、可靠性、建设性质及跨区联络。峰荷填已考虑同时性的值。「三片区基准算例」直接读取规范中的 V8 基准并评估。纯数值输入自动打开相图，M1 实际分供拆解需要地块空间数据。
- **底图与地图**默认使用离线 CGCS2000 格网，可切换天地图代理、直连或内网 XYZ/WMS/WMTS。天地图检测与地名/行政区检索走同源代理。可在地块图检查五分项并覆写，圈选按相交面积分摊地块总负荷及直流负荷。热力采样在地块内部生成点阵，点权重之和等于源地块直流负荷。跨源瓦片须允许浏览器读取其画布像素才能随地图导出 PNG，离线与同源代理可直接导出地图。

## 研判与工程审计

片区按照 T0 纯交流、T1 低压直柔、T2 中压混联分供、T3 全直流呈现。相对年费用优势在 ±5% 内以灰区标记，经验 30% 门槛与实际研判冲突时给出归因。可在任一水平年查看片区决策，也可并排查看近远期演进建议。

全社会综合口径包含全链条年费用、可靠性及用户接口和光储差异。电网侧综合口径计入电网成本与可靠性，电网侧纯财务以电网投资和运营成本计量。方案排名支持全域统一与分区差异化，同一方案可展开六维年费、分层配置、约束校核与公式。平价降幅按当前换流系数与后端反算值计算。显示「—」时，当前反算区间内没有可用的平价值。

M1 从合格地块中择优划分直流极核。地图用多边形边缘净距对应的真实端点绘制 MST 与站址接入专线。M1-a 的 110/10kV 交流主变按 `P_ac_10kv + P_dc_10kv = P_station_total` 定容，M1-b 由高压侧独立换流接入直流子网。光储自消纳 `γ_pv` 通过变换链差异影响年费用，峰荷和装机按负荷及物理约束定容。成果菜单支持 GeoJSON、Excel、Word 与当前地图 PNG。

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
