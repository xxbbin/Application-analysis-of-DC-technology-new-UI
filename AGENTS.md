# AGENTS.md — 区域交直流技术应用研判与电压等级序列规划工作台（V1.3）

本仓库严格遵循 [SPEC.md](./SPEC.md)（V1.3）作为唯一架构、物理与交互权威规范。所有开发智能体（Antigravity / Codex / Claude Code / Cursor 等）在本仓库开发与验收时必须遵守以下红线：

1. **仓库边界与隔离红线**：
   - 所有改动仅限于本仓库内；如本地同时存在只读参考仓库 `DC-permeability-thermal-map` 与 `voltage-tools`，严禁写入或修改其中任何文件，严禁反向依赖。
2. **单一参数真源**：
   - 所有用地白盒参数、导线与序列设备库、`point_dc_defaults`、`hybrid_vsc_defaults`、`pv_dc_defaults` 与经济默认参数统一维护在 `spec/canonical_spec.json`（v1.2.0），禁止在业务代码里硬编码第二套参数表。
3. **物理守恒、缓存等价性与公允造价红线**：
   - 严禁篡改设备基准单价硬凑推荐结论；
   - 点状直流直供（`10kV/±375V`）须在上级 10kV 交流网一致的前提下与 `10/0.4kV` 交流台区公允比选，低基数 `G1/G3/ROAD` 严禁进入推荐；
   - 片区中压混联（`HYBRID_AC_DC`）坚持双母线纯直流分流（$P_{\text{ac,sub}} + P_{\text{dc,sub}} = P_{\text{zone}}$）、110kV 站内合建两级直降（`shared_110kv` 严禁搭车 `AC_35_10_04`，严格审计 $P_{\text{110,total}} = P_{\text{ac,110}} + P_{\text{dc,110}}$）、局域仅计比例备品运维；
   - 三口径六维年费守恒与静态初投资三分项守恒（`站点 + 线路 + 跨区联络 == 静态总投资`）误差均须 `< 1e-8`；年费流量（`万元/年`）与静态初投资存量（`万元`）严禁混加；
   - 非造价参数 LRU 缓存（`_horizon_cache`）命中结果必须与冷算保持 `< 1e-8` 数值等价，严禁泄露或污染缓存对象。
4. **前端极简工作台、空态首屏与去黑话红线**：
   - 首次打开工作台仅拉取 `/api/spec`，直接进入干净主工作台，**严禁自动调用 `/api/evaluate` 加载演示算例**（演示与基准算例保留在 `① 数据输入` 按需加载）；
   - 严格维持顶部三步流 + 右侧滑参数抽屉（含候选电压序列勾选与珠三角不含 35kV 预设）+ 左侧 3 图层地图（独立裁剪上下文，绝不遮挡右栏）+ 右侧 3 Tab（`研判结论` / `经济对比` 含吸顶换流造价滑块与双列年费/初投资对照 / `计算明细`）；
   - `.zone-list` 必须使用纵向 `flex` 滚动且 `.zone-card` 设 `flex: 0 0 auto`，防止卡片行高被压扁截断；
   - 页面可见 `.vue` 模板禁止裸露 `M1-a`、`M1-b`、`γ_pv`、`v8_high_intensity`、`gb50293_ev_adjusted`、`gb50293_raw`、`shared_110kv`、`dedicated_110kv`、`Ω_DC`、`Ω_AC`、`λ`、`V8` 等内部代号。
5. **天地图实测三铁律与零公网 CDN**：
   - 服务端 UA `TiandituServerProxy/1.0`（禁 `Mozilla/5.0`）、`ProxyHandler({})` 绕过系统代理、`/v2/administrative` 兼容 WKT、Key 全程脱敏不落盘；前端产物零公网 CDN 外链（`check-dist.mjs` 必须通过）。
6. **真测试、真数据、零敷衍**：
   - 每次改动后必须在 `.venv` 与 `npm.cmd` 下跑通全量后端单测（`unittest`）、前端 `typecheck` + `test` + `build`，并在修改交互时通过真实浏览器完成端到端验收。
