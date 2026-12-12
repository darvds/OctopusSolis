import unittest
from datetime import timedelta, timezone

from tests.harness import App, event, local, session

BASELINE = "sensor.octopus_energy_electricity_s_m_octoplus_power_down_baseline"
CONFIG = {"power_down": {"baseline_entity": BASELINE}}


def slots(start, end, kwh=0.4, day=6):
    """{UTC half-hour: kWh} for predict()."""
    out = {}
    t = local(start, day)
    while t < local(end, day):
        out[t.astimezone(timezone.utc)] = kwh
        t += timedelta(minutes=30)
    return out


def with_baselines(sess, kwh=0.4):
    s = dict(sess)
    s["baselines"] = slots(sess["start"].strftime("%H:%M"), sess["end"].strftime("%H:%M"), kwh)
    return s


def plan(app, sess, now, soc, **kw):
    return app.predict(sess, now, soc, None, {}, {}, **kw)


class BaselinePlanTests(unittest.TestCase):
    """Each half-hour exports its baseline (0.4) + margin (0.1) over a 0.5 kW house: 1.5 kW from the start."""

    def test_spare_battery_exports_steadily_from_the_start(self):
        app = App(CONFIG)
        sess = with_baselines(session("17:00", "18:00"))
        p = plan(app, sess, local("12:00"), 80)
        self.assertTrue(p["baseline_covered"])
        self.assertEqual(p["baseline_kwh"], 0.8)
        self.assertEqual(p["baseline_export_kw"], 1.5)
        self.assertEqual(p["export_start"], local("17:00").isoformat())
        self.assertGreaterEqual(p["discharge_kw"], 1.5)
        self.assertGreaterEqual(p["predicted_export_kwh"], 1.0)
        self.assertEqual(p["released_for_baseline_kwh"], 0)

    def test_without_baselines_self_use_comes_first(self):
        app = App(CONFIG)
        p = plan(app, session("17:00", "18:00"), local("12:00"), 80)
        self.assertIsNone(p["baseline_covered"])
        self.assertGreater(p["export_start"], local("17:00").isoformat())

    def test_releases_the_evening_reserve_for_it(self):
        app = App(CONFIG)
        p = plan(app, with_baselines(session("17:00", "18:00")), local("16:00"), 50)
        self.assertTrue(p["baseline_covered"])
        self.assertGreater(p["released_for_baseline_kwh"], 0)
        self.assertLess(p["target_kwh"], 3.75)
        self.assertEqual(p["export_start"], local("17:00").isoformat())
        self.assertGreaterEqual(p["discharge_kw"], 1.5)

    def test_too_little_battery_plans_as_before(self):
        app = App(CONFIG)
        sess = session("17:00", "18:00")
        p = plan(app, with_baselines(sess), local("16:00"), 20)
        self.assertFalse(p["baseline_covered"])
        self.assertEqual(p["released_for_baseline_kwh"], 0)
        before = plan(app, sess, local("16:00"), 20)
        self.assertEqual(p["export_start"], before["export_start"])
        self.assertEqual(p["target_kwh"], before["target_kwh"])

    def test_not_for_peak_windows(self):
        app = App(CONFIG)
        sess = dict(with_baselines(session("17:00", "18:00")), kind="peak")
        self.assertIsNone(plan(app, sess, local("12:00"), 80)["baseline_covered"])


class BaselineSensorTests(unittest.TestCase):
    def set_baseline(self, app, start, end, kwh=0.4):
        items = []
        for t, v in slots(start, end, kwh).items():
            items.append({"start": t.isoformat(), "end": (t + timedelta(minutes=30)).isoformat(),
                          "baseline": v, "is_incomplete_calculation": False})
        app.states[BASELINE] = ("0.4", {"baselines": items, "total_baseline": kwh * len(items)})

    def test_session_reads_the_sensor(self):
        app = App(CONFIG)
        app.set_events(joined=[event("17:00", "18:00")])
        self.set_baseline(app, "17:00", "18:00")
        w = app.export_windows(local("12:00"))[0]
        self.assertEqual(len(w["baselines"]), 2)

    def test_other_sessions_baselines_are_ignored(self):
        app = App(CONFIG)
        app.set_events(joined=[event("17:00", "18:00")])
        self.set_baseline(app, "19:00", "20:00")
        self.assertNotIn("baselines", app.export_windows(local("12:00"))[0])

    def test_not_configured(self):
        app = App()
        app.set_events(joined=[event("17:00", "18:00")])
        self.set_baseline(app, "17:00", "18:00")
        self.assertNotIn("baselines", app.export_windows(local("12:00"))[0])

    def test_status_shows_the_cover(self):
        app = App(CONFIG)
        app.capture_ops()
        app.set_events(joined=[event("17:00", "18:00")])
        self.set_baseline(app, "17:00", "18:00")
        app.g["_slots"]["export"]["unknown"] = False
        app.at("16:50")
        app.set_soc(60)
        app.reconcile()
        _, state, attrs = app.status()
        self.assertEqual(state, "armed")
        self.assertTrue(attrs["baseline_covered"])
        self.assertTrue(attrs["export_window"].startswith("17:00"))


if __name__ == "__main__":
    unittest.main()
