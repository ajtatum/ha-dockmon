"""Run with python test_logic.py from the extracted package."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "custom_components/dockmon"))
from logic import inspect_health, versions, classify, health, action_error, read_events


class Responses(unittest.IsolatedAsyncioTestCase):
    def test_unchecked(self):
        self.assertEqual(versions({"update_available": False}), (None, None))

    def test_same_tag(self):
        self.assertEqual(versions(dict(current_image="a:latest", latest_image="a:latest",
            current_digest="abc", latest_digest="def", update_available=True)),
            ("a:latest@abc", "a:latest@def"))

    def test_versions(self):
        self.assertEqual(versions(dict(current_version="1", latest_version="2",
            update_available=True)), ("1", "2"))

    def test_no_update(self):
        self.assertEqual(versions(dict(current_version="1", latest_version="2",
            update_available=False)), ("1", "1"))

    def test_results(self):
        self.assertIsNone(action_error({"status": "success"}))
        for status in ["blocked", "requires_confirmation", "failed", "unknown"]:
            self.assertTrue(action_error({"status": status}))

    def test_restart(self):
        self.assertEqual(classify(dict(event_type="action_taken",
            details='{"action":"restart","success":true}')), "restarted")
        self.assertEqual(classify(dict(event_type="auto_restart",
            details={"success": True})), "restarted")
        self.assertNotEqual(classify(dict(event_type="auto_restart",
            details={"success": False})), "restarted")

    def test_transitions(self):
        for state, expected in [("exited", "stopped"), ("running", "started")]:
            self.assertEqual(classify(dict(event_type="state_change", new_state=state)), expected)

    def test_inspection(self):
        for status in ("healthy", "unhealthy", "starting"):
            payload = {"State": {"Running": True, "Health": {"Status": status}}}
            self.assertEqual(health(dict(state="running", status="running",
                                         dockmon_health=inspect_health(payload))), status)

    def test_missing_probe(self):
        for config in ({}, {"Healthcheck": {"Test": ["NONE"]}}):
            self.assertEqual(inspect_health({"Config": config, "State": {"Running": True}}),
                             "no_healthcheck")

    def test_failed_inspection(self):
        for payload in (None, {}, {"State": {"Running": True}},
                        {"State": {"Running": True}, "Config": {"Healthcheck": {"Test": ["CMD"]}}}):
            self.assertEqual(inspect_health(payload), "unknown")

    def test_stopped(self):
        self.assertEqual(inspect_health({"State": {"Running": False}}), "stopped")

    def test_health(self):
        for status, expected in [("Up 5s (health: starting)", "starting"),
                ("Up 20s (healthy)", "healthy"), ("Up 1h (unhealthy)", "unhealthy"),
                ("Up 1h", "unknown")]:
            self.assertEqual(health(dict(state="running", status=status)), expected)

    async def test_paging(self):
        async def fetch(url, params):
            self.assertEqual(url, "/api/events")
            ids = [3, 2] if not params["offset"] else [2, 1]
            return dict(events=[dict(id=i, timestamp=str(i)) for i in ids],
                        has_more=not params["offset"])
        rows = await read_events(fetch, "a", "b", {1})
        self.assertEqual([r["id"] for r in rows], [2, 3])


if __name__ == "__main__":
    unittest.main()
