"""双水平年工程台账。"""
from collections import defaultdict
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.core.schemas import HYBRID, LOAD_ITEMS, PERSPECTIVES, EvaluationResult, PlanningRequest
from backend.core.spec_loader import default_spec
from .geojson_export import HYBRID_MODE_NAMES, HORIZONS, HORIZON_NAMES, PERSPECTIVE_NAMES, parcel_allocations, selected_zone

SHEET_NAMES = ("参数与口径说明", "双水平年网格研判汇总", "混联分供与功率守恒", "地块白盒明细",
               "点状直流直供推荐", "全域经济比选总表")
DIMENSIONS = ("站建", "线建", "运维", "网损及可靠性", "接口及联络等调整", "多标准")
SOURCE_NAMES = {"manual": "人工总负荷", "platform_load": "平台总负荷", "platform_density": "平台负荷密度",
                "catalog_density": "目录负荷密度", "excluded": "不计入负荷", "zone_mean": "片区负荷密度占位"}
LEDGER_NOTES = {
    PERSPECTIVES[0]: "计站建、线建、运维、网损、停电损失、用户接口、存量改造、跨区联络、多标准增量，扣光储节余。",
    PERSPECTIVES[1]: "计电网投资、运维、网损、停电损失、存量改造、跨区联络及多标准增量。用户接口与业主光储收益单列。",
    PERSPECTIVES[2]: "在电网侧综合口径基础上扣除停电损失，仅计电网直接财务成本。",
}

NAVY = "183347"
TEAL = "106963"
LIGHT = "EAF1F5"
NUMBER = "#,##0.000;[Red](#,##0.000);0.000"
PERCENT = "0.00%;[Red](0.00%);0.00%"
COORDINATE = "0.000000"


def _sheet(book, name, headers, rows, *, freeze="C3"):
    sheet = book.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    sheet["A1"] = name
    sheet["A1"].font = Font(name="微软雅黑", size=14, bold=True, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor=NAVY)
    sheet["A1"].alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 30
    sheet.append(headers)
    sheet.row_dimensions[2].height = 33
    for cell in sheet[2]:
        cell.fill = PatternFill("solid", fgColor=TEAL)
        cell.font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for index, row in enumerate(rows, 3):
        sheet.append(row)
        multiline = False
        for cell in sheet[index]:
            cell.font = Font(name="微软雅黑", size=10, color=NAVY)
            if index % 2:
                cell.fill = PatternFill("solid", fgColor=LIGHT)
            if isinstance(cell.value, str):
                cell.data_type = "s"  # 外部片区名和地块名始终是文本。
                wrap = len(cell.value) >= 22
                cell.alignment = Alignment(wrap_text=wrap, vertical="top")
                multiline |= wrap
            elif isinstance(cell.value, float):
                header = headers[cell.column - 1]
                if header in ("中心经度", "中心纬度"):
                    cell.number_format = COORDINATE
                else:
                    cell.number_format = PERCENT if header.endswith("（%）") else NUMBER
        if multiline:
            sheet.row_dimensions[index].height = 38
    for index, title in enumerate(headers, 1):
        width = 19
        if any(key in title for key in ("说明", "归因", "地块清单", "五分项")):
            width = 42
        elif index == 1:
            width = 28
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.auto_filter.ref = f"A2:{get_column_letter(len(headers))}{sheet.max_row}"
    sheet.freeze_panes = freeze
    sheet.print_title_rows = "1:2"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    return sheet


def _params(result, request):
    kb = default_spec()
    rules = kb.decision_defaults
    scale = kb.cost_scale(request)
    return [
        ("项目名称", result.project_name, "控规地块白盒与电压等级序列比选"),
        ("主评估口径", PERSPECTIVE_NAMES[result.perspective], "网格及区域推荐均同时保存三套口径"),
        ("水平年", "近期 2026–2030 / 远期 2030–2035", "分阶段进行相同口径的工程比选"),
        ("情景", request.scenario, f"白盒系数 {kb.whitebox_defaults.scenario_factors[request.scenario]:g}"),
        ("负荷密度预设", request.density_preset, "人工总负荷 → 平台总负荷 → 平台密度 → 目录密度"),
        ("集中供冷", "联动" if request.district_cooling else "关闭", "同网格转计最近的 U14 能源站"),
        ("光储自消纳 γ_pv", request.gamma_pv, "仅折算电量变换链效率与全社会口径设备差；片区可覆写"),
        ("默认负荷同时率", request.coincidence_factor, "片区可覆写。总负荷和直流负荷按相同系数折算"),
        ("换流造价系数", scale, "1.0 为基准造价"),
        ("折现率", kb.discount(request), "全寿命等年值"),
        *((name, "万元/年", LEDGER_NOTES[p]) for p, name in PERSPECTIVE_NAMES.items()),
        ("平价换流造价", "平价系数及相对基准降幅 1 − 平价系数",
         f"反算区间 {rules.breakeven_min_scale:g}–{rules.breakeven_max_scale:g}，空值表示无可报告平价点；"
         "负降幅表示允许溢价。开关及当前造价系数见本表。"),
        ("平价反算", "开启" if request.include_breakeven else "关闭", "按网格和口径分别计算"),
        ("30% 经验门槛", f"{rules.experience_threshold:.0%}",
         f"灰区为直流年费节余率在 ±{rules.gray_zone_fraction:.0%} 以内，经验线冲突由模型输出归因"),
        ("混联入核口径", PERSPECTIVE_NAMES[result.perspective], "入核标志来自本口径下最优可行混联候选"),
        ("地块负荷口径", "地块分摊后、同时率之前", "网格总负荷应用同时率；未覆盖部分在白盒明细中单列"),
    ]


def _zone_rows(result, request):
    for zid in dict.fromkeys((*result.near.zones, *result.far.zones)):
        seed = result.near.zones.get(zid) or result.far.zones[zid]
        row = [zid, seed.zone.zone_name]
        for horizon in HORIZONS:
            z = getattr(result, horizon).zones.get(zid)
            if not z:
                row.extend([None] * len(ZONE_FIELDS))
                continue
            zone = z.zone
            row.extend((zone.area_km2, zone.peak_load_mw, zone.load_density_mw_per_km2, zone.dc_penetration,
                        zone.coincidence_factor or request.coincidence_factor,
                        request.gamma_pv if zone.gamma_pv is None else zone.gamma_pv))
            for perspective in PERSPECTIVES:
                d = z.decisions[perspective]
                winner = selected_zone(z, perspective)
                parity = z.breakeven_dc_cost_scale.get(perspective)
                row.extend((d.tier, d.is_gray_zone, d.best_sequence_id,
                            getattr(winner.costs, perspective) if winner and winner.costs else None,
                            parity, 1 - parity if parity is not None else None,
                            "；".join(reason.message for reason in d.reasons) or "无"))
        yield row


ZONE_FIELDS = (
    "面积 km²", "峰荷 MW", "密度 MW/km²", "直流渗透率（%）", "同时率", "光储 γ_pv（%）",
    *(f"{PERSPECTIVE_NAMES[p]} {field}" for p in PERSPECTIVES for field in
      ("档位", "灰区", "最优序列", "最优年费 万元", "平价系数", "基准降幅（%）", "研判说明")),
)


def _hybrid_rows(result):
    for period in HORIZONS:
        for z in getattr(result, period).zones.values():
            candidate = z.candidates_by_perspective[result.perspective].get(HYBRID)
            if not candidate:
                yield (HORIZON_NAMES[period], z.zone.zone_id, "未纳入候选")
                continue
            split = candidate.hybrid_split
            if not split:
                yield (HORIZON_NAMES[period], z.zone.zone_id, "；".join(candidate.failed_reasons))
                continue
            yield (HORIZON_NAMES[period], z.zone.zone_id, "可行" if candidate.feasible else "；".join(candidate.failed_reasons),
                   HYBRID_MODE_NAMES[split.mode], split.ac_backbone_sequence_id, "、".join(split.dc_parcel_ids),
                   split.a_dc_km2, split.a_ac_km2, split.p_dc_sub_mw, split.p_ac_sub_mw,
                   split.lambda_dc_sub, split.lambda_ac_sub, split.p_dc_mv_mw, split.p_vsc_out_mw,
                   split.l_mst_km, split.l_lead_km, split.trunk.section_mm2, split.trunk.circuits,
                   split.p_ac_110kv, split.p_dc_110kv, split.p_110_total, split.vsc_capacity_mva)


def _parcel_rows(result):
    pairs = defaultdict(dict)
    for period in HORIZONS:
        for zid, p, core in parcel_allocations(getattr(result, period), result.perspective):
            pairs[p.id, zid][period] = p, core
    for (key, zid), pair in pairs.items():
        seed = next(iter(pair.values()))[0]
        row = [key, zid or "未归属", seed.code, seed.name, seed.area_m2, seed.allocation_fraction]
        for period in HORIZONS:
            if period not in pair:
                row.extend([None] * len(PARCEL_FIELDS))
                continue
            p, core = pair[period]
            powers = [sum(part.weights[item] * part.total_load_mw for part in p.parts) for item in LOAD_ITEMS]
            parts = "；".join(f"{part.code} {part.effective_share:.2%} "
                              + "/".join(f"{part.weights[item]:.1%}" for item in LOAD_ITEMS) for part in p.parts)
            row.extend((p.total_load_mw, p.dc_load_mw, p.dc_penetration, SOURCE_NAMES[p.load_source],
                        *powers, parts, p.cooling_removed_mw, p.cooling_received_mw, p.cooling_unassigned_mw, core))
        yield row


PARCEL_FIELDS = ("总负荷 MW", "直流负荷 MW", "直流渗透率（%）", "负荷来源",
                 *(f"{item} 负荷 MW" for item in LOAD_ITEMS), "五分项构成 EV/IT/AC/LT/OT",
                 "供冷移出 MW", "供冷接收 MW", "待落实供冷 MW", "入混联直流极核")


def _point_dc_rows(result):
    for period in HORIZONS:
        points = getattr(result, period).point_dc_recommendations
        if not points:
            yield (HORIZON_NAMES[period], "无满足准入门槛的地块")
        for point in points:
            ac, dc = point.ac_equipment, point.point_dc_equipment
            row = [HORIZON_NAMES[period], point.zone_id, point.parcel_id, point.code, point.name, point.area_m2,
                   point.total_load_mw, point.dc_load_mw, point.dc_penetration, *(point.center_lonlat or (None, None)),
                   f"{ac.unit_group_count} 组 × {ac.units_per_group} 台 × {ac.unit_capacity_mva:g} MVA",
                   f"{dc.unit_group_count} 组 × {dc.units_per_group} 台 × {dc.unit_capacity_mva:g} MVA", point.reason]
            for perspective in PERSPECTIVES:
                cost = point.costs_by_perspective[perspective]
                row.extend((cost.ac_cost_wan_yr, cost.point_dc_cost_wan_yr, cost.saving_wan_yr,
                            cost.saving_pct / 100, "是" if cost.recommended else "否", cost.breakeven_dc_cost_scale))
            yield row


def _paired(fields):
    return tuple(f"{label} {field}" for label in ("近期", "远期") for field in fields)


def network_economic_rows(horizon, kb):
    for perspective in PERSPECTIVES:
        unified = horizon.best_unified[perspective]
        partitioned = horizon.best_partitioned[perspective]
        combined = horizon.point_dc_combined_plan.get(perspective)
        if unified:
            name = "中压交直流混联分供" if unified.sequence_id == HYBRID else kb.sequence(unified.sequence_id).name
            yield perspective, name, unified
        if partitioned:
            yield perspective, "分区差异化", partitioned
        if combined:
            yield perspective, f"交流主网 + 点状直流直供（{combined.point_dc_count} 处）", combined


def _network_rows(result, kb):
    for period in HORIZONS:
        for perspective, title, plan in network_economic_rows(getattr(result, period), kb):
            ledger = plan.costs.components(perspective).breakdown_6d
            yield (HORIZON_NAMES[period], PERSPECTIVE_NAMES[perspective], title,
                   *(getattr(ledger, key) for key in type(ledger).model_fields), ledger.total_wan_yr,
                   plan.static_station_investment_wan, plan.static_line_investment_wan, plan.static_interzone_investment_wan,
                   plan.static_total_investment_wan)


def export_excel(result: EvaluationResult, request: PlanningRequest) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    params = _sheet(workbook, SHEET_NAMES[0], ("项目", "取值", "口径说明"), _params(result, request), freeze="A3")
    params.column_dimensions["B"].width = 43
    params.column_dimensions["C"].width = 78
    _sheet(workbook, SHEET_NAMES[1], ("网格 ID", "规划片区", *_paired(ZONE_FIELDS)), _zone_rows(result, request))
    _sheet(workbook, SHEET_NAMES[2],
           ("水平年", "网格 ID", "可行性", "混联模式", "交流底盘序列", "直流极核地块清单",
            "极核面积 km²", "交流覆盖面积 km²", "纯直流分供 MW", "交流子网负荷 MW",
            "直流子网直供比例（%）", "交流子网直流负荷占比（%）",
            "直流低压层逆推 MW", "换流站直流出口 MW", "MST 干线 km", "接入专线 km",
            "截面 mm²", "干线回路数", "110kV 交流侧受电 MW", "110kV 直流侧受电 MW",
            "110kV 合计受电 MW", "换流器装机 MVA"), _hybrid_rows(result))
    _sheet(workbook, SHEET_NAMES[3],
           ("地块 ID", "网格 ID", "用地编码", "用地名称", "分摊面积 m²", "分摊比例（%）", *_paired(PARCEL_FIELDS)),
           _parcel_rows(result))
    _sheet(workbook, SHEET_NAMES[4],
           ("水平年", "网格 ID", "地块 ID", "用地编码", "地块名称", "面积 m²", "总负荷 MW", "直流负荷 MW",
            "直流负荷占比（%）", "中心经度", "中心纬度", "交流配变配置", "直流整流配置", "点状直供研判说明",
            *(f"{PERSPECTIVE_NAMES[p]} {field}" for p in PERSPECTIVES for field in
              ("交流年费 万元", "直供年费 万元", "年节余 万元", "节余率（%）", "推荐", "平价换流系数"))),
           _point_dc_rows(result))
    economics = _sheet(workbook, SHEET_NAMES[5],
                       ("水平年", "口径", "全域方案", *(f"{name}（万元/年）" for name in DIMENSIONS),
                        "总年费（万元/年）", "站点静态初投资（万元）", "线路静态初投资（万元）",
                        "跨区联络初投资（万元）", "静态总投资（万元）"),
                       _network_rows(result, default_spec()))
    economics.column_dimensions["C"].width = 37
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()
