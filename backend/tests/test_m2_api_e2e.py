"""HTTP 端到端验收及第三方边界协议测试。"""
import base64
from collections import Counter
from io import BytesIO, StringIO
import json
import logging
from math import fsum
from pathlib import Path
import re
from time import perf_counter
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler

from docx import Document
import ezdxf
from fastapi.testclient import TestClient
import httpx
from openpyxl import load_workbook
from PIL import Image, ImageDraw
from shapely.geometry import shape

from backend.app import app
from backend.core.multi_zone import clear_horizon_cache
from backend.core.schemas import HYBRID, PERSPECTIVES
from backend.export.docx_report import HEADINGS, TITLE
from backend.export.excel_export import SHEET_NAMES
from backend.ingest.geo_transform import pixel_transform

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "横琴土地利用规划图_2024_2035.pdf"
SOCIAL = PERSPECTIVES[0]


class M2APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.spec = cls.client.get("/api/spec").json()

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def body(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text[:1800])
        return response.json()

    def assert_word(self, content, *, expect_hybrid=False):
        document = Document(BytesIO(content))
        paragraphs = [p.text for p in document.paragraphs]
        self.assertIn(TITLE, paragraphs)
        for heading in HEADINGS:
            self.assertIn(heading, paragraphs)
        lines = paragraphs + [cell.text for t in document.tables for row in t.rows for cell in row.cells]
        self.assertFalse(any(re.search(r"\bL[1-9]\s*[\(（:：]", line) for line in lines))
        self.assertTrue(any("N-1" in line for line in lines), "缺少 N-1 审计")
        self.assertTrue(any("压降" in line for line in lines))
        self.assertIn("全社会综合", lines)
        self.assertIn("电网侧综合", lines)
        self.assertIn("电网侧纯财务", lines)
        if expect_hybrid:
            self.assertTrue(any("110kV 受电功率守恒" in line and "合计受电" in line for line in lines))
            self.assertTrue(any("两级变换" in line for line in lines))
            self.assertTrue(any("整流装机 MVA" in line for line in lines))
        return document

    def assert_excel(self, content):
        workbook = load_workbook(BytesIO(content))
        self.assertEqual(tuple(workbook.sheetnames), SHEET_NAMES)
        for sheet in workbook:
            self.assertEqual(sheet["A1"].value, sheet.title)
            self.assertIsNotNone(sheet["B2"].value)
            self.assertGreater(sheet.max_row, 2)
            self.assertIsNotNone(sheet["A3"].value)
            self.assertIsNotNone(sheet.freeze_panes)
        economics = workbook[SHEET_NAMES[5]]
        self.assertEqual(tuple(cell.value for cell in economics[2][-4:]), (
            "站点静态初投资（万元）", "线路静态初投资（万元）", "跨区联络初投资（万元）", "静态总投资（万元）",
        ))
        for row in economics.iter_rows(min_row=3, values_only=True):
            station, line, interzone, total = row[-4:]
            self.assertLess(abs(fsum((station, line, interzone)) - total), 1e-8)
        return workbook

    def assert_result(self, result):
        for period in ("near", "far"):
            horizon = result[period]
            self.assertEqual(set(horizon["decisions"]), set(PERSPECTIVES))
            self.assertTrue(horizon["zones"])
            for perspective, mode in horizon["recommended_mode"].items():
                self.assertIn(mode, {"unified", "partitioned"})
                network = horizon[f"best_{mode}"][perspective]
                ledgers = network["costs"]
                for metric, basis in zip(PERSPECTIVES, ("social", "utility_with_rel", "utility_financial")):
                    ledger = ledgers[basis]
                    pieces = [val for key, val in ledger["breakdown_6d"].items() if key != "total_wan_yr"]
                    self.assertAlmostEqual(fsum(pieces), ledgers[metric], delta=1e-8)
            for zone in horizon["zones"].values():
                self.assertEqual(set(zone["decisions"]), set(PERSPECTIVES))
            points = horizon["point_dc_recommendations"]
            primary = result["perspective"]
            self.assertEqual(points, sorted(points, key=lambda p: (
                -p["costs_by_perspective"][primary]["saving_wan_yr"], p["zone_id"], p["parcel_id"])))
            self.assertCountEqual(
                [(p["zone_id"], p["parcel_id"]) for p in points],
                [(zid, p["parcel_id"]) for zid, zone in horizon["zones"].items()
                 for p in zone["point_dc_recommendations"]],
            )

    def test_health_spec_cors_and_route_contract(self):
        response = self.client.get("/api/health", headers={"Origin": "http://localhost:5173"})
        data = self.body(response)
        self.assertTrue(data["ok"])
        self.assertEqual(data["spec_version"], "1.2.0")
        self.assertEqual(data["spec_version"], self.spec["metadata"]["version"])
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:5173")
        self.assertEqual(len(self.spec["landuses"]), 63)
        self.assertEqual(len(self.spec["sequence_catalog"]), 6)
        self.assertEqual(len(self.spec["benchmark"]["zones"]), 3)
        self.assertEqual(len(self.spec["platform_demo"]["grids"]["features"]), 2)
        paths = self.body(self.client.get("/openapi.json"))["paths"]
        self.assertTrue({"/api/tianditu/tile", "/api/tianditu/check", "/api/tianditu/search",
                         "/api/tianditu/administrative", "/api/ingest/plan/analyze-llm"} <= paths.keys())

    def test_platform_demo_to_evaluate_and_all_exports(self):
        demo = self.spec["platform_demo"]
        validated = self.body(self.client.post("/api/ingest/platform", json=demo))
        self.assertEqual(validated["stats"]["parcel_count"], 10)
        self.assertEqual(validated["stats"]["coverage_ratio"], 1)
        self.assertEqual(validated["stats"]["load_source_counts"], {"platform_load": 8, "platform_density": 2})
        request = validated["planning_request"]
        result = self.body(self.client.post("/api/evaluate", json=request))
        self.assert_result(result)
        compact, dispersed = (result["far"]["zones"][key] for key in ("compact", "dispersed"))
        self.assertEqual(compact["decisions"][SOCIAL]["tier"], "T2")
        self.assertEqual(dispersed["decisions"][SOCIAL]["tier"], "T1")
        self.assertAlmostEqual(compact["zone"]["dc_penetration"], dispersed["zone"]["dc_penetration"])
        split = compact["candidates"][HYBRID]["hybrid_split"]
        self.assertEqual(split["mode"], "shared_110kv")
        self.assertAlmostEqual(split["p_110_total"], split["p_ac_110kv"] + split["p_dc_110kv"], delta=1e-8)
        self.assertTrue(any(r["code"] == "point_dc" and "主网维持交流" in r["message"]
                            for r in dispersed["decisions"][SOCIAL]["reasons"]))
        hybrid_network = next(plan for plan in result["far"]["unified_rankings"] if plan["sequence_id"] == HYBRID)
        mix = self.spec["mix_penalty_defaults"]
        dc_tool = mix["inventory_holding_rate"] * mix["tool_base_dc_wan"]
        self.assertAlmostEqual(hybrid_network["mix_penalty"]["spare_wan_yr"], dc_tool)
        self.assertAlmostEqual(hybrid_network["mix_penalty"]["om_wan_yr"], mix["mgmt_fixed_dc_wan_yr"])
        response = self.client.post("/api/export/geojson", json=request)
        geo = self.body(response)
        self.assertEqual(response.headers["content-type"], "application/geo+json")
        self.assertEqual(geo["type"], "FeatureCollection")
        kinds = Counter(f["properties"]["feature_kind"] for f in geo["features"])
        self.assertEqual((kinds["parcel"], kinds["zone"]), (10, 2))
        recommended = [p for p in result["far"]["point_dc_recommendations"] if p["costs_by_perspective"][SOCIAL]["recommended"]]
        far_points = [f for f in geo["features"] if f["properties"]["feature_kind"] == "point_dc"
                      and f["properties"]["horizon"] == "far"]
        self.assertEqual(len(far_points), len(recommended))
        self.assertGreater(len(far_points), 0)
        for feature, point in zip(far_points, recommended):
            self.assertEqual(feature["geometry"], {"type": "Point", "coordinates": point["center_lonlat"]})
            self.assertEqual(feature["properties"]["saving_wan_yr"], point["costs_by_perspective"][SOCIAL]["saving_wan_yr"])
        self.assertGreater(kinds["m1_mst_edge"], 0)
        self.assertGreater(kinds["inter_zone_link"], 0)
        for f in geo["features"]:
            if f["geometry"]["type"] == "LineString":
                self.assertTrue(shape(f["geometry"]).is_valid)
        edge = next(f for f in geo["features"] if f["properties"]["feature_kind"] == "m1_mst_edge"
                    and f["properties"]["zone_id"] == "compact" and f["properties"]["horizon"] == "far")
        self.assertEqual(edge["geometry"]["type"], "LineString")
        self.assertTrue(shape(edge["geometry"]).is_valid)
        self.assertGreater(edge["properties"]["section_mm2"], 0)
        self.assertGreater(edge["properties"]["circuits"], 0)
        self.assertGreater(edge["properties"]["length_km"], 0)
        self.assertTrue(113.4 < edge["geometry"]["coordinates"][0][0] < 113.7)
        parcel = next(f for f in geo["features"] if f["id"] == "parcel:compact-M0")
        self.assertEqual(parcel["properties"]["far"]["load_source"], "platform_density")
        self.assertAlmostEqual(parcel["properties"]["far"]["total_load_mw"], 8, places=10)
        zone = next(f for f in geo["features"] if f["id"] == "zone:compact")
        self.assertEqual(zone["properties"]["far"]["tier"], "T2")
        self.assertEqual(set(zone["properties"]["near"]["annual_costs_wan_yr"]), set(PERSPECTIVES))

        response = self.client.post("/api/export/excel", json=request)
        self.assertEqual(response.status_code, 200)
        workbook = self.assert_excel(response.content)
        self.assertIn("站内合建直降换流", [c.value for c in workbook[SHEET_NAMES[2]]["D"]])
        self.assertIn("110kV 合计受电 MW", [c.value for c in workbook[SHEET_NAMES[2]][2]])
        self.assertIn("dispersed-B42", [c.value for c in workbook[SHEET_NAMES[4]]["C"]])
        response = self.client.post("/api/export/docx", json={"planning_request": request})
        self.assertEqual(response.status_code, 200)
        self.assert_word(response.content, expect_hybrid=True)

    def test_platform_validation_area_coverage_overrides_and_file_upload(self):
        grid = {"type": "Polygon", "coordinates": [[[113, 22], [113.01, 22], [113.01, 22.01],
                                                      [113, 22.01], [113, 22]]]}
        parcel = {"type": "Polygon", "coordinates": [[[112.99, 22], [113.01, 22], [113.01, 22.01],
                                                        [112.99, 22.01], [112.99, 22]]]}
        packet = {"crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
                  "zones": [{"zone_id": "a", "geometry": grid}],
                  "parcels": [{"id": 42, "land_code": "１２０４", "geometry": parcel, "area_m2": 10000,
                               "custom_total_load_kw": 10, "total_load_kw": 200,
                               "custom_dc_penetration": {"near": .35, "far": .55},
                               "mix_components": {"S41": 1}}]}
        uploaded = self.client.post("/api/ingest/platform", files={
            "file": ("parcels.json", json.dumps(packet).encode(), "application/json")})
        result = self.body(uploaded)
        parcel_result = result["planning_request"]["parcels"][0]
        self.assertEqual((parcel_result["id"], parcel_result["land_code"]), ("42", "S41"))
        self.assertAlmostEqual(result["stats"]["coverage_ratio"], .5, places=4)
        self.assertEqual(result["stats"]["unassigned_parcel_ids"], ["42"])
        self.assertEqual(result["stats"]["load_source_counts"], {"manual": 1})
        result = self.body(self.client.post("/api/evaluate", json=result))
        assigned = result["far"]["zones"]["a"]["zone"]["parcels"][0]
        self.assertAlmostEqual(assigned["total_load_mw"], .005, places=6)
        self.assertEqual(assigned["dc_penetration"], .55)
        self.assertEqual(len(result["near"]["unassigned_parcels"]), 1)

        duplicates = {**packet, "parcels": packet["parcels"] * 2}
        self.body(self.client.post("/api/ingest/platform", json=duplicates), 422)
        unclosed = {**packet, "parcels": [{**packet["parcels"][0], "geometry": {
            "type": "Polygon", "coordinates": [parcel["coordinates"][0][:-1]],
        }}]}
        self.assertIn("闭合", self.body(self.client.post("/api/ingest/platform", json=unclosed), 422)["detail"])
        self.body(self.client.post("/api/ingest/platform", json={**packet, "crs": "EPSG:3857"}), 422)

    def test_benchmark_and_sensitivity(self):
        benchmark = self.spec["benchmark"]
        result = self.body(self.client.post("/api/evaluate", json=benchmark))
        self.assert_result(result)
        self.assertEqual(len(result["near"]["zones"]), 3)
        for horizon in ("near", "far"):
            period = result[horizon]
            ranks = period["unified_rankings_by_perspective"]
            self.assertEqual(ranks[result["perspective"]], period["unified_rankings"])
            self.assertEqual(ranks.keys(), period["best_unified"].keys())
            for perspective, plans in ranks.items():
                costs = [plan["costs"][perspective] for plan in plans]
                self.assertEqual(costs, sorted(costs))
                self.assertEqual(plans[0] if plans else None, period["best_unified"][perspective])
        first = benchmark["zones"][0]["zone_id"]
        response = self.body(self.client.post("/api/sensitivity", json={
            "planning_request": benchmark, "zone_id": first,
            "densities_mw_km2": [3, 8, 16], "load_densities": [4, 12], "dc_penetrations": [.2, .5, .8],
        }))
        curve = response["curve_1d"]
        phase = response["phase_2d"]
        self.assertEqual([point["load_density_mw_km2"] for point in curve["points"]], [3, 8, 16])
        self.assertEqual(curve["dc_penetration"], result["far"]["zones"][first]["zone"]["dc_penetration"])
        self.assertEqual([len(row) for row in phase["best_sequence_grid"]], [2, 2, 2])
        self.assertTrue(any(val is not None for row in phase["best_sequence_grid"] for val in row))
        self.assertTrue(any(pt["costs_by_sequence_wan_km2_yr"]["AC_110_10_04"] > 0 for pt in curve["points"]))

    def test_sensitivity_axes_and_curve_slices_with_candidate_filter(self):
        excluded = "AC_35_10_04"
        selected = [row["sequence_id"] for row in self.spec["sequence_catalog"] if row["sequence_id"] != excluded]
        request = {**self.spec["benchmark"], "candidate_sequence_ids": selected}
        for perspective in PERSPECTIVES:
            with self.subTest(perspective=perspective):
                result = self.body(self.client.post("/api/sensitivity", json={
                    "planning_request": request, "perspective": perspective, "dc_penetration": .5,
                    "load_densities": [2, 5, 10], "densities_mw_km2": [2, 5, 10],
                    "dc_converter_cost_scale": .3,
                }))
                phase, curve = result["phase_2d"], result["curve_1d"]
                self.assertEqual(curve["dc_penetration"], .5)
                self.assertEqual(curve["dc_converter_cost_scale"], .3)
                self.assertNotIn(excluded, {key for row in phase["best_sequence_grid"] for key in row})
                self.assertTrue(all(set(point["costs_by_sequence_wan_km2_yr"]) == set(selected) for point in curve["points"]))
                if perspective == SOCIAL:
                    self.assertEqual(phase["y_axis"], "dc_penetration")
                    self.assertEqual(phase["y_values"], phase["dc_penetrations"])
                else:
                    self.assertEqual(phase["y_axis"], "dc_converter_cost_scale")
                    self.assertEqual(phase["y_values"], [.3, .45, .6, .75, .9, 1.05, 1.2])
                    self.assertEqual(phase["y_values"], phase["dc_converter_cost_scales"])
                    self.assertIn("DC", phase["best_system_grid"][0])
                    self.assertEqual(phase["best_sequence_grid"][0], [point["best_sequence_id"] for point in curve["points"]])
        custom = self.body(self.client.post("/api/sensitivity", json={
            "perspective": SOCIAL, "y_axis": "dc_converter_cost_scale", "dc_converter_cost_scales": [.45, .9],
            "dc_converter_cost_scale": .45, "dc_penetration": .8, "load_densities": [5], "densities_mw_km2": [5],
        }))
        self.assertEqual(custom["phase_2d"]["y_values"], [.45, .9])
        self.assertEqual(custom["curve_1d"]["dc_penetration"], .8)
        self.assertEqual(custom["phase_2d"]["best_sequence_grid"][0][0], custom["curve_1d"]["points"][0]["best_sequence_id"])

    def test_sensitivity_reuses_evaluated_spatial_zones_after_scale_change(self):
        clear_horizon_cache()
        self.addCleanup(clear_horizon_cache)
        preview = self.body(self.client.post("/api/ingest/platform", json=self.spec["platform_demo"]))
        request = {**preview["planning_request"], "project_name": "滑块与相图测试", "include_breakeven": False}
        result = self.body(self.client.post("/api/evaluate", json=request))
        options = {"planning_request": {**request, "dc_converter_cost_scale": .65, "perspective": PERSPECTIVES[1]},
                   "zone_id": "compact", "load_densities": [5], "densities_mw_km2": [5]}
        with patch("backend.core.multi_zone.prepare_zones", side_effect=AssertionError("重复计算空间分配")):
            response = self.body(self.client.post("/api/sensitivity", json=options))
            sliced = self.body(self.client.post("/api/sensitivity", json={**options, "dc_converter_cost_scale": .45}))
        self.assertEqual(response["phase_2d"]["y_axis"], "dc_converter_cost_scale")
        self.assertEqual(response["curve_1d"]["dc_penetration"], result["far"]["zones"]["compact"]["zone"]["dc_penetration"])
        self.assertEqual(response["curve_1d"]["dc_converter_cost_scale"], .65)
        self.assertEqual(sliced["curve_1d"]["dc_converter_cost_scale"], .45)

    def test_hengqin_real_pdf_http_and_office_exports(self):
        start = perf_counter()
        content = SAMPLE.read_bytes()
        files = {"file": (SAMPLE.name, content, "application/pdf")}
        metadata = self.body(self.client.post("/api/ingest/plan/preflight", files=files))
        preflight_elapsed = perf_counter() - start
        self.assertGreater(metadata["legend_stats"]["classified"], 40)
        self.assertFalse(metadata["scale"]["needs_scale_confirm"])
        self.assertGreater(metadata["width_px"], 1000)
        with Image.open(BytesIO(base64.b64decode(metadata["preview_base64"]))) as image:
            self.assertEqual(image.size, (metadata["width_px"], metadata["height_px"]))
        analyzed = self.body(self.client.post("/api/ingest/plan/analyze", files=files))
        ingest_elapsed = perf_counter() - start - preflight_elapsed
        stats = analyzed["stats"]
        self.assertGreater(stats["parcel_count"], 500)
        self.assertTrue(20 <= stats["supply_area_km2"] <= 35)
        self.assertEqual(stats["grid_count"], 16)
        self.assertTrue(any(f["properties"]["land_code"] == "E1" for f in analyzed["parcels"]["features"]))
        excluded = "AC_35_10_04"
        request = {**analyzed["planning_request"], "candidate_sequence_ids": [
            row["sequence_id"] for row in self.spec["sequence_catalog"] if row["sequence_id"] != excluded
        ]}
        tick = perf_counter()
        evaluated = self.body(self.client.post("/api/evaluate", json=request))
        evaluate_elapsed = perf_counter() - tick
        self.assert_result(evaluated)
        summaries = {}
        for period in ("near", "far"):
            horizon = evaluated[period]
            self.assertEqual(len(horizon["zones"]), 16)
            for zone in horizon["zones"].values():
                for candidates in zone["candidates_by_perspective"].values():
                    self.assertNotIn(excluded, candidates)
                    split = candidates[HYBRID]["hybrid_split"]
                    if split:
                        self.assertNotEqual(split["ac_backbone_sequence_id"], excluded)
            rows = [*horizon["unassigned_parcels"], *(p for z in horizon["zones"].values() for p in z["zone"]["parcels"])]
            water = [p for p in rows if p["code"] == "E1"]
            self.assertTrue(water)
            self.assertTrue(all(p["total_load_mw"] == p["dc_load_mw"] == 0 for p in water))
            self.assertTrue(20 <= horizon["total_area_km2"] <= 35)
            points = horizon["point_dc_recommendations"]
            recommended = [p for p in points if p["costs_by_perspective"][SOCIAL]["recommended"]]
            self.assertTrue(recommended)
            self.assertTrue(all(p["center_lonlat"] and p["code"] not in ("G1", "G3", "ROAD") for p in points))
            counts = {perspective: dict(Counter(z["decisions"][perspective]["tier"]
                                                for z in horizon["zones"].values())) for perspective in PERSPECTIVES}
            summaries[period] = {
                "zone_tiers": counts,
                "point_candidates": len(points),
                "point_recommended": {p: sum(point["costs_by_perspective"][p]["recommended"] for point in points)
                                      for p in PERSPECTIVES},
                "point_recommended_unique_parcels": len({p["parcel_id"] for p in recommended}),
                "point_saving_wan_yr": round(fsum(p["costs_by_perspective"][SOCIAL]["saving_wan_yr"] for p in recommended), 2),
                "point_zone_count": len({p["zone_id"] for p in recommended}),
            }
        self.assertEqual(summaries["near"]["zone_tiers"][SOCIAL], {"T0": 16})
        far = evaluated["far"]
        combined = far["point_dc_combined_plan"][SOCIAL]
        self.assertEqual(combined["sequence_id"], "AC_WITH_POINT_DC")
        self.assertEqual(combined["point_dc_count"], 138)
        self.assertIsNone(far["point_dc_combined_plan"][PERSPECTIVES[1]])
        self.assertIsNone(far["point_dc_combined_plan"][PERSPECTIVES[2]])
        ranked = sorted([*far["unified_rankings"], far["best_partitioned"][SOCIAL], combined],
                        key=lambda plan: plan["costs"][SOCIAL])
        self.assertEqual(ranked[0], combined)
        ac_best = next(plan for plan in ranked if plan != combined
                       and all(key.startswith("AC_") for key in plan["zone_sequence_map"].values()))
        self.assertEqual(combined["zone_sequence_map"], ac_best["zone_sequence_map"])
        exact_saving = fsum(cost["saving_wan_yr"] for point in far["point_dc_recommendations"]
                            if (cost := point["costs_by_perspective"][SOCIAL])["recommended"])
        self.assertEqual(round(exact_saving, 2), 2265.74)
        self.assertAlmostEqual(combined["point_dc_saving_wan_yr"], exact_saving, delta=1e-8)
        self.assertAlmostEqual(combined["costs"][SOCIAL], ac_best["costs"][SOCIAL] - exact_saving, delta=1e-8)
        for metric, basis in zip(PERSPECTIVES, ("social", "utility_with_rel", "utility_financial")):
            ledger = combined["costs"][basis]
            parts = (value for key, value in ledger["breakdown_6d"].items() if key != "total_wan_yr")
            self.assertAlmostEqual(fsum(parts), combined["costs"][metric], delta=1e-8)
        summaries["far"].update(
            point_combined_rank=1, point_combined_count=combined["point_dc_count"],
            point_combined_annual_cost_wan=round(combined["costs"][SOCIAL], 2),
            best_ac_annual_cost_wan=round(ac_best["costs"][SOCIAL], 2),
            point_combined_static_investment_wan=round(combined["static_total_investment_wan"], 2),
        )
        far_zones = evaluated["far"]["zones"].values()
        feasible_hybrids = [z for z in far_zones if z["candidates"][HYBRID]["feasible"]]
        self.assertGreater(len(feasible_hybrids), 8)
        cheaper_than_dc = [
            z for z in feasible_hybrids if z["candidates"][HYBRID]["costs"][SOCIAL] <
            min(c["costs"][SOCIAL] for c in z["candidates"].values() if c["system_type"] == "DC" and c["feasible"])
        ]
        self.assertEqual(len(cheaper_than_dc), len(feasible_hybrids))
        self.assertFalse(any(
            z["candidates"][HYBRID]["hybrid_split"]["mode"] == "shared_110kv"
            and z["candidates"][HYBRID]["hybrid_split"]["ac_backbone_sequence_id"] == "AC_35_10_04"
            for z in feasible_hybrids
        ))
        gray_hybrids = [z for z in feasible_hybrids if z["decisions"][SOCIAL]["is_gray_zone"]]
        self.assertGreaterEqual(len(gray_hybrids), 3)
        self.assertTrue(any(z["decisions"][SOCIAL]["tier"] == "T1"
                            and any(r["code"] == "point_dc" for r in z["decisions"][SOCIAL]["reasons"])
                            for z in far_zones))
        # 验证 2030–2035 预期降本与光储自消纳情景下，高密核心 110kV 片区自然跨越临界点转为 T2 真合建混联
        future_req = {**request, "dc_converter_cost_scale": 0.85, "gamma_pv": 0.15, "include_breakeven": False}
        future_eval = self.body(self.client.post("/api/evaluate", json=future_req))
        future_t2 = [
            z for z in future_eval["far"]["zones"].values()
            if z["decisions"][SOCIAL]["tier"] == "T2"
            and z["candidates"][HYBRID]["hybrid_split"]["ac_backbone_sequence_id"] in ("AC_110_10_04", "AC_110_20_04")
        ]
        self.assertTrue(any(z["zone"]["peak_load_mw"] / z["zone"]["area_km2"] > 10 for z in future_t2))
        summaries["far"].update(feasible_hybrids=len(feasible_hybrids), cheaper_than_dc=len(cheaper_than_dc),
                                gray_zone_ids=[z["zone"]["zone_id"] for z in gray_hybrids],
                                future_t2_zone_ids=[z["zone"]["zone_id"] for z in future_t2])
        self.assertGreater(evaluated["far"]["dc_penetration"], evaluated["near"]["dc_penetration"])
        tick = perf_counter()
        xlsx = self.client.post("/api/export/excel", json=request)
        self.assertEqual(xlsx.status_code, 200)
        workbook = self.assert_excel(xlsx.content)
        self.assertGreater(workbook[SHEET_NAMES[3]].max_row, 500)
        label = "交流主网 + 点状直流直供（138 处）"
        sheet_rows = list(workbook[SHEET_NAMES[5]].values)
        headers = sheet_rows[1]
        rows = [row for row in sheet_rows[2:] if row[2] == label]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "全社会综合")
        row_map = dict(zip(headers, rows[0]))
        self.assertAlmostEqual(row_map["总年费（万元/年）"], combined["costs"][SOCIAL], delta=1e-8)
        self.assertAlmostEqual(row_map["站点静态初投资（万元）"], combined["static_station_investment_wan"], delta=1e-8)
        self.assertAlmostEqual(row_map["线路静态初投资（万元）"], combined["static_line_investment_wan"], delta=1e-8)
        self.assertAlmostEqual(row_map["跨区联络初投资（万元）"], combined["static_interzone_investment_wan"], delta=1e-8)
        self.assertAlmostEqual(
            fsum((row_map["站点静态初投资（万元）"], row_map["线路静态初投资（万元）"], row_map["跨区联络初投资（万元）"])),
            row_map["静态总投资（万元）"], delta=1e-8,
        )
        docx = self.client.post("/api/export/docx", json=request)
        self.assertEqual(docx.status_code, 200)
        word = self.assert_word(docx.content, expect_hybrid=True)
        self.assertTrue(any(label == row.cells[1].text and row.cells[0].text == "全社会综合"
                            for table in word.tables if len(table.columns) == 9 for row in table.rows))
        print("Hengqin E2E " + json.dumps({
            "parcels": stats["parcel_count"], "grid_count": stats["grid_count"],
            "supply_area_km2": stats["supply_area_km2"], "legend_classified": metadata["legend_stats"]["classified"],
            "preflight_s": round(preflight_elapsed, 2), "analyze_s": round(ingest_elapsed, 2),
            "evaluate_s": round(evaluate_elapsed, 2), "exports_s": round(perf_counter() - tick, 2),
            "end_to_end_s": round(perf_counter() - start, 2),
            **{period: {"penetration": evaluated[period]["dc_penetration"],
                        "area_km2": evaluated[period]["total_area_km2"], "load_mw": evaluated[period]["total_load_mw"],
                        "network_tiers": {p: d["tier"] for p, d in evaluated[period]["decisions"].items()},
                        **summaries[period]}
               for period in ("near", "far")},
        }), flush=True)

    def test_dxf_closed_polygons_and_dwg_guidance(self):
        doc = ezdxf.new()
        space = doc.modelspace()
        doc.layers.new("R2")
        doc.layers.new("E1")
        space.add_lwpolyline([(0, 0), (200, 0), (200, 250), (0, 250)], close=True, dxfattribs={"layer": "R2"})
        space.add_lwpolyline([(210, 0), (260, 0), (260, 200), (210, 200)], close=True, dxfattribs={"layer": "E1"})
        space.add_lwpolyline([(0, 0), (500, 0), (0, 500)], dxfattribs={"layer": "R2"})
        stream = StringIO()
        doc.write(stream)
        files = {
            "file": ("zoning.dxf", stream.getvalue().encode(doc.output_encoding), "application/dxf"),
        }
        preflight = self.body(self.client.post("/api/ingest/plan/preflight", files=files))
        validated = self.body(self.client.post("/api/ingest/plan/dxf", files=files))
        self.assertEqual(preflight["scale"]["source"], "cad_coordinates")
        self.assertEqual(preflight["legend_stats"], validated["legend_stats"])
        self.assertEqual(preflight["registration"], validated["registration"])
        self.assertEqual(len(preflight["registration"]["corners"]), 4)
        self.assertNotIn("planning_request", preflight)
        self.assertEqual(validated["coordinate_system"], "local_metric")
        self.assertEqual(validated["stats"]["parcel_count"], 2)
        self.assertEqual(validated["legend_stats"]["classified"], 2)
        with Image.open(BytesIO(base64.b64decode(validated["preview_base64"]))) as preview:
            self.assertEqual(preview.size, (validated["width_px"], validated["height_px"]))
        self.assertAlmostEqual(validated["stats"]["supply_area_km2"], .05, places=5)
        result = self.body(self.client.post("/api/evaluate", json=validated))
        self.assertAlmostEqual(result["near"]["total_load_mw"], .9, places=4)
        self.assertIn("DXF", self.body(self.client.post("/api/ingest/plan/dxf", files={
            "file": ("zoning.dwg", b"AC1032", "application/octet-stream"),
        }), 422)["detail"])

    def test_raster_upload_and_affine_overlay(self):
        image = Image.new("RGB", (320, 200), "white")
        ImageDraw.Draw(image).rectangle((80, 55, 200, 140), fill=(220, 35, 60))
        for suffix in ("png", "jpeg"):
            with self.subTest(suffix=suffix):
                stream = BytesIO()
                image.save(stream, format=suffix)
                options = {"registration": {"m_per_pixel": 1, "center_lon": 113.5, "center_lat": 22.1,
                                            "rotation_deg": 15, "opacity": .4},
                           "color_rules": [{"land_code": "B2", "rgb": [220, 35, 60]}]}
                result = self.body(self.client.post("/api/ingest/plan/analyze", data={"options": json.dumps(options)},
                                                   files={"file": (f"plan.{suffix}", stream.getvalue(), f"image/{suffix}")}))
                self.assertEqual(result["stats"]["parcel_count"], 1)
                self.assertEqual(result["scale"]["source"], "manual_affine")
                self.assertEqual(result["registration"]["opacity"], .4)
                self.assertEqual(len(result["registration"]["corners"]), 4)
                self.assertEqual(result["parcels"]["features"][0]["properties"]["land_code"], "B2")

        geometry = shape({"type": "Point", "coordinates": [103, 60]})
        transform = pixel_transform(200, 120, m_per_pixel=2, rotation_deg=15)
        self.assertLess(geometry.distance(transform.to_pixel(transform.to_geo(geometry))), 1e-6)


class M2UpstreamTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.secret = "fixture-key/%+"

    @staticmethod
    def upstream_response(body, content_type="application/json"):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {"Content-Type": content_type}
        response.read.return_value = body if isinstance(body, bytes) else json.dumps(body).encode()
        return response

    @patch("backend.ingest.tianditu_proxy.ProxyHandler", wraps=ProxyHandler)
    @patch("backend.ingest.tianditu_proxy.build_opener")
    def test_tianditu_direct_gateway_wkt_legacy_search_tile_and_check(self, opener, proxy):
        polygon = "POLYGON ((113 22, 113.1 22, 113.1 22.1, 113 22))"
        multi = "MULTIPOLYGON (((113 22, 113.1 22, 113.1 22.1, 113 22)))"

        def answer(request, *, timeout):
            self.assertEqual(request.get_header("User-agent"), "TiandituServerProxy/1.0")
            self.assertNotIn("Mozilla/5.0", request.get_header("User-agent"))
            parts = urlsplit(request.full_url)
            self.assertEqual(parse_qs(parts.query)["tk"], [self.secret])
            if parts.path == "/v2/administrative":
                self.assertEqual(parts.netloc, "api.tianditu.gov.cn")
                self.assertEqual(parts.scheme, "https")
                params = parse_qs(parts.query)
                self.assertEqual({k: params[k] for k in ("childLevel", "extensions")},
                                 {"childLevel": ["0"], "extensions": ["true"]})
                self.assertIn(params["keyword"][0], {"横琴", "珠海市"})
                return self.upstream_response({"data": {"district": [
                    {"name": "横琴", "center": {"lng": 113.5, "lat": 22.1}, "boundary": polygon},
                    {"name": "分块", "boundary": multi},
                    {"name": "旧接口", "points": [{"region": "113,22;113.1,22;113.1,22.1"}]},
                ]}})
            if parts.path == "/v2/search":
                self.assertEqual(json.loads(parse_qs(parts.query)["postStr"][0])["keyWord"], "横琴")
                return self.upstream_response({"pois": [{"name": "横琴站", "lonlat": "113.55,22.11"}]})
            self.assertTrue(parts.path.endswith("/vec_w/wmts"))
            return self.upstream_response(b"tile-response", "image/png")

        opener.return_value.open.side_effect = answer
        district = self.client.get("/api/tianditu/administrative", params={"keyword": "横琴", "tk": self.secret})
        self.assertEqual(district.status_code, 200)
        items = district.json()["items"]
        self.assertEqual(items[0]["coordinate"], [113.5, 22.1])
        self.assertEqual([i["boundary"]["type"] for i in items], ["Polygon", "MultiPolygon", "Polygon"])
        self.assertTrue(all(shape(i["boundary"]).is_valid for i in items))
        response = self.client.get("/api/tianditu/search", params={"q": "横琴", "tk": self.secret})
        self.assertIn("横琴站", [i["name"] for i in response.json()["items"]])
        tile = self.client.get("/api/tianditu/tile", params={"layer": "vec", "z": 11, "x": 1669, "y": 894, "tk": self.secret})
        self.assertEqual((tile.status_code, tile.content, tile.headers["content-type"]), (200, b"tile-response", "image/png"))
        check = self.client.get("/api/tianditu/check", params={"tk": self.secret})
        self.assertTrue(check.json()["ok"])
        self.assertEqual(len(proxy.call_args_list), 6)
        self.assertEqual(proxy.call_count, opener.call_count)
        for call in proxy.call_args_list:
            self.assertEqual((call.args, call.kwargs), (({},), {}))

    @patch("backend.ingest.tianditu_proxy.build_opener")
    def test_tianditu_errors_and_access_logs_redact_keys(self, opener):
        def fail(request, timeout):
            data = BytesIO(json.dumps({"message": "invalid key " + self.secret + " " + request.full_url}).encode())
            raise HTTPError(request.full_url, 403, "forbidden", {}, data)

        opener.return_value.open.side_effect = fail
        response = self.client.get("/api/tianditu/administrative", params={"keyword": "横琴", "tk": self.secret})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(self.secret, response.text)
        self.assertNotIn("fixture-key", response.text)
        self.assertIn("***", response.text)
        logger = logging.getLogger("uvicorn.access")
        with self.assertLogs(logger, level="INFO") as traces:
            logger.info('%s - "%s %s HTTP/%s" %s', "localhost", "GET", "/api/tianditu/check?tk=" + self.secret, "1.1", 403)
        self.assertNotIn(self.secret, traces.output[0])

    @patch("backend.ingest.llm_vision.httpx.post")
    def test_llm_probe_auth_image_contents_and_secret_handling(self, post):
        config = {"base_url": "https://model.example/v1", "model": "test-vision", "api_key": self.secret}
        url = "https://model.example/v1/chat/completions"
        post.return_value = httpx.Response(200, json={"choices": [{"message": {"content": "BLUE"}}]},
                                           request=httpx.Request("POST", url))
        reply = self.client.post("/api/ingest/llm/test", json=config)
        self.assertEqual(reply.status_code, 200)
        self.assertTrue(reply.json()["multimodal_supported"])
        self.assertEqual(post.call_args.args, (url,))
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], f"Bearer {self.secret}")
        data_url = post.call_args.kwargs["json"]["messages"][0]["content"][1]["image_url"]["url"]
        self.assertTrue(data_url.startswith("data:image/png;base64,"))
        with Image.open(BytesIO(base64.b64decode(data_url.split(",", 1)[1]))) as image:
            self.assertEqual((image.size, image.format), ((64, 64), "PNG"))
            self.assertNotEqual(image.getpixel((32, 32)), image.getpixel((0, 0)))
        post.return_value = httpx.Response(401, json={"error": self.secret}, request=httpx.Request("POST", url))
        failure = self.client.post("/api/ingest/llm/test", json=config)
        self.assertEqual(failure.status_code, 502)
        self.assertIn("鉴权", failure.text)
        self.assertNotIn(self.secret, failure.text)
        invalid = self.client.post("/api/ingest/llm/test", json={**config, "base_url": "file:///test"})
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn(self.secret, invalid.text)

    @patch("backend.ingest.llm_vision.httpx.post")
    def test_llm_assisted_plan_fills_unclassified_swatch(self, post):
        image = Image.new("RGB", (640, 450), "white")
        draw = ImageDraw.Draw(image)
        colors = [(219, 32, 57), (130, 230, 43), (73, 143, 204), (235, 173, 35)]
        for i, color in enumerate(colors):
            x = 60 + i * 125
            draw.rectangle((x, 385, x + 42, 401), fill=color, outline="black")
        draw.rectangle((150, 80, 330, 200), fill=colors[0])
        stream = BytesIO()
        image.save(stream, format="PNG")
        url = "https://model.example/v1/chat/completions"
        post.return_value = httpx.Response(200, json={"choices": [{"message": {"content": '{"1":"B2"}'}}]},
                                           request=httpx.Request("POST", url))
        response = self.client.post("/api/ingest/plan/analyze-llm",
                                    files={"file": ("legend.png", stream.getvalue(), "image/png")}, data={
                                        "options": json.dumps({"registration": {"m_per_pixel": 2}}),
                                        "llm": json.dumps({"base_url": "https://model.example/v1", "model": "test-vision",
                                                           "api_key": self.secret}),
                                    })
        self.assertEqual(response.status_code, 200, response.text[:1800])
        self.assertEqual(response.json()["llm"], {"ok": True, "classified": 1})
        self.assertEqual(response.json()["stats"]["parcel_count"], 1)
        self.assertEqual(response.json()["parcels"]["features"][0]["properties"]["land_code"], "B2")
        self.assertNotIn(self.secret, response.text)


if __name__ == "__main__":
    unittest.main()
