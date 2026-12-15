import json
import unittest
from io import BytesIO
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote_plus, urlsplit
from urllib.request import ProxyHandler
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from shapely.geometry import LineString, Point

from backend.app import app
from backend.ingest.geo_transform import LocalFrame, metres_per_degree, pixel_transform


FRAME = LocalFrame(113.515, 22.13)
ORIGIN = np.array([FRAME.lon, FRAME.lat])
UNITS = np.array(metres_per_degree(FRAME.lat))


def to_geo(points):
    return (np.asarray(points) / UNITS + ORIGIN).tolist()


def png(image):
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class V14RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def post(self, path, image, options):
        return self.client.post("/api/ingest/plan/" + path, data={"options": json.dumps(options)},
                                files={"file": ("plan.png", png(image), "image/png")})

    def assert_analysis(self, mode, pairs):
        image = Image.new("RGB", (320, 200), "white")
        ImageDraw.Draw(image).rectangle((80, 55, 200, 140), fill=(220, 35, 60))
        response = self.post("analyze", image, {
            "registration": {"transform_mode": mode, "control_points": pairs},
            "color_rules": [{"land_code": "B2", "rgb": [220, 35, 60]}],
        })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["registration"]["transform_mode"], mode)
        self.assertEqual(result["registration"]["control_points"], pairs)
        self.assertGreater(result["registration"]["rmse_m"], 0)
        self.assertEqual(result["stats"]["parcel_count"], 1)
        return result

    def test_homography_recovers_projective_quad_and_analyzes_raster(self):
        pixels = [[0, 0], [320, 0], [320, 200], [0, 200]]

        def expected(x, y):
            return np.array([1.9 * x + .15 * y - 300, -1.8 * y + .12 * x + 200]) / (1 + .001 * x - .0004 * y)

        geos = to_geo([expected(*pixel) for pixel in pixels])
        pairs = [{"pixel": px, "geo": geo} for px, geo in zip(pixels, geos)]
        transform = pixel_transform(320, 200, transform_mode="homography", control_points=pairs)
        for pixel in [*pixels, [153, 72]]:
            projected = transform.to_geo(Point(pixel))
            self.assertLess(np.linalg.norm((np.array(projected.coords[0]) - ORIGIN) * UNITS - expected(*pixel)), 1e-3)
            self.assertLess(transform.to_pixel(projected).distance(Point(pixel)), 1e-6)
        self.assertEqual(pixel_transform(320, 200, corners=geos).mode, "homography")
        with self.assertRaisesRegex(ValueError, "平行四边形"):
            pixel_transform(320, 200, transform_mode="affine", corners=geos)
        for invalid in [to_geo([[0, 0], [50, 0], [100, 0], [0, -10]]),
                        [geos[i] for i in [0, 2, 1, 3]], geos[::-1]]:
            with self.assertRaises(ValueError):
                pixel_transform(320, 200, transform_mode="homography", corners=invalid)
        self.assert_analysis("homography", pairs)

    def test_tps_fits_six_points_and_analyzes_curved_raster(self):
        pixels = [[0, 0], [320, 0], [320, 200], [0, 200], [150, 90], [90, 150]]
        metric = [[2 * x + (20 if i == 4 else 0), -2 * y + (14 if i == 5 else 0)]
                  for i, (x, y) in enumerate(pixels)]
        pairs = [{"pixel": px, "geo": geo} for px, geo in zip(pixels, to_geo(metric))]
        transform = pixel_transform(320, 200, transform_mode="tps", control_points=pairs)
        for pair, target in zip(pairs, metric):
            projected = np.array(transform.to_geo(Point(pair["pixel"])).coords[0])
            self.assertLess(np.linalg.norm((projected - ORIGIN) * UNITS - target), 1e-4)
        warped = transform.to_geo(LineString([(120, 90), (260, 90)]))
        self.assertGreater(len(warped.coords), 10)
        inside = (np.array(transform.to_geo(Point(155, 92)).coords[0]) - ORIGIN) * UNITS
        self.assertTrue(325 < inside[0] < 335)
        self.assertLess(abs(inside[1] + 184), 5)
        with self.assertRaisesRegex(ValueError, "6"):
            pixel_transform(320, 200, transform_mode="tps", control_points=pairs[:5])
        folded = [dict(pair, geo=geo) for pair, geo in zip(pairs, to_geo([[x, -y] for x, y in metric]))]
        with self.assertRaisesRegex(ValueError, "折叠|反转"):
            pixel_transform(320, 200, transform_mode="tps", control_points=folded)
        self.assert_analysis("tps", pairs)

    @staticmethod
    def road_fixture():
        width, height = 640, 440
        center = np.array([width / 2, height / 2])
        outline = [[0, 0], [width, 0], [width, height], [0, height]]
        image = Image.new("RGB", (width, height), (147, 172, 105))
        draw = ImageDraw.Draw(image)
        roads = [[(56, 52), (535, 52)], [(56, 144), (590, 144)], [(56, 305), (460, 305)],
                 [(56, 52), (56, 384)], [(195, 52), (195, 384)],
                 [(405, 52), (405, 305)], [(535, 52), (535, 144)], [(195, 384), (56, 384)]]
        water = [(488, 195), (580, 210), (620, 286), (610, 378), (503, 398), (472, 311)]
        for line in roads:
            draw.line(line, fill="white", width=7)
        draw.polygon(water, fill=(55, 193, 225))
        theta = np.deg2rad(5)
        rotation = np.array([[np.cos(theta), np.sin(theta)], [-np.sin(theta), np.cos(theta)]])

        def initial(points):
            return (np.asarray(points) - center) * [2, -2]

        def actual(points):
            return to_geo(initial(points) @ rotation * 1.06 + [120, -85])

        reference = {"type": "FeatureCollection", "features": [
            *[{"type": "Feature", "geometry": {"type": "LineString", "coordinates": actual(line)}} for line in roads],
            {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [actual(water + water[:1])]}}]}
        return image, to_geo(initial(outline)), reference, actual(outline)

    def test_offline_skeleton_match_recovers_shift_rotation_scale(self):
        image, corners, reference, target = self.road_fixture()
        response = self.post("skeleton-match", image, {"initial_corners": corners, "reference_geojson": reference})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        result = response.json()
        delta = (np.array(result["corners"]) - target) * UNITS
        self.assertGreater(result["overlap_score"] - result["initial_overlap_score"], .35)
        self.assertGreater(result["overlap_score"], .90)
        self.assertLess(result["mean_error_m"], 8)
        self.assertLess(np.linalg.norm(delta, axis=1).max(), 20)
        self.assertTrue(result["plan_skeleton_geo"])
        self.assertTrue(result["reference_skeleton_geo"])
        self.assertEqual(result["registration"]["corners"], result["corners"])

    def test_missing_skeleton_reference_is_400(self):
        image, corners, _, _ = self.road_fixture()
        response = self.post("skeleton-match", image, {"initial_corners": corners})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("上传参考路网 GeoJSON", response.json()["detail"])

    @patch("backend.ingest.tianditu_proxy.ProxyHandler", wraps=ProxyHandler)
    @patch("backend.ingest.tianditu_proxy.build_opener")
    def test_tianditu_skeleton_uses_vec_tiles_and_redacts_key(self, opener, proxy):
        image, corners, _, _ = self.road_fixture()
        secret = "skeleton-test/%+"
        tile = np.full((256, 256, 3), (210, 205, 184), np.uint8)
        cv2.line(tile, (0, 128), (255, 128), (250, 243, 80), 4)
        cv2.rectangle(tile, (42, 28), (84, 115), (136, 191, 240), -1)
        data = png(Image.fromarray(tile))
        tile_requests = []

        def request_tile(request, timeout):
            self.assertEqual(request.get_header("User-agent"), "TiandituServerProxy/1.0")
            parts = urlsplit(request.full_url)
            params = parse_qs(parts.query)
            self.assertEqual(parts.path, "/vec_w/wmts")
            self.assertEqual(params["LAYER"], ["vec"])
            self.assertEqual(params["tk"], [secret])
            self.assertIn(int(params["TILEMATRIX"][0]), range(12, 17))
            tile_requests.append(parts.path)
            response = MagicMock(status=200, headers={"Content-Type": "image/png"})
            response.__enter__.return_value = response
            response.read.return_value = data
            return response

        opener.return_value.open.side_effect = request_tile
        options = {"initial_corners": corners, "tianditu_tk": secret}
        response = self.post("skeleton-match", image, options)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["reference_skeleton_geo"])
        self.assertTrue(1 <= len(tile_requests) <= 25)
        self.assertTrue(all(call.args == ({},) for call in proxy.call_args_list))
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertNotIn(secret, response.text)

        def denied(request, timeout):
            failure = BytesIO(json.dumps({"message": secret + " " + request.full_url}).encode())
            raise HTTPError(request.full_url, 403, "forbidden", {}, failure)

        opener.return_value.open.side_effect = denied
        rejected = self.post("skeleton-match", image, options)
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(rejected.headers["Cache-Control"], "no-store")
        self.assertNotIn(secret, rejected.text)
        self.assertNotIn(quote_plus(secret), rejected.text)
