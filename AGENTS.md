# AGENTS.md — 区域交直流技术应用研判与电压等级序列规划工作台

本仓库严格遵循 [SPEC.md](./SPEC.md) 作为唯一架构与数学权威规范。所有开发智能体（含 Codex）在本工作区执行任务时必须遵守以下硬性准则：

1. **严禁越界修改冻结参考仓库**：
   - 只读参考目录：`C:\Users\Administrator\.gemini\antigravity\scratch\DC-permeability-thermal-map` 与 `C:\Users\Administrator\.gemini\antigravity\scratch\voltage-tools`（如需对照具体常量、识图算法或样式细节，只读参考，严禁写入或修改这两个目录中的任何文件）。
   - 所有新增与修改仅限于当前工作区 `C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench`。
2. **单一参数真源**：
   - 所有用地五分项权重、渗透系数、负荷密度预设、导线库、设备参数、混联 VSC 参数与光储效率参数统一维护在 `spec/canonical_spec.json`。严禁在业务逻辑中散落硬编码副本。
3. **数学与物理守恒不可妥协**：
   - `HYBRID_AC_DC` 的 M1-a 模式（10kV 母线侧挂接模块化 VSC）必须将直流折算至 10kV 侧的功率计入 110/10kV 交流主变定容与损耗计算；
   - 低基数高占比用地（`G1/G3/ROAD`）绝不允许进入 M1 中压直流极核；
   - MST 直流干线必须按多边形真实边缘净距计算（连片为 0，单极核小面积补足到片区近似变电站中心的专线距离）；
   - 存量改造费必须按电压制式与实际直流改造容量区分；
   - 光储自消纳参数 $\gamma_{\text{pv}}$ 只算电量变换链效率差（全社会口径加逆变器投资差），绝不虚减峰荷主变/换流器容量，绝不污染荷侧分母 $\lambda_{dc}$；
   - 全社会综合 / 电网侧综合 / 电网侧纯财务三口径分项之和必须与总年费用严格守恒。
4. **天地图实测三大铁律（严禁违背）**：
   - 后端请求天地图严禁伪造浏览器 `Mozilla/5.0` UA，必须使用非浏览器服务端 UA（如 `TiandituServerProxy/1.0`）；浏览器直连模式不得设置 `crossOrigin: 'anonymous'`；
   - 后端请求国内天地图必须使用 `urllib.request.build_opener(ProxyHandler({}))` 绕过系统代理；
   - 行政区划必须使用 `https://api.tianditu.gov.cn/v2/administrative`（`keyword`, `childLevel=0`, `extensions=true`）并兼容 WKT 多边形。
5. **零公网 CDN 与 Windows 兼容**：
   - 前端构建产物不得包含任何公网 CDN URL（`unpkg`、`jsdelivr`、`cdnjs`、`fonts.googleapis` 等）；
   - Python 环境优先使用本工作区 `.venv\Scripts\python.exe`；PowerShell 环境下使用 `npm.cmd`。
6. **真测试、真数据、零敷衍**：
   - 严禁用假数据、硬编码结果或跳过断言来让测试通过；每个里程碑完成后必须实际运行全部单元测试与集成测试并报告真实结果。
