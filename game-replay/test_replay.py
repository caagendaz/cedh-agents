import base64
import json
import re
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from build_replay import add_art, build, sanitize_replay
from parse_replay import cards, identify_stack_card, snapshot
from publish_replay import prepare, publish, serve


def demo():
    players = [
        {
            "seat": i,
            "handCount": 1,
            "handKnown": True,
            "hand": [{"name": "SecretOnly", "id": "PRIVATE-ID", "detail": "PRIVATE-DETAIL"}],
            "board": [{"name": "Visible", "id": "15"}] if i == 0 else [],
            "exile": [
                {"name": "Hidden Name", "id": "HIDDEN-ID", "detail": "face-down HIDDEN-DETAIL"}
            ],
        }
        for i in range(4)
    ]
    frame = {
        "t": 1.0,
        "players": players,
        "sampled": True,
        "stack": ["[P0] Visible (15) - spell"],
        "stackItems": [{"id": "s3", "seat": 0, "name": "Visible", "text": "Visible (15) - spell"}],
        "events": [
            {"kind": "decision", "seat": 1, "text": "PRIVATE_REASON"},
            {"kind": "talk", "seat": 0, "text": "Public talk </script>"},
        ],
        "untrusted": "UNKNOWN_FRAME_FIELD",
    }
    return {
        "privacy": "public",
        "frames": [frame],
        "gameId": "fixture",
        "duration": 2.0,
        "seats": [{"seat": i, "deck": "Test", "model": "Agent"} for i in range(4)],
        "cards": {
            "Visible": {"text": "rules", "secret": "UNKNOWN_CARD_FIELD"},
            "SecretOnly": {"text": "PRIVATE_REFERENCE"},
        },
        "speeches": [{"kind": "decision", "seat": 1, "t": 1.0, "text": "PRIVATE_SPEECH"}],
        "unknown": "UNRECOGNIZED_METADATA",
    }


class ReplayTests(unittest.TestCase):
    def test_public_allowlist_and_escape(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "input.json").write_text(json.dumps(demo()), encoding="utf-8")
            build(p / "input.json", p / "output.html")
            out = (p / "output.html").read_text(encoding="utf-8")
            for secret in (
                "SecretOnly",
                "PRIVATE-ID",
                "PRIVATE-DETAIL",
                "PRIVATE_REASON",
                "PRIVATE_REFERENCE",
                "PRIVATE_SPEECH",
                "UNKNOWN_FRAME_FIELD",
                "UNKNOWN_CARD_FIELD",
                "UNRECOGNIZED_METADATA",
                "HIDDEN-ID",
                "HIDDEN-DETAIL",
                "Hidden Name",
            ):
                self.assertNotIn(secret, out)
            self.assertIn("Public talk \\u003c/script>", out)
            self.assertIn("Visible (15) - spell", out)
            self.assertIn("handKnown", out)

    def test_private_opt_in(self):
        raw = demo()
        raw["privacy"] = "private-postgame"
        private = sanitize_replay(raw)
        self.assertTrue(private["frames"][0]["players"][0]["handKnown"])
        self.assertEqual(private["frames"][0]["players"][0]["hand"][0]["name"], "SecretOnly")
        self.assertIn("SecretOnly", private["cards"])
        self.assertEqual(private["speeches"][0]["kind"], "decision")

    def test_publisher_refuses_private_and_rebuilds_public(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            raw = demo()
            raw["privacy"] = "private-postgame"
            (p / "input.json").write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Private replays"):
                prepare(p / "input.json", p / "output.html")
            self.assertFalse((p / "output.html").exists())
            raw["privacy"] = "public"
            (p / "input.json").write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual(prepare(p / "input.json", p / "output.html"), "fixture")
            html = (p / "output.html").read_text(encoding="utf-8")
            self.assertNotIn("SecretOnly", html)
            self.assertNotIn("PRIVATE_REASON", html)
            self.assertIn("Visible", html)

    def test_publish_only_configured_public_pages(self):
        calls = []
        config = {"private": False, "visibility": "public"}
        pages = {
            "build_type": "legacy",
            "source": {"branch": "gh-pages", "path": "/docs"},
            "html_url": "https://example.github.io/replays/",
            "public": True,
        }

        def fake_api(endpoint, method="GET", payload=None):
            calls.append((endpoint, method, payload))
            if endpoint.endswith("/pages"):
                return pages
            if endpoint.endswith("?ref=gh-pages"):
                return {"sha": "existing-sha"}
            if method == "PUT":
                return {"content": {"sha": "new-sha"}}
            return config

        link = publish("example/replays", "9001", b"public-html", api=fake_api)
        self.assertEqual(link, "https://example.github.io/replays/replays/game-9001/")
        endpoint, method, payload = calls[-1]
        self.assertEqual(
            endpoint, "repos/example/replays/contents/docs/replays/game-9001/index.html"
        )
        self.assertEqual(method, "PUT")
        self.assertEqual(payload["branch"], "gh-pages")
        self.assertEqual(base64.b64decode(payload["content"]), b"public-html")
        self.assertNotIn("sha", payload)
        self.assertTrue(all(c[1] == "GET" for c in calls[:-1]))

        publish("example/replays", "9001", b"new-html", replace=True, api=fake_api)
        self.assertEqual(calls[-1][2]["sha"], "existing-sha")
        config["private"] = True
        with self.assertRaisesRegex(ValueError, "public"):
            publish("example/replays", "9001", b"html", api=fake_api)
        self.assertEqual(calls[-1][1], "GET")
        config["private"] = False
        pages["source"]["branch"] = "main"
        with self.assertRaisesRegex(ValueError, "gh-pages"):
            publish("example/replays", "9001", b"html", api=fake_api)
        self.assertEqual(calls[-1][1], "GET")
        pages["source"]["branch"] = "gh-pages"
        pages["public"] = False
        with self.assertRaisesRegex(ValueError, "not publicly accessible"):
            publish("example/replays", "9001", b"html", api=fake_api)
        self.assertEqual(calls[-1][1], "GET")

    def test_loopback_dashboard_requires_confirmation_token(self):
        ready = threading.Event()
        instance = {}

        def capture_server(*args, **kwargs):
            server = HTTPServer(*args, **kwargs)
            instance["server"] = server
            return server

        def opened(url):
            instance["url"] = url
            ready.set()

        with (
            patch("publish_replay.HTTPServer", side_effect=capture_server),
            patch("publish_replay.webbrowser.open", side_effect=opened),
            patch(
                "publish_replay.publish", return_value="https://example.github.io/game-9001/"
            ) as uploader,
        ):
            thread = threading.Thread(
                target=serve, args=("example/replays", "9001", b"public-preview"), daemon=True
            )
            thread.start()
            self.assertTrue(ready.wait(5), "Dashboard did not open")
            try:
                url = instance["url"]
                origin = url.rstrip("/")
                opener = build_opener(ProxyHandler({}))
                with opener.open(url, timeout=5) as response:
                    dashboard = response.read().decode()
                self.assertIn("Publish replay", dashboard)
                nonce = json.loads(re.search(r"const settings=(.*?);", dashboard)[1])["nonce"]
                with opener.open(url + "replay", timeout=5) as response:
                    self.assertEqual(response.read(), b"public-preview")
                with self.assertRaises(HTTPError) as error:
                    opener.open(Request(url + "publish", data=b"", method="POST"), timeout=5)
                self.assertEqual(error.exception.code, 403)
                uploader.assert_not_called()
                headers = {"Origin": origin, "X-Replay-Publish": nonce}
                request = Request(url + "publish", data=b"", method="POST", headers=headers)
                with opener.open(request, timeout=5) as response:
                    self.assertEqual(
                        json.load(response)["url"], "https://example.github.io/game-9001/"
                    )
                with opener.open(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                uploader.assert_called_once_with(
                    "example/replays", "9001", b"public-preview", replace=False
                )
            finally:
                instance["server"].shutdown()
                thread.join(5)

    def test_unknown_privacy_and_timestamp(self):
        raw = demo()
        raw["privacy"] = "unrecognized"
        with self.assertRaises(ValueError):
            sanitize_replay(raw)
        raw = demo()
        raw["frames"][0]["t"] = -1
        with self.assertRaises(ValueError):
            sanitize_replay(raw)

    def test_stack_order_and_sources(self):
        lines = [
            "--- TABLE ---",
            "TURN 1 - active: P0 - Main",
            "STACK (top first):",
            "   s4 [P2] Visible (15) - spell",
            "   s3 [P1] Trigger targeting Visible (15)",
            "YOUR HAND:",
            "--- DECISION 1 ---",
        ]
        st = snapshot(lines, None, 0)
        self.assertEqual([x["id"] for x in st["stackItems"]], ["s4", "s3"])
        self.assertEqual(identify_stack_card(st["stackItems"][0], {"Visible"}), "Visible")
        self.assertIsNone(identify_stack_card(st["stackItems"][1], {"Visible"}))
        self.assertEqual(
            snapshot(["--- TABLE (changed parts only) ---", "--- DECISION 2 ---"], st, 0)[
                "stackItems"
            ],
            [],
        )
        self.assertEqual(
            cards("Secret#123 [face-down details]"), [{"name": "Face-down card", "id": "hidden-0"}]
        )

    def test_bulk_matches_visible_names_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bulk.json"
            cdn = "https://cards.scryfall.io/normal/front/a/b/example.jpg?123"
            p.write_text(
                json.dumps(
                    [
                        {
                            "name": "Visible",
                            "image_uris": {"normal": cdn, "large": "https://evil.example/image"},
                        },
                        {"name": "SecretOnly", "image_uris": {"normal": cdn}},
                    ]
                ),
                encoding="utf-8",
            )
            data = sanitize_replay(demo())
            add_art(data, p)
            self.assertEqual(data["cardImages"], {"Visible": {"normal": cdn}})


if __name__ == "__main__":
    unittest.main()
