"""M1 黄金回归、物理守恒和统一计算入口实测。"""

import json
import re
import unittest
from math import dist, fsum
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from shapely.geometry import box

from backend.core.finance import capital_recovery_factor, max_loss_hours
from backend.core.hybrid_solver import hybrid_networks
from backend.core import multi_zone, single_zone
from backend.core.judge import assess_tier
from backend.core.layer_solvers import ACLayerSolver
from backend.core.multi_zone import clear_horizon_cache, evaluate_horizon, evaluate_multi_zone, prepared_horizon_zones
from backend.core.point_dc import evaluate_point_dc_recommendations
from backend.core.projection import LocalProjection, edge_distance, minimum_spanning_edges
from backend.core.schemas import (
    AnnualCostComponents, GridInput, HYBRID, LOAD_ITEMS, PERSPECTIVES,
    ParcelInput, PlanningRequest, SubZoneInput,
)
from backend.core.sensitivity import run_1d_load_density_sensitivity, run_2d_phase_diagram
from backend.core.single_zone import (
    compute_existing_retrofit_cost, evaluate_candidates, evaluate_single_zone,
)
from backend.core.spec_loader import default_spec, get_default_benchmark_request, normalize_code
from backend.core.whitebox_load import calculate_parcel, prepare_zones

ROOT = Path(__file__).resolve().parents[2]
SOCIAL, UTILITY, FINANCIAL = PERSPECTIVES
PROJECTION = LocalProjection((113.5, 22.1))


def rectangle(x, y, width, height):
    return PROJECTION.unproject(box(x, y, x + width, y + height))


def parcel(code, *, parcel_id=None, load_kw=None, geometry=None, **properties):
    return ParcelInput(
        id=parcel_id or code, land_code=code, total_load_kw=load_kw, geometry=geometry, **properties,
    )


def synthetic(scattered=False, p=6, nature="new", gamma=0):
    size = 5500
    parcels = []
    for i, code in enumerate(("B42", "U15", "M0")):
        x, y = (i * size * .32, size * .05) if scattered else ((0, 150, 375)[i], 40)
        parcels.append(parcel(code, load_kw=p * 1000, geometry=rectangle(x, y, 150, 150)))
    parcels.extend([
        parcel("H14", load_kw=4.5 * p * 1000, geometry=rectangle(200, size * .7, 170, 200)),
        parcel("R2", load_kw=p * 1000, geometry=rectangle(400, size * .7, 170, 200)),
    ])
    return PlanningRequest(
        grids=[GridInput(zone_id="test", geometry=rectangle(-20, -20, size, size),
                         laying_mode="cable", planning_nature=nature)],
        parcels=parcels, include_breakeven=False, gamma_pv=gamma,
    )


def test_request(**changes):
    return PlanningRequest(grids=[GridInput(zone_id="test", area_km2=1)], **changes)


class M1CoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = default_spec()
        cls.word = json.loads((ROOT / "fixtures/word-parameters.json").read_text(encoding="utf-8"))
        cls.reference = (ROOT / "fixtures/ref/heatmap_landuseCatalog.ts").read_text(encoding="utf-8")
        cls.compact = evaluate_horizon(synthetic(), "far")
        cls.scattered = evaluate_horizon(synthetic(scattered=True), "far")

    def check_ledger(self, cost):
        for name in PERSPECTIVES:
            with self.subTest(perspective=name):
                components = cost.components(name)
                values = [getattr(components, key) for key in AnnualCostComponents.model_fields]
                self.assertAlmostEqual(fsum(values), getattr(cost, name), delta=1e-8)
                self.assertAlmostEqual(components.breakdown_6d.total_wan_yr, getattr(cost, name), delta=1e-8)
        self.assertAlmostEqual(cost.utility_with_rel_wan_yr - cost.utility_financial_wan_yr,
                               cost.social.reliability_wan_yr, delta=1e-8)
        self.assertAlmostEqual(cost.social_total_wan_yr - cost.utility_with_rel_wan_yr,
                               cost.social.interface_wan_yr + cost.social.pv_inverter_wan_yr + cost.social.pv_loss_wan_yr,
                               delta=1e-8)

    def test_contract_and_all_31_single_prototypes(self):
        self.assertEqual((len(self.kb.landuses), len(self.kb.prototypes), len(self.kb.mixed_groups)), (63, 31, 8))
        self.assertEqual((len(self.kb.conductor_library), len(self.kb.sequences)), (8, 5))
        raw = json.loads((ROOT / "fixtures/ref/v8_knowledge_base.json").read_text(encoding="utf-8"))
        for key, conductor in raw["conductor_library"].items():
            self.assertEqual(self.kb.model_dump()["conductor_library"][key], conductor)
        for key, value in raw["code_aliases"].items():
            self.assertEqual(self.kb.code_aliases[key], value)
        self.assertEqual(normalize_code(" １２０４ "), "S41")
        self.assertEqual(normalize_code("城市道路"), "ROAD")
        self.assertEqual(normalize_code("A1", "文化设施"), "A2")
        self.assertEqual(normalize_code("S42 ＋ S41"), "S41+S42")
        data = re.findall(
            r"prototype\((\d+), '([^']+)', (\[[^\]]+\]|NO_LOAD), (\[[^\]]+\]|ZERO), "
            r"(\[[^\]]+\]|ZERO)(?:, '(\w+)')?\)", self.reference,
        )
        self.assertEqual(len(data), 31)
        expected_count = 0
        for index, codes, weights, near, far, status in data:
            status = status or "active"
            word = self.word["single"][int(index)]
            weights = json.loads(weights) if weights != "NO_LOAD" else [0, 0, 0, 0, 100]
            if status == "active":
                self.assertEqual(weights, [int(re.match(r"\d+", s.strip())[0]) for s in word[2].split("/")])
            for code in codes.split():
                for i, (horizon, alpha) in enumerate((("near", near), ("far", far))):
                    with self.subTest(code=code, horizon=horizon):
                        result = calculate_parcel(parcel(code, area_m2=1e6), test_request(), horizon, self.kb)
                        self.assertEqual(result.status, status)
                        if status in ("excluded", "pending"):
                            self.assertIsNone(result.dc_penetration)
                            self.assertEqual(result.total_load_mw, 0)
                            continue
                        vector = json.loads(alpha) if alpha != "ZERO" else [0] * 5
                        if code == "U31" and horizon == "far":
                            vector[-1] = 2.5
                        exact = fsum(w * a / 10000 for w, a in zip(weights, vector))
                        self.assertAlmostEqual(result.dc_penetration, exact, delta=1e-4)
                        if code == "U31" and horizon == "far":
                            self.assertIn("≤15%", word[-1])
                            self.assertLessEqual(result.dc_penetration, .15)
                        else:
                            # Word publishes whole-percent recommendations. The TS
                            # coefficients above provide the unrounded regression.
                            self.assertAlmostEqual(result.dc_penetration, int(re.match(r"\d+", word[3 + i])[0]) / 100, delta=.005)
                        if status == "active":
                            self.assertEqual(set(result.parts[0].weights), set(LOAD_ITEMS))
                            for j, key in enumerate(LOAD_ITEMS):
                                self.assertAlmostEqual(result.parts[0].weights[key], weights[j] / 100, delta=1e-12)
                                self.assertAlmostEqual(result.parts[0].alpha[key], vector[j] / 100, delta=1e-12)
                expected_count += 1
        self.assertEqual(expected_count, 54)
        invalid = self.kb.model_dump()
        invalid["landuses"]["B42"]["density"].pop("gb50293_raw")
        with self.assertRaises(ValidationError):
            type(self.kb).model_validate(invalid)

    def test_all_8_mixed_groups_effective_weights(self):
        groups = re.findall(r"mix\((\d+), '([^']+)', '[^']+', \{([^}]*)\}", self.reference)
        self.assertEqual(len(groups), 8)
        for index, codes, expression in groups:
            expected = self.word["mixed"][int(index)]
            shares = {code: float(value) for code, value in re.findall(r"(\w+):\s*([.\d]+)", expression)}
            for mixed_code in codes.split():
                components = shares or dict.fromkeys(mixed_code.split("+"), .5)
                for i, horizon in enumerate(("near", "far")):
                    for cooling in (False, True):
                        with self.subTest(code=mixed_code, horizon=horizon, cooling=cooling):
                            settings = test_request(district_cooling=cooling)
                            mix = calculate_parcel(parcel(mixed_code, load_kw=1000, area_m2=1e6), settings, horizon, self.kb)
                            singles = {
                                code: calculate_parcel(parcel(code, load_kw=1000, area_m2=1e6), settings, horizon, self.kb)
                                for code in components
                            }
                            load = fsum(components[c] * x.total_load_mw for c, x in singles.items())
                            dc = fsum(components[c] * x.dc_load_mw for c, x in singles.items())
                            self.assertAlmostEqual(mix.total_load_mw, load, delta=1e-10)
                            self.assertAlmostEqual(mix.dc_penetration, dc / load, delta=1e-4)
                            self.assertAlmostEqual(fsum(x.dc_load_mw for x in mix.parts), mix.dc_load_mw, delta=1e-10)
                            if not cooling:
                                self.assertAlmostEqual(mix.dc_penetration, int(expected[3+i].strip("%")) / 100, delta=.005)

    def test_b2_cooling_factors_and_nearest_same_zone_transfer(self):
        building = parcel("B2", load_kw=9000, geometry=rectangle(0, 0, 120, 100), zone_id="test")
        near_station = parcel("U14", parcel_id="local", load_kw=1000,
                              geometry=rectangle(220, 0, 80, 100), zone_id="test")
        far_station = parcel("U14", parcel_id="far", load_kw=1000,
                             geometry=rectangle(600, 0, 80, 100), zone_id="test")
        outside = parcel("U14", parcel_id="other", load_kw=1000,
                         geometry=rectangle(122, 0, 80, 100), zone_id="other")
        settings = PlanningRequest(
            grids=[GridInput(zone_id="test", area_km2=1, coincidence_factor=.8),
                   GridInput(zone_id="other", area_km2=1)],
            parcels=[building, outside, far_station, near_station], district_cooling=True,
        )
        for horizon, eta in (("near", .1823), ("far", .6197)):
            zones, _, _ = prepare_zones(settings, horizon, self.kb)
            results = {p.id: p for z in zones for p in z.parcels}
            b = results["B2"]
            original = calculate_parcel(building, test_request(), horizon, self.kb)
            self.assertAlmostEqual(1 - b.total_load_mw / original.total_load_mw, .3556, delta=1e-4)
            self.assertAlmostEqual(b.dc_penetration, eta, delta=1e-4)
            for item in ("EV", "IT", "LT", "OT"):
                self.assertAlmostEqual(b.parts[0].weights[item] * b.total_load_mw,
                                       original.parts[0].weights[item] * original.total_load_mw, delta=1e-10)
            self.assertAlmostEqual(results["local"].cooling_received_mw, 3.2, delta=1e-10)
            self.assertAlmostEqual(results["local"].total_load_mw, 4.2, delta=1e-10)
            self.assertAlmostEqual(results["local"].dc_load_mw, 4.2 * results["local"].dc_penetration, delta=1e-10)
            self.assertEqual(results["far"].cooling_received_mw, results["other"].cooling_received_mw)
            self.assertEqual(results["other"].cooling_received_mw, 0)
            self.assertAlmostEqual(fsum(r.total_load_mw for r in results.values()), 12)
            self.assertAlmostEqual(zones[0].peak_load_mw, 11 * .8)
        unmatched = settings.model_copy(update={"parcels": [building, outside]})
        rows, _, _ = prepare_zones(unmatched, "far", self.kb)
        self.assertAlmostEqual(rows[0].parcels[0].total_load_mw, 9)
        self.assertAlmostEqual(rows[0].parcels[0].cooling_unassigned_mw, 3.2)

    def test_fire_zero_excluded_and_h6_policy(self):
        req = test_request(scenario="optimistic")
        fire = calculate_parcel(parcel("U31", area_m2=1e6), req, "far", self.kb)
        self.assertEqual(fire.parts[0].alpha["OT"], .025)
        self.assertLessEqual(fire.dc_penetration, .15)
        manual = calculate_parcel(parcel("U31", area_m2=1e6, custom_dc_penetration=.3), req, "far", self.kb)
        self.assertEqual(manual.dc_penetration, .3)
        mixed = calculate_parcel(parcel("U31+B42", area_m2=1e6), req, "far", self.kb)
        fire_part = next(p for p in mixed.parts if p.code == "U31")
        self.assertLessEqual(fire_part.dc_load_mw / fire_part.total_load_mw, .15 + 1e-12)
        self.assertAlmostEqual(fsum(p.dc_load_mw for p in mixed.parts), mixed.dc_load_mw)
        excluded = calculate_parcel(parcel("U12", load_kw=1000), req, "far", self.kb)
        self.assertEqual((excluded.status, excluded.dc_penetration, excluded.total_load_mw, excluded.is_void_barrier),
                         ("excluded", None, 0, False))
        for code in ("A7", "G2", "E1", "E2", "E9"):
            zero = calculate_parcel(parcel(code, load_kw=1000), req, "far", self.kb)
            self.assertEqual((zero.status, zero.dc_penetration, zero.total_load_mw), ("zero", 0, 0))
            self.assertEqual(zero.is_void_barrier, code != "A7")
        rows = [parcel("B42", load_kw=2000, area_m2=10000), parcel("H6", area_m2=5000)]
        zones, _, _ = prepare_zones(test_request(parcels=rows), "far", self.kb)
        self.assertEqual(zones[0].peak_load_mw, 2)
        zones, _, _ = prepare_zones(test_request(parcels=rows, h6_policy="zone_mean"), "far", self.kb)
        self.assertAlmostEqual(zones[0].peak_load_mw, 3)
        self.assertEqual(zones[0].parcels[1].load_source, "zone_mean")
        self.assertAlmostEqual(zones[0].parcels[0].dc_penetration, zones[0].parcels[1].dc_penetration)
        h6 = calculate_parcel(parcel("H6", area_m2=1e4, custom_total_load_kw=75, custom_dc_penetration=.3),
                              req, "far", self.kb)
        self.assertEqual((h6.status, h6.load_source, h6.total_load_mw, h6.dc_penetration), ("active", "manual", .075, .3))

    def test_load_source_precedence_units_and_density_presets(self):
        for properties, source, power in (
            (dict(custom_total_load_kw=0, load_kw=400, load_density_mw_km2=30), "manual", 0),
            (dict(load_kw=400, load_density_mw_km2=30), "platform_load", .4),
            (dict(load_density_mw_km2=30, load_density_kw_m2=.009), "platform_density", .3),
            (dict(load_density_kw_m2=.03), "platform_density", .3),
            (dict(load_density_w_m2=30), "platform_density", .3),
            ({}, "catalog_density", .1),
        ):
            with self.subTest(source=source, properties=properties):
                p = calculate_parcel(parcel("S41", area_m2=10000, **properties),
                                     test_request(density_preset="gb50293_ev_adjusted"), "near", self.kb)
                self.assertEqual(p.load_source, source)
                self.assertAlmostEqual(p.total_load_mw, power)
        expected = {"S4": 10, "S41": 10, "S42": 6, "B42": 45, "U15": 25, "S2": 12, "S3": 20, "U14": 18, "R2": 2.5}
        for code, density in expected.items():
            p = calculate_parcel(parcel(code, area_m2=1e6), test_request(density_preset="gb50293_ev_adjusted"), "near", self.kb)
            self.assertEqual(p.total_load_mw, density)
        historic = calculate_parcel(parcel("S41", area_m2=1e6), test_request(density_preset="gb50293_raw"), "near", self.kb)
        self.assertAlmostEqual(historic.total_load_mw, .225, delta=1e-12)
        source = json.loads((ROOT / "fixtures/ref/heatmap_v8Reference.json").read_text(encoding="utf-8"))
        for code, entry in self.kb.landuses.items():
            row = source["densityRows"].get(code)
            if row:
                self.assertAlmostEqual(entry.density["v8_high_intensity"], row["high"], delta=1e-12)

    def test_projection_mst_and_grid_intersection(self):
        # The equatorial arc of one degree on CGCS2000 equals a π/180.
        self.assertAlmostEqual(LocalProjection((0, 0)).forward(1, 0)[0], 111319.490793, delta=.001)
        point = (1300, 3500)
        self.assertLess(dist(PROJECTION.forward(*PROJECTION.inverse(*point)), point), 1e-5)
        shapes = {"a": box(0, 0, 100, 100), "b": box(100, 0, 200, 100), "c": box(260, 0, 360, 100)}
        mst = minimum_spanning_edges(shapes, PROJECTION)
        self.assertEqual([e.distance_m for e in mst], [0, 60])
        self.assertEqual(edge_distance(shapes["a"], shapes["b"]), 0)
        self.assertEqual(edge_distance(shapes["a"], shapes["c"]), 160)
        for edge in mst:
            self.assertAlmostEqual(dist(*edge.coordinates_m), edge.distance_m, delta=1e-10)
        shared = parcel("R2", load_kw=3000, geometry=rectangle(0, 0, 300, 100))
        manual = parcel("B42", load_kw=1000, geometry=rectangle(150, 125, 30, 30), zone_id="left")
        inputs = PlanningRequest(
            grids=[
                GridInput(zone_id="left", geometry=rectangle(0, 0, 100, 200), coincidence_factor=.8),
                GridInput(zone_id="right", geometry=rectangle(100, 0, 120, 200)),
            ], parcels=[shared, manual], include_breakeven=False,
        )
        result = evaluate_horizon(inputs, "far", self.kb)
        left, right = (result.zones[k].zone for k in ("left", "right"))
        self.assertAlmostEqual(left.peak_load_mw, 1.6, delta=1e-7)
        self.assertAlmostEqual(right.peak_load_mw, 1.2, delta=1e-7)
        self.assertAlmostEqual(result.unassigned_parcels[0].total_load_mw, .8, delta=1e-7)
        self.assertAlmostEqual(left.parcels[0].total_load_mw + right.parcels[0].total_load_mw
                               + result.unassigned_parcels[0].total_load_mw, 3, delta=1e-7)
        self.assertAlmostEqual(result.links[0].void_distance_km, 0, delta=1e-6)
        self.assertEqual(result.links[0].geometry.kind, "inter_zone")
        self.check_ledger(result.best_unified[SOCIAL].costs)

    def test_same_penetration_compact_t2_and_scattered_t1(self):
        compact, scattered = (result.zones["test"] for result in (self.compact, self.scattered))
        self.assertAlmostEqual(compact.zone.dc_penetration, scattered.zone.dc_penetration, delta=1e-10)
        self.assertTrue(.35 <= compact.zone.dc_penetration <= .45)
        self.assertEqual((compact.decisions[SOCIAL].tier, compact.decisions[SOCIAL].best_sequence_id), ("T2", HYBRID))
        self.assertEqual(scattered.decisions[SOCIAL].tier, "T1")
        self.assertTrue(scattered.decisions[SOCIAL].industry_threshold_conflict)
        self.assertTrue(scattered.decisions[SOCIAL].reasons)
        hybrid = compact.candidates[HYBRID]
        detail = hybrid.hybrid_split
        self.assertEqual(set(detail.dc_parcel_ids), {"B42", "U15", "M0"})
        self.assertTrue(any(set(cluster) == {"B42", "U15"} for cluster in detail.cluster_parcel_ids))
        self.assertEqual(len(detail.mst_edges), 1)
        self.assertAlmostEqual(detail.mst_edges[0].distance_m, 75, delta=.01)
        self.assertGreater(detail.lead_edge.distance_m, 0)
        self.assertGreater(scattered.candidates[HYBRID].hybrid_split.trunk.length_km, detail.trunk.length_km)
        for edge in [detail.mst_edges[0], detail.lead_edge]:
            self.assertAlmostEqual(dist(*edge.coordinates_m), edge.distance_m, delta=1e-8)
            proj = LocalProjection(detail.projection_origin_lonlat)
            for ll, xy in zip(edge.coordinates_lonlat, edge.coordinates_m):
                self.assertLess(dist(proj.forward(*ll), xy), 1e-5)

    def test_shared_110kv_dual_bus_conservation_and_dedicated_comparison(self):
        request = synthetic(p=3).model_copy(update={"coincidence_factor": .9})
        zone_result = evaluate_horizon(request, "far", self.kb).zones["test"]
        result = zone_result.candidates[HYBRID]
        zone = zone_result.zone
        detail, main, vsc = result.hybrid_split, result.layers[0], result.layers[-2]
        self.assertEqual(detail.mode, "shared_110kv")
        self.assertIn(detail.ac_backbone_sequence_id, ("AC_110_10_04", "AC_110_20_04"))
        self.assertFalse(any(
            n.detail.mode == "shared_110kv" and n.detail.ac_backbone_sequence_id == "AC_35_10_04"
            for n in hybrid_networks(zone, request, self.kb)
        ))
        self.assertEqual(detail.a_ac_km2, zone.area_km2)
        self.assertEqual(detail.lambda_dc_sub, 1)
        core_dc = fsum(p.dc_load_mw for p in zone.parcels if p.id in detail.dc_parcel_ids)
        self.assertAlmostEqual(detail.p_dc_sub_mw, .9 * core_dc, delta=1e-10)
        self.assertAlmostEqual(detail.p_ac_sub_mw + detail.p_dc_sub_mw, zone.peak_load_mw, delta=1e-10)
        self.assertAlmostEqual(detail.p_ac_sub_mw * detail.lambda_ac_sub + detail.p_dc_sub_mw,
                               zone.peak_load_mw * zone.dc_penetration, delta=1e-10)
        self.assertAlmostEqual(result.costs.social.interface_wan_yr,
                               detail.p_ac_sub_mw * detail.lambda_ac_sub
                               * self.kb.terminal_interface.ac_bus_dc_load_rectifier_wan_per_mw_yr, delta=1e-10)
        self.assertAlmostEqual(detail.p_110_total, detail.p_ac_110kv + detail.p_dc_110kv, delta=1e-10)
        self.assertAlmostEqual(main.station_load_mw + main.station_loss_mw, detail.p_ac_110kv, delta=1e-10)
        self.assertAlmostEqual(main.feeder_load_mw + main.feeder_loss_mw, main.station_load_mw, delta=1e-10)
        self.assertAlmostEqual(vsc.station_load_mw, detail.p_dc_mv_mw + vsc.feeder_loss_mw + detail.trunk.peak_loss_mw, delta=1e-10)
        self.assertAlmostEqual(vsc.station_load_mw + vsc.station_loss_mw, detail.p_dc_110kv, delta=1e-10)
        self.assertAlmostEqual(result.traces[0].result_value, detail.p_110_total, delta=1e-10)
        self.assertEqual(result.traces[0].step_name, "110kV 受电功率守恒")
        self.assertEqual(len([layer for layer in result.layers if layer.system_type == "DC"]), 2)
        self.assertTrue(all(audit.passed for layer in result.layers for audit in layer.audits))
        self.assertTrue(all(a.passed for a in detail.trunk.audits))
        self.assertLessEqual(detail.trunk.voltage_drop_pct, 5.5)
        conductor = next(c for c in self.kb.conductor_library["DC_20kV_LL"]["cable"]
                         if c.section_mm2 == detail.trunk.section_mm2)
        trunk = detail.trunk
        expected_loss = (trunk.circuits * 2 * self.kb.macro_defaults.gamma_loss
                         * (trunk.feeder_power_mw / 20)**2 * conductor.r0_ohm_per_km * trunk.length_km)
        self.assertAlmostEqual(trunk.peak_loss_mw, expected_loss, delta=1e-10)
        mix = self.kb.mix_penalty_defaults
        dc_investment = fsum(layer.equip_investment_wan for layer in result.layers if layer.system_type == "DC")
        self.assertAlmostEqual(detail.local_mix_wan_yr, (dc_investment + trunk.investment_wan) * (
            mix.inventory_holding_rate * mix.spare_ratio_dc + mix.extra_om_rate_dc), delta=1e-10)
        req = synthetic(p=9)
        overlap = evaluate_horizon(req, "far", self.kb).zones["test"]
        variants = hybrid_networks(overlap.zone, req, self.kb)
        self.assertEqual({r.detail.mode for r in variants}, {"shared_110kv", "dedicated_110kv"})
        self.assertTrue(any(r.detail.mode == "dedicated_110kv" and all(layer.feasible for layer in r.layers) for r in variants))
        self.assertEqual(overlap.candidates[HYBRID].hybrid_split.mode, "shared_110kv")
        large = evaluate_horizon(synthetic(p=70), "far", self.kb).zones["test"].candidates[HYBRID]
        self.assertTrue(large.feasible)
        self.assertEqual(large.hybrid_split.mode, "dedicated_110kv")
        self.assertGreater(large.hybrid_split.p_dc_sub_mw, 150)
        self.assertEqual(large.hybrid_split.p_110_total, large.upstream_load_mw)

    def test_threshold_conflict_reasons(self):
        ac = assess_tier(UTILITY, .3, "example", "AC", 10000, 11234, self.kb,
                         density=8, link_km=3, mix_penalty=45)
        self.assertTrue(ac.industry_threshold_conflict)
        self.assertEqual([r.code for r in ac.reasons], [
            "ac_economic_advantage", "mixed_standard", "spatial_trunk", "load_density", "grid_perspective",
        ])
        self.assertEqual(ac.reasons[0].message, "最优可行含直流方案比最优交流方案每年多花约 1,234.00 万元（高 12.3%）。")
        self.assertIn("用户侧省下的末端整流器费用", ac.reasons[-1].message)
        for cost, text in [(100, "基本持平"), (None, "供电半径、压降")]:
            case = assess_tier(SOCIAL, .4, "example", "AC", 100, cost, self.kb)
            self.assertIn(text, case.reasons[0].message)
        dc = assess_tier(SOCIAL, .29, HYBRID, "HYBRID", 200, 180, self.kb, hybrid_mode="shared_110kv")
        self.assertTrue(dc.industry_threshold_conflict)
        self.assertEqual([r.code for r in dc.reasons], ["dc_economic_advantage", "dc_core"])
        self.assertIn("年省约 20.00 万元（低 10.0%）", dc.reasons[0].message)
        self.assertIn("集中连片", dc.reasons[1].message)

    def test_point_dc_2mw_economics_thresholds_and_breakeven(self):
        request = test_request(coincidence_factor=.6)
        inputs = [
            parcel(code, load_kw=2000, geometry=rectangle(i * 150, 0, 100, 100),
                   custom_dc_penetration=1 if code in ("B42", "U15") else None)
            for i, code in enumerate(("B42", "U15", "G1", "G3", "ROAD", "E1"))
        ]
        inputs.extend([
            parcel("B42", parcel_id="rigid", load_kw=160),
            parcel("U15", parcel_id="below-rigid", load_kw=140),
            parcel("B2", parcel_id="below-general", load_kw=250),
        ])
        parcels = [calculate_parcel(row, request, "far", self.kb) for row in inputs]
        zone = SubZoneInput(zone_id="test", area_km2=1, peak_load_mw=10, dc_penetration=.1, parcels=parcels)
        points = evaluate_point_dc_recommendations(zone, request, self.kb)
        self.assertEqual({point.parcel_id for point in points}, {"B42", "U15", "rigid"})
        self.assertEqual(points, sorted(points, key=lambda point: point.costs_by_perspective[SOCIAL].saving_wan_yr,
                                        reverse=True))
        macro = self.kb.macro_defaults
        r, ce, hours = macro.discount_rate, macro.electricity_price_yuan_per_kwh, macro.t_max_hours_default
        tau = max_loss_hours(hours)
        pv = request.model_copy(update={"gamma_pv": .2})
        with_pv = {point.parcel_id: point for point in evaluate_point_dc_recommendations(zone, pv, self.kb)}
        for point in points[:2]:
            self.assertIn(point.code, ("B42", "U15"))
            load = point.dc_load_mw
            self.assertEqual(point.total_load_mw, 2)
            self.assertEqual(load, 2)
            self.assertIsNotNone(point.center_lonlat)
            self.assertEqual(point.ac_equipment.installed_capacity_mva, 3)
            self.assertEqual(point.point_dc_equipment.installed_capacity_mva, 3)
            ac_cost = ((24 * load / 2 + 28 * 3) * (capital_recovery_factor(r, 25) + .025)
                       + .1 * ce * (3 * .00115 * macro.tau0_hours + 3 * .0085 * (load / (.92 * 3))**2 * tau))
            dc_loss = .1 * ce * (.002 * 3 * macro.tau0_hours + .0062 * load * hours + .0032 * load**2 / 3 * tau)
            dc_rate = capital_recovery_factor(r, 20) + .028
            dc_cost = (18 + 48 * 3) * dc_rate + dc_loss
            for perspective, comparison in point.costs_by_perspective.items():
                expected_ac = ac_cost + (24.5 * load if perspective == SOCIAL else 0)
                self.assertAlmostEqual(comparison.ac_cost_wan_yr, expected_ac, delta=1e-8)
                self.assertAlmostEqual(comparison.point_dc_cost_wan_yr, dc_cost, delta=1e-8)
                self.assertAlmostEqual(comparison.saving_wan_yr, expected_ac - dc_cost, delta=1e-8)
                self.assertAlmostEqual(comparison.saving_pct, 100 * (expected_ac - dc_cost) / expected_ac, delta=1e-8)
                self.assertAlmostEqual(comparison.breakeven_dc_cost_scale * 48 * 3 * dc_rate + 18 * dc_rate + dc_loss,
                                       expected_ac, delta=1e-8)
                self.assertEqual(comparison.recommended, perspective == SOCIAL)
            self.assertGreater(point.costs_by_perspective[SOCIAL].saving_wan_yr, 0)
            powered = with_pv[point.parcel_id]
            self.assertEqual(powered.point_dc_equipment, point.point_dc_equipment)
            self.assertLess(powered.costs_by_perspective[SOCIAL].point_dc_cost_wan_yr, dc_cost)
            self.assertEqual(powered.costs_by_perspective[UTILITY], point.costs_by_perspective[UTILITY])

    def test_candidate_filter_applies_to_mixed_backbones_and_infeasible_sets(self):
        request = synthetic(p=9)
        zone = prepare_zones(request, "far", self.kb)[0][0]
        excluded = "AC_35_10_04"
        self.assertTrue(any(n.detail.ac_backbone_sequence_id == excluded
                            for n in hybrid_networks(zone, request, self.kb)))
        request.candidate_sequence_ids = ["AC_110_10_04", "AC_110_20_04", "DC_10_0375", "DC_20_15_0375", HYBRID]
        request.include_breakeven = True
        networks = hybrid_networks(zone, request, self.kb)
        self.assertEqual({n.detail.mode for n in networks}, {"shared_110kv", "dedicated_110kv"})
        self.assertNotIn(excluded, {n.detail.ac_backbone_sequence_id for n in networks})
        single = evaluate_single_zone(zone, request, self.kb)
        extra_zone = SubZoneInput(zone_id="manual", area_km2=8, peak_load_mw=16, dc_penetration=.3)
        horizon = evaluate_horizon(request.model_copy(update={"zones": [extra_zone]}), "far", self.kb)
        for perspective in PERSPECTIVES:
            self.assertNotIn(excluded, single.candidates_by_perspective[perspective])
            self.assertIn(single.candidates_by_perspective[perspective][HYBRID].hybrid_split.ac_backbone_sequence_id,
                          request.candidate_sequence_ids)
            for result in horizon.zones.values():
                self.assertNotIn(excluded, result.candidates_by_perspective[perspective])
            plans = [*horizon.unified_rankings_by_perspective[perspective], horizon.best_partitioned[perspective]]
            self.assertTrue(all(excluded not in plan.zone_sequence_map.values() for plan in plans if plan))

        request.candidate_sequence_ids = [HYBRID]
        infeasible = evaluate_horizon(request, "far", self.kb)
        candidate = infeasible.zones[zone.zone_id].candidates[HYBRID]
        self.assertFalse(candidate.feasible)
        self.assertIn("交流底盘", candidate.failed_reasons[0])
        for perspective in PERSPECTIVES:
            self.assertIsNone(infeasible.recommended_mode[perspective])
            self.assertIsNone(infeasible.point_dc_combined_plan[perspective])
            self.assertEqual(infeasible.decisions[perspective].reasons[0].code, "no_feasible_plan")

    def test_combined_point_dc_cost_components_and_coincidence(self):
        components = ("station_wan_yr", "om_wan_yr", "loss_wan_yr", "interface_wan_yr",
                      "pv_loss_wan_yr", "pv_inverter_wan_yr")
        for coincidence in (1.0, .7):
            with self.subTest(coincidence=coincidence):
                request = synthetic(gamma=.15)
                request.coincidence_factor = .9 if coincidence == .7 else coincidence
                request.grids[0].coincidence_factor = .7 if coincidence == .7 else None
                request.candidate_sequence_ids = ["AC_110_10_04", "AC_110_20_04"]
                horizon = evaluate_horizon(request, "far", self.kb)
                ac = horizon.best_unified[SOCIAL]
                combined = horizon.point_dc_combined_plan[SOCIAL]
                self.assertEqual(combined.sequence_id, "AC_WITH_POINT_DC")
                self.assertEqual(combined.zone_sequence_map, ac.zone_sequence_map)
                self.assertEqual(combined.link_results, ac.link_results)
                self.assertEqual(combined.mix_penalty, ac.mix_penalty)
                points = [p for p in horizon.point_dc_recommendations if p.costs_by_perspective[SOCIAL].recommended]
                self.assertEqual(combined.point_dc_count, len(points))
                decision = horizon.decisions[SOCIAL]
                self.assertTrue(decision.industry_threshold_conflict)
                self.assertEqual(decision.reasons[-1].code, "point_dc")
                self.assertIn(f"优先在 {len(points)} 处", decision.reasons[-1].message)
                self.assertIn(f"预计合计年省 {combined.point_dc_saving_wan_yr:,.2f} 万元/年", decision.reasons[-1].message)
                self.assertGreater(len(points), 0)
                for point in horizon.point_dc_recommendations:
                    self.assertAlmostEqual(fsum(getattr(point, f"delta_{key}") for key in components),
                                           -point.costs_by_perspective[SOCIAL].saving_wan_yr, delta=1e-8)
                for key in components:
                    original = getattr(ac.costs.social, key)
                    updated = getattr(combined.costs.social, key)
                    self.assertAlmostEqual(updated - original,
                                           coincidence * fsum(getattr(point, f"delta_{key}") for point in points), delta=1e-8)
                    if not key.startswith("pv_"):
                        self.assertGreaterEqual(updated, 0)
                self.assertAlmostEqual(combined.static_total_investment_wan - ac.static_total_investment_wan,
                                       coincidence * fsum(p.delta_equip_investment_wan for p in points), delta=1e-8)
                self.assertAlmostEqual(combined.static_station_investment_wan - ac.static_station_investment_wan,
                                       coincidence * fsum(p.delta_equip_investment_wan for p in points), delta=1e-8)
                self.assertEqual(combined.static_line_investment_wan, ac.static_line_investment_wan)
                self.assertEqual(combined.static_interzone_investment_wan, ac.static_interzone_investment_wan)
                self.assertAlmostEqual(combined.point_dc_saving_wan_yr,
                                       coincidence * fsum(p.costs_by_perspective[SOCIAL].saving_wan_yr for p in points), delta=1e-8)
                self.check_ledger(combined.costs)
                self.assertIsNone(horizon.point_dc_combined_plan[UTILITY])
                self.assertIsNone(horizon.point_dc_combined_plan[FINANCIAL])

    def test_scale_cache_matches_cold_evaluation_and_preserves_investment(self):
        request = synthetic(gamma=.15)
        request.zones = [SubZoneInput(zone_id="manual", geometry=rectangle(5600, 0, 2700, 2700),
                                      area_km2=7.29, peak_load_mw=22, dc_penetration=.3)]
        request.include_breakeven = True
        request.dc_converter_cost_scale = 1.0
        clear_horizon_cache()
        self.addCleanup(clear_horizon_cache)
        baseline = evaluate_multi_zone(request)
        self.assertTrue(any(value is not None for value in baseline.far.zones["test"].breakeven_dc_cost_scale.values()))
        # Neither an edited response nor an edited prepared-zone view can reach the stored models.
        baseline.far.zones["test"].candidates["AC_110_10_04"].traces.clear()
        prepared_horizon_zones(request, "far")[1].parcels.clear()
        variants = [request.model_copy(update={"dc_converter_cost_scale": .65, "perspective": p}) for p in PERSPECTIVES]
        with (patch.object(multi_zone, "prepare_zones", wraps=prepare_zones) as prepare,
              patch.object(multi_zone, "hybrid_geometry_candidates", wraps=multi_zone.hybrid_geometry_candidates) as geometry,
              patch.object(single_zone, "breakeven_dc_cost_scale", wraps=single_zone.breakeven_dc_cost_scale) as parity,
              patch.object(single_zone, "evaluate_single_zone_sequence", wraps=single_zone.evaluate_single_zone_sequence) as solve):
            cached = [evaluate_multi_zone(variant) for variant in variants]
            prepare.assert_not_called()
            geometry.assert_not_called()
            parity.assert_not_called()
            self.assertTrue(solve.call_args_list)
            self.assertEqual({call.args[1].system_type for call in solve.call_args_list}, {"DC"})

        for variant, hit in zip(variants, cached):
            with self.subTest(perspective=variant.perspective):
                clear_horizon_cache()
                cold = evaluate_multi_zone(variant)
                self.assertEqual(hit.model_dump(), cold.model_dump())
                for horizon in (hit.near, hit.far):
                    self.assertTrue(horizon.point_dc_recommendations)
                    self.assertIsNotNone(horizon.best_partitioned[SOCIAL])
                    self.assertIsNotNone(horizon.point_dc_combined_plan[SOCIAL])
                    for zone in horizon.zones.values():
                        for candidates in zone.candidates_by_perspective.values():
                            for candidate in candidates.values():
                                self.assertLess(abs(candidate.sub_investment_wan + candidate.line_investment_wan
                                                    - candidate.total_equip_investment_wan), 1e-8)
                    for p in PERSPECTIVES:
                        plans = [*horizon.unified_rankings_by_perspective[p], horizon.best_partitioned[p],
                                 horizon.point_dc_combined_plan[p]]
                        for plan in filter(None, plans):
                            self.assertLess(abs(plan.static_station_investment_wan + plan.static_line_investment_wan
                                                + plan.static_interzone_investment_wan - plan.static_total_investment_wan), 1e-8)
                            if plan.sequence_id != "AC_WITH_POINT_DC":
                                previous_total = fsum(horizon.zones[z].candidates_by_perspective[p][s].total_equip_investment_wan
                                                      for z, s in plan.zone_sequence_map.items())
                                previous_total += fsum(link.link_investment_wan for link in plan.link_results)
                                self.assertLess(abs(plan.static_total_investment_wan - previous_total), 1e-8)

    def test_prepared_horizon_cache_keys_custom_spec_and_lru(self):
        clear_horizon_cache()
        self.addCleanup(clear_horizon_cache)
        request = synthetic()
        with patch.object(multi_zone, "prepare_zones", wraps=prepare_zones) as prepare:
            prepared_horizon_zones(request, "near")
            prepared_horizon_zones(request, "far")
            prepared_horizon_zones(request.model_copy(update={"discount_rate": .09}), "far")
            prepared_horizon_zones(request.model_copy(update={"include_breakeven": True}), "far")
            self.assertEqual(prepare.call_count, 4)
            prepared_horizon_zones(request, "near")
            prepared_horizon_zones(request.model_copy(update={"project_name": "另一个项目"}), "far")
            prepared_horizon_zones(request, "near")
            self.assertEqual(prepare.call_count, 5)
            prepared_horizon_zones(request, "far")
            prepared_horizon_zones(request, "far", self.kb.model_copy(deep=True))
            self.assertEqual(prepare.call_count, 7)

    def test_colocated_vsc_load_placed_on_one_main_station(self):
        zone = SubZoneInput(zone_id="main", area_km2=10, peak_load_mw=160, laying_mode="cable")
        request = PlanningRequest(zones=[zone], include_breakeven=False)
        solver = ACLayerSolver(self.kb, request, zone)
        layer = self.kb.sequence("AC_110_10_04").layers[0]
        base = solver.solve_layer(layer, 160, fixed_station_count=3)
        hybrid = solver.solve_layer(layer, 160, extra_station_load_mw=35,
                                    fixed_station_count=3, concentrated_station_load=True)
        self.assertTrue(hybrid.feasible)
        self.assertEqual(hybrid.feeders_per_station, base.feeders_per_station)
        self.assertEqual(hybrid.line_length_km, base.line_length_km)
        self.assertAlmostEqual(hybrid.station_load_mw - base.station_load_mw, 35)
        self.assertGreater(hybrid.station_loss_mw, base.station_loss_mw)
        first, rest = hybrid.station_groups
        self.assertEqual((first.station_count, rest.station_count), (1, 2))
        self.assertAlmostEqual(first.station_load_each_mw - rest.station_load_each_mw, 35)

    def test_low_load_base_never_enters_m1_and_flyer_is_pruned(self):
        req = synthetic(p=3)
        req.parcels.extend([
            parcel(code, load_kw=1000, geometry=rectangle(80 + 40*i, 280, 35, 30))
            for i, code in enumerate(("G1", "G3", "ROAD"))
        ])
        req.parcels.append(parcel("B42", parcel_id="isolated", load_kw=300, geometry=rectangle(4900, 4800, 15, 15)))
        result = evaluate_horizon(req, "far", self.kb).zones["test"]
        detail = result.candidates[HYBRID].hybrid_split
        self.assertIsNotNone(detail)
        self.assertTrue(set(("G1", "G3", "ROAD", "isolated")).isdisjoint(detail.dc_parcel_ids))
        for p in result.zone.parcels:
            if p.code in ("G1", "G3", "ROAD"):
                self.assertTrue(p.low_load_base_warning)
                self.assertAlmostEqual(p.dc_penetration, .73, delta=1e-4)

    def test_retrofit_rates_and_three_cost_ledgers(self):
        req = synthetic(nature="existing")
        result = evaluate_horizon(req, "far", self.kb).zones["test"]
        cost = {k: r.costs.social.retrofit_wan_yr for k, r in result.candidates.items()}
        hybrid = result.candidates[HYBRID]
        self.assertEqual(cost["AC_110_10_04"], 0)
        self.assertEqual(cost["AC_35_10_04"], 0)
        self.assertAlmostEqual(cost["AC_110_20_04"], cost["DC_10_0375"] * .5, delta=1e-8)
        self.assertEqual(cost["DC_10_0375"], cost["DC_20_15_0375"])
        self.assertLess(cost[HYBRID], cost["DC_10_0375"])
        split = hybrid.hybrid_split
        ac_zone = result.zone.model_copy(update={"peak_load_mw": split.p_ac_sub_mw})
        ac_retrofit = compute_existing_retrofit_cost(ac_zone, split.ac_backbone_sequence_id, self.kb, .07)
        self.assertAlmostEqual(cost[HYBRID], ac_retrofit + cost["DC_10_0375"] * split.p_dc_sub_mw
                               / result.zone.peak_load_mw, delta=1e-8)
        base = compute_existing_retrofit_cost(result.zone, HYBRID, self.kb, .07, 5)
        self.assertAlmostEqual(compute_existing_retrofit_cost(result.zone, HYBRID, self.kb, .07, 10), 2 * base)
        for candidate in result.candidates.values():
            self.check_ledger(candidate.costs)

    def test_growing_pv_savings_preserve_capacity_and_load(self):
        previous = {}
        reference = {}
        for gamma in (0, .1, .2, .3):
            request = synthetic(gamma=gamma)
            result = evaluate_horizon(request, "far", self.kb).zones["test"]
            for seq in ("DC_10_0375", "DC_20_15_0375", HYBRID):
                with self.subTest(gamma=gamma, seq=seq):
                    option = result.candidates[seq]
                    capacity = tuple(layer.installed_capacity_mva for layer in option.layers)
                    self.check_ledger(option.costs)
                    if gamma:
                        self.assertLess(option.costs.social_total_wan_yr, previous[seq])
                        split = option.hybrid_split
                        direct_mw = (split.p_dc_sub_mw * split.lambda_dc_sub if split
                                     else result.zone.peak_load_mw * result.zone.dc_penetration)
                        defaults = self.kb.pv_dc_defaults
                        macro = self.kb.macro_defaults
                        expected = .1 * macro.electricity_price_yuan_per_kwh * gamma * direct_mw * macro.t_max_hours_default * (
                            defaults.eta_dc_dcdc - defaults.eta_pv_inverter * defaults.eta_ac_rectifier
                        )
                        self.assertAlmostEqual(option.costs.social.pv_loss_wan_yr, -expected, delta=1e-9)
                        self.assertEqual((capacity, result.zone.dc_penetration, option.upstream_load_mw,
                                          option.costs.utility_with_rel_wan_yr, option.costs.utility_financial_wan_yr),
                                         reference[seq])
                    else:
                        reference[seq] = (capacity, result.zone.dc_penetration, option.upstream_load_mw,
                                          option.costs.utility_with_rel_wan_yr, option.costs.utility_financial_wan_yr)
                    previous[seq] = option.costs.social_total_wan_yr

    def test_v8_benchmark_two_horizons_and_parity_for_each_perspective(self):
        request = get_default_benchmark_request(self.kb)
        result = evaluate_multi_zone(request, self.kb)
        self.assertEqual((result.near.total_area_km2, result.near.total_load_mw, result.far.total_load_mw), (50, 340, 340))
        self.assertEqual(set(result.far.zones), {"cbd", "aIDC", "eco"})
        self.assertEqual(len(result.near.links), 3)
        self.assertGreater(result.near.zones["aIDC"].breakeven_dc_cost_scale[SOCIAL], 1)
        for horizon in (result.near, result.far):
            for perspective in PERSPECTIVES:
                self.assertIsNotNone(horizon.best_unified[perspective])
                self.assertIsNotNone(horizon.best_partitioned[perspective])
                for plan in (horizon.best_unified[perspective], horizon.best_partitioned[perspective]):
                    self.check_ledger(plan.costs)
                    self.assertEqual(len(plan.link_results), 3)
                    for link in plan.link_results:
                        self.assertAlmostEqual(link.annual_cost_wan_yr, link.link_capex_wan_yr
                                               + link.link_om_wan_yr + link.link_loss_wan_yr, delta=1e-9)
            for zone in horizon.zones.values():
                self.assertFalse(zone.candidates[HYBRID].feasible)
                self.assertIn("地块", zone.candidates[HYBRID].failed_reasons[0])
        self.assertEqual(json.loads(result.model_dump_json())["near"]["horizon"], "near")
        cbd = request.zones[0]
        scales = result.near.zones["cbd"].breakeven_dc_cost_scale
        self.assertEqual(set(scales), set(PERSPECTIVES))
        for perspective, scale in scales.items():
            self.assertIsNotNone(scale)
            self.assertTrue(.2 <= scale < 1.0)
            gaps = []
            for offset in (-.0001, .0001):
                revised = request.model_copy(update={"dc_converter_cost_scale": scale + offset})
                choices = evaluate_candidates(cbd, revised, self.kb)[perspective].values()
                ac = min(getattr(c.costs, perspective) for c in choices if c.feasible and c.system_type == "AC")
                dc = min(getattr(c.costs, perspective) for c in choices if c.feasible and c.system_type != "AC")
                gaps.append(dc - ac)
            self.assertLess(gaps[0], 0)
            self.assertGreater(gaps[1], 0)
        two_year = evaluate_multi_zone(synthetic(p=3), self.kb)
        self.assertGreater(two_year.far.dc_penetration, two_year.near.dc_penetration)
        year_override = SubZoneInput.model_validate({
            **cbd.model_dump(), "horizons": {"far": {"peak_load_mw": 175, "dc_penetration": .7}},
        })
        manual = evaluate_multi_zone(PlanningRequest(zones=[year_override], include_breakeven=False), self.kb)
        self.assertEqual((manual.near.total_load_mw, manual.far.total_load_mw), (140, 175))

    def test_judgment_thresholds_and_sensitivity(self):
        for eta, kind, expected in ((.19, "AC", "T0"), (.20, "AC", "T1"), (.15, "HYBRID", "T2"), (.7, "DC", "T3")):
            case = assess_tier(SOCIAL, eta, "example", kind, 100, 105, self.kb)
            self.assertEqual(case.tier, expected)
            self.assertTrue(case.is_gray_zone)
        self.assertFalse(assess_tier(SOCIAL, .3, "example", "AC", 100, 105.001, self.kb).is_gray_zone)
        self.assertTrue(assess_tier(SOCIAL, .3, "example", "AC", 100, 95, self.kb).is_gray_zone)
        for perspective in PERSPECTIVES:
            one = run_1d_load_density_sensitivity(self.kb, [4, 20], dc_penetration=.6, area_km2=8, perspective=perspective)
            two = run_2d_phase_diagram(self.kb, [4, 20], [0, .6, 1], area_km2=8, perspective=perspective)
            self.assertEqual(two.perspective, perspective)
            self.assertEqual(two.y_axis, "dc_penetration")
            self.assertEqual(two.y_values, two.dc_penetrations)
            self.assertEqual(len(two.best_sequence_grid), 3)
            self.assertEqual([point.best_sequence_id for point in one.points], two.best_sequence_grid[1])
            self.assertEqual(two.best_system_grid[0], ["AC", "AC"])
            self.assertTrue(all(value is not None for cell in two.dc_advantage_pct_grid for value in cell))
            for point in one.points:
                available = {k: v for k, v in point.costs_by_sequence_wan_km2_yr.items() if v is not None}
                self.assertEqual(point.best_sequence_id, min(available, key=available.get))
        self.assertAlmostEqual(capital_recovery_factor(0, 20), .05)

    def test_grid_clip_ignores_degenerate_slivers_without_losing_conservation(self):
        # 1) Parcel outside grid with only a sub-nanometer grazing sliver into the grid.
        # 2) Parcel inside grid with only a sub-nanometer overhang outside the grid.
        inside = parcel("R2", load_kw=2000, geometry=rectangle(0, 0, 100 + 1e-10, 100))
        outside = parcel("B2", load_kw=1500, geometry=rectangle(100 - 1e-10, 0, 100, 100))
        req = PlanningRequest(
            grids=[GridInput(zone_id="main", geometry=rectangle(0, 0, 100, 100))],
            parcels=[inside, outside],
            include_breakeven=False,
        )
        zones, _, uncovered = prepare_zones(req, "far", self.kb)
        self.assertEqual(len(zones), 1)
        self.assertEqual([p.id for p in zones[0].parcels], [inside.id])
        self.assertAlmostEqual(zones[0].parcels[0].allocation_fraction, 1.0, delta=1e-12)
        self.assertAlmostEqual(zones[0].parcels[0].total_load_mw, 2.0, delta=1e-9)
        self.assertEqual([p.id for p in uncovered], [outside.id])
        self.assertAlmostEqual(uncovered[0].allocation_fraction, 1.0, delta=1e-12)
        self.assertAlmostEqual(uncovered[0].total_load_mw, 1.5, delta=1e-9)
