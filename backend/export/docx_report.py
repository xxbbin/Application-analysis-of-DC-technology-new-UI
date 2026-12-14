"""工程版双水平年交直流技术应用研判与序列选型计算书。"""
from collections import Counter
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from backend.core.schemas import HYBRID, PERSPECTIVES, EvaluationResult, PlanningRequest
from backend.core.spec_loader import default_spec
from .excel_export import LEDGER_NOTES, SOURCE_NAMES
from .geojson_export import HYBRID_MODE_NAMES, HORIZONS, HORIZON_NAMES, PERSPECTIVE_NAMES, selected_network

TITLE = "区域交直流技术应用研判与电压等级序列选型计算书"
HEADINGS = (
    "一、核心研判结论与近远期分阶段演进建议",
    "二、规划片区输入条件与负荷来源溯源",
    "三、三口径经济比选总表与六维年费用",
    "四、中压交直流混联分供与干线配置",
    "五、推荐方案各片区分层配置、N-1 与压降审计、白盒计算",
    "六、跨片区联络与多标准惩罚明细",
    "七、点状直流直供示范节点",
)
DIMENSIONS = ("站建", "线建", "运维", "网损及可靠性", "接口及联络等调整", "多标准")


def _table(doc, headers, rows):
    if not rows:
        return
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Shading Accent 1"
    reprint = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(reprint)
    for cell, header in zip(table.rows[0].cells, headers):
        cell.text = header
        for run in cell.paragraphs[0].runs:
            run.bold = True
    for values in rows:
        row = table.add_row()
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, value in zip(row.cells, values):
            cell.text = str(value)
            cell.paragraphs[0].paragraph_format.space_after = Pt(2)


def _number(value):
    return f"{value:,.3f}" if value is not None else "—"


def _ratio(value):
    return f"{value:.2%}" if value is not None else "—"


def _seq(key, kb):
    if key == HYBRID:
        return "中压交直流混联分供"
    if key == "partitioned":
        return "按片区分区选型"
    return kb.sequence(key).name if key else "无可行方案"


def _reasons(decision):
    return "；".join(reason.message for reason in decision.reasons) if decision.industry_threshold_conflict else "无"


def _conclusions(doc, result, kb):
    doc.add_heading(HEADINGS[0], level=1)
    for year in HORIZONS:
        horizon = getattr(result, year)
        doc.add_heading(HORIZON_NAMES[year], level=2)
        doc.add_paragraph(f"片区面积 {_number(horizon.total_area_km2)} km²，峰荷 {_number(horizon.total_load_mw)} MW，荷侧直流渗透率 {_ratio(horizon.dc_penetration)}。")
        _table(doc, ("评估口径", "研判档位", "全域选型", "灰区", "30% 经验线冲突归因"), [
            (PERSPECTIVE_NAMES[p], d.tier or "—", _seq(d.best_sequence_id, kb), "是" if d.is_gray_zone else "否", _reasons(d))
            for p, d in horizon.decisions.items()
        ])
    for zid, z in result.far.zones.items():
        near = selected_network(result.near, result.perspective)
        far = selected_network(result.far, result.perspective)
        early = near.zone_sequence_map.get(zid) if near else None
        later = far.zone_sequence_map.get(zid) if far else None
        if early == later and later:
            action = f"近期按{_seq(early, kb)}建设，远期复核装机与馈线扩建规模"
        elif later:
            action = f"近期采用{_seq(early, kb)}，远期转入{_seq(later, kb)}，按远期分层配置预留接口"
        else:
            action = "本次比选无可行的远期全域配置，需复核片区输入及约束"
        doc.add_paragraph(f"{z.zone.zone_name}。{action}。")


def _conditions(doc, result, request, kb):
    doc.add_heading(HEADINGS[1], level=1)
    doc.add_paragraph(f"情景 {request.scenario}，负荷密度预设 {request.density_preset}，"
                      f"集中供冷{'启用' if request.district_cooling else '关闭'}，默认光储自消纳 γ_pv "
                      f"{_ratio(request.gamma_pv)}，默认同时率 {_ratio(request.coincidence_factor)}，"
                      f"换流造价系数 {_number(kb.cost_scale(request))}。")
    doc.add_paragraph("地块负荷依次采用人工总负荷、平台总负荷、平台负荷密度和目录负荷密度。手工片区直接采用本水平年峰荷与直流渗透率。")
    for period in HORIZONS:
        h = getattr(result, period)
        doc.add_heading(HORIZON_NAMES[period], level=2)
        rows = []
        for z in h.zones.values():
            zone = z.zone
            counts = Counter(SOURCE_NAMES[p.load_source] for p in zone.parcels)
            trace = "、".join(f"{name} {count} 项" for name, count in counts.items()) or "手工片区输入"
            rows.append((zone.zone_name, _number(zone.area_km2), _number(zone.peak_load_mw),
                         _number(zone.load_density_mw_per_km2), _ratio(zone.dc_penetration),
                         _ratio(zone.coincidence_factor or request.coincidence_factor), trace))
        _table(doc, ("规划片区", "面积 km²", "峰荷 MW", "密度 MW/km²", "直流占比", "同时率", "负荷来源"), rows)
        if h.unassigned_parcels:
            load = sum(p.total_load_mw for p in h.unassigned_parcels)
            doc.add_paragraph(f"未归属部分涉及 {len(h.unassigned_parcels)} 个地块，合计 {_number(load)} MW，详情见地块白盒台账。")


def _economics(doc, result, kb):
    doc.add_heading(HEADINGS[2], level=1)
    for p in PERSPECTIVES:
        doc.add_paragraph(f"{PERSPECTIVE_NAMES[p]}。{LEDGER_NOTES[p]}")
    doc.add_paragraph("六维调整项包含末端接口、跨区联络、存量改造与光储节余。平价降幅以基准系数 1.0 为分母，"
                      "负值表示允许溢价。")
    for period in HORIZONS:
        h = getattr(result, period)
        doc.add_heading(HORIZON_NAMES[period], level=2)
        rows = []
        for p in PERSPECTIVES:
            for label, mode in (("统一", h.best_unified), ("分区", h.best_partitioned)):
                plan = mode[p]
                if plan:
                    c = plan.costs.components(p).breakdown_6d
                    rows.append((PERSPECTIVE_NAMES[p], _seq(plan.sequence_id, kb) if label == "统一" else label,
                                 *(_number(getattr(c, key)) for key in type(c).model_fields), _number(c.total_wan_yr)))
        doc.add_paragraph("全域候选六维费用，单位为万元/年。")
        _table(doc, ("口径", "全域方案", *DIMENSIONS, "总年费"), rows)
        zone_rows = []
        for z in h.zones.values():
            for p in PERSPECTIVES:
                candidates = z.candidates_by_perspective[p]
                for key, candidate in candidates.items():
                    if candidate.feasible and candidate.costs:
                        scale = z.breakeven_dc_cost_scale.get(p)
                        zone_rows.append((z.zone.zone_name, PERSPECTIVE_NAMES[p], _seq(key, kb),
                                          _number(getattr(candidate.costs, p)), _number(scale),
                                          _ratio(1 - scale if scale is not None else None)))
        _table(doc, ("规划片区", "口径", "可行候选", "年费 万元", "平价系数", "平价降幅"), zone_rows)


def _hybrid(doc, result, kb):
    doc.add_heading(HEADINGS[3], level=1)
    for period in HORIZONS:
        doc.add_heading(HORIZON_NAMES[period], level=2)
        for z in getattr(result, period).zones.values():
            doc.add_heading(z.zone.zone_name or z.zone.zone_id, level=3)
            candidate = z.candidates_by_perspective[result.perspective].get(HYBRID)
            split = candidate.hybrid_split if candidate else None
            if not split:
                detail = "；".join(candidate.failed_reasons) if candidate else "候选集未包含混联分供"
                doc.add_paragraph(detail)
                continue
            doc.add_paragraph(f"{HYBRID_MODE_NAMES[split.mode]}。直流采用 110kV/±10kV 和 ±10kV/±375V 两级变换。"
                              f"交流底盘采用{_seq(split.ac_backbone_sequence_id, kb)}，覆盖全片区 "
                              f"{_number(split.a_ac_km2)} km²，承载 {_number(split.p_ac_sub_mw)} MW。"
                              f"直流极核面积 {_number(split.a_dc_km2)} km²，纯直流分供 {_number(split.p_dc_sub_mw)} MW。"
                              f"最小生成树干线 {_number(split.l_mst_km)} km，接入专线 {_number(split.l_lead_km)} km。")
            doc.add_paragraph("极核地块 " + "、".join(split.dc_parcel_ids))
            doc.add_paragraph(f"干线截面 {split.trunk.section_mm2 or '—'} mm²，回路 {split.trunk.circuits}，"
                              f"干线压降 {split.trunk.voltage_drop_pct:.3f}%，换流器装机 {_number(split.vsc_capacity_mva)} MVA。")
            doc.add_paragraph("110kV 受电功率守恒。"
                              f"交流侧受电 {split.p_ac_110kv:.6f} MW + "
                              f"直流侧受电 {split.p_dc_110kv:.6f} MW = "
                              f"合计受电 {split.p_110_total:.6f} MW。"
                              f"直流中压负荷 {split.p_dc_mv_mw:.6f} MW，"
                              f"换流器直流出口 {split.p_vsc_out_mw:.6f} MW。")
            _audits(doc, split.trunk.audits)


def _point_dc(doc, result):
    doc.add_heading(HEADINGS[6], level=1)
    for period in HORIZONS:
        horizon = getattr(result, period)
        doc.add_heading(HORIZON_NAMES[period], level=2)
        points = [(point, cost) for point in horizon.point_dc_recommendations
                  if (cost := point.costs_by_perspective[result.perspective]).recommended]
        if not points:
            doc.add_paragraph("当前主评估口径下无推荐示范节点。")
            continue
        doc.add_paragraph(f"按{PERSPECTIVE_NAMES[result.perspective]}口径推荐 {len(points)} 处。"
                          f"预计合计年省 {_number(sum(cost.saving_wan_yr for _, cost in points))} 万元。")
        _table(doc, ("片区 / 地块", "用地", "直流负荷 MW", "整流装机 MVA", "交流年费 万元",
                     "直供年费 万元", "年节余 万元", "平价系数"), [
            (f"{point.zone_id} / {point.parcel_id}\n{point.name}", point.code, _number(point.dc_load_mw),
             _number(point.point_dc_equipment.installed_capacity_mva), _number(cost.ac_cost_wan_yr),
             _number(cost.point_dc_cost_wan_yr), _number(cost.saving_wan_yr), _number(cost.breakeven_dc_cost_scale))
            for point, cost in points
        ])


def _audits(doc, audits):
    _table(doc, ("约束", "实算", "判据", "审计"), [
        (audit.rule_name, f"{_number(audit.actual_value)} {audit.unit}",
         f"{audit.comparator} {_number(audit.limit_value)} {audit.unit}", "通过" if audit.passed else "未通过")
        for audit in audits
    ])


def _traces(doc, traces):
    _table(doc, ("计算环节", "公式", "代入", "结果"), [
        (trace.step_name, trace.formula, trace.substituted, f"{_number(trace.result_value)} {trace.unit}")
        for trace in traces
    ])


def _engineering(doc, result, kb):
    doc.add_heading(HEADINGS[4], level=1)
    for period in HORIZONS:
        h = getattr(result, period)
        doc.add_heading(HORIZON_NAMES[period], level=2)
        plan = selected_network(h, result.perspective)
        if not plan:
            doc.add_paragraph("本水平年无可行的全域推荐配置。")
            continue
        for zid, seq in plan.zone_sequence_map.items():
            zone = h.zones[zid]
            candidate = zone.candidates_by_perspective[result.perspective][seq]
            doc.add_heading(f"{zone.zone.zone_name} · {_seq(seq, kb)}", level=3)
            for layer in candidate.layers:
                name = layer.layer_name.replace("VSC", "电压源换流器").replace("DC-DC", "直流—直流")
                doc.add_heading(name, level=4)
                groups = "、".join(f"{g.station_count} 座 × 每站 {g.unit_count_per_station} 台 × "
                                  f"{g.unit_capacity_mva:g} MVA" for g in layer.station_groups) or "无设备配置"
                doc.add_paragraph(f"{groups}，装机 {_number(layer.installed_capacity_mva)} MVA。"
                                  f"馈线截面 {layer.selected_section_mm2} mm²，单站出线 {layer.feeders_per_station} 回，"
                                  f"线长 {_number(layer.line_length_km)} km，压降 {layer.actual_voltage_drop_pct:.3f}%。")
                _audits(doc, layer.audits)
                _traces(doc, layer.traces)
            _traces(doc, candidate.traces)


def _interzone(doc, result):
    doc.add_heading(HEADINGS[5], level=1)
    for period in HORIZONS:
        h = getattr(result, period)
        doc.add_heading(HORIZON_NAMES[period], level=2)
        plan = selected_network(h, result.perspective)
        if not plan:
            doc.add_paragraph("本水平年无可行推荐方案，联络走廊与多标准增量未定。")
            continue
        _table(doc, ("联络片区", "净距 / 线长 km", "交换 MW", "联络电压 kV", "回路", "年费 万元"), [
            (f"{h.zones[link.from_zone_id].zone.zone_name} → {h.zones[link.to_zone_id].zone.zone_name}",
             f"{_number(link.void_distance_km)} / {_number(link.effective_length_km)}", _number(link.transfer_power_mw),
             f"{link.tie_system_type} {link.tie_voltage_kv:g}", link.circuits, _number(link.annual_cost_wan_yr))
            for link in plan.link_results
        ])
        if not plan.link_results:
            doc.add_paragraph("本方案无跨片区联络走廊。")
        penalty = plan.mix_penalty
        doc.add_paragraph(f"主标准 {penalty.dominant_standard or '无'}，次标准 "
                          f"{'、'.join(penalty.minor_standards) or '无'}。")
        _table(doc, ("年度增量项目", "万元/年"), [
            (label, _number(value)) for label, value in (
                ("备品及工器具", penalty.spare_wan_yr), ("运维及管理", penalty.om_wan_yr),
                ("制式边界接口", penalty.boundary_wan_yr), ("边界可靠性", penalty.boundary_reliability_wan_yr),
                ("合计", penalty.total_wan_yr),
            )
        ])
        for link in plan.link_results:
            _traces(doc, link.traces)
        _traces(doc, penalty.traces)


def export_docx(result: EvaluationResult, request: PlanningRequest) -> bytes:
    kb = default_spec()
    doc = Document()
    doc.core_properties.title = TITLE
    doc.core_properties.subject = result.project_name
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(1.75)
    section.top_margin = section.bottom_margin = Cm(1.6)
    for name in ("Normal", "Title", "Heading 1", "Heading 2", "Heading 3", "Heading 4"):
        style = doc.styles[name]
        style.font.name = "Microsoft YaHei"
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "微软雅黑")
        style.font.color.rgb = RGBColor.from_string("183347")
    doc.styles["Normal"].font.size = Pt(9)
    doc.styles["Title"].font.size = Pt(22)
    paragraph = section.footer.paragraphs[0]
    paragraph.add_run("区域交直流技术应用研判  ·  ")
    page = OxmlElement("w:fldSimple")
    page.set(qn("w:instr"), "PAGE")
    paragraph._p.append(page)

    doc.add_heading(TITLE, level=0)
    doc.add_paragraph(result.project_name, "Subtitle")
    doc.add_paragraph(f"主评估口径 {PERSPECTIVE_NAMES[result.perspective]}")
    _conclusions(doc, result, kb)
    _conditions(doc, result, request, kb)
    _economics(doc, result, kb)
    _hybrid(doc, result, kb)
    _engineering(doc, result, kb)
    _interzone(doc, result)
    _point_dc(doc, result)
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()
