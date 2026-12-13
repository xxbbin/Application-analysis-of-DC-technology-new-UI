# 区域交直流技术应用研判与电压等级序列规划工作台 — 上下文快照（Init V0.0）

> **建立时间**：2026-12-14  
> **工作区路径**：`C:\Users\Administrator\.gemini\antigravity\scratch\dc-planning-workbench`  
> **当前状态**：已完成权威规格 `SPEC.md`、跨智能体指令 `AGENTS.md` / `CROSS_AGENT_DEV_PROMPT.md` 与只读基准资产准备，进入 Codex 调度开发阶段（M1 → M2 → M3）。

## 基准只读资产（已自包含复制）
- 白盒参数方法说明：`docs/典型控规用地直流渗透率反推方法及推荐参数说明.docx`
- 63 项控规用地基准图例：`docs/reference_legend.jpg`
- 横琴端到端实测 PDF：`samples/横琴土地利用规划图_2024_2035.pdf`
- 白盒黄金回归参数夹具：`fixtures/word-parameters.json`

## 里程碑进度
- [x] M0：工作区初始化、SPEC 定稿、跨智能体 Prompt 与只读基准夹具就位
- [ ] M1：权威参数契约 + Python 统一计算核心（含 M1 混联分供、三口径、光储自消纳、双水平年）
- [ ] M2：双入口解析 + FastAPI 服务 + GeoJSON/Excel/Word 导出
- [ ] M3：Vue 3 + OpenLayers 4 视图前端工作台 + 一键启动脚本 + 全链路实算验收
