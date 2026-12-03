import unittest

from tests.harness import App, event, local, session


def plan(app, sess, now, soc, **kw):
    return app.predict(sess, now, soc, None, {}, {}, **kw)


class PowerDownTokenTests(unittest.TestCase):
    """A Power Down session always exports at least min_export_kwh (0.5 kWh), eating into the evening reserve."""

    def test_exports_the_token_from_the_evening_reserve(self):
        app = App()
        # 4 kWh now, 3.5 kWh at 17:00: below the 3.75 kWh reserve, so nothing spare.
        p = plan(app, session("17:00", "18:00"), local("16:00"), 40)
        self.assertTrue(app.worth_exporting(p))
        self.assertGreaterEqual(p["predicted_export_kwh"], 0.5)
        self.assertLess(p["predicted_export_kwh"], 0.6)
        self.assertGreater(p["released_for_min_export_kwh"], 0)
        self.assertLess(p["target_kwh"], 3.75)
        self.assertGreaterEqual(p["stop_soc"], 10)

    def test_never_below_the_floor(self):
        app = App()
        # 1.5 kWh at 17:00, floor 1 kWh: exports what it can down to the floor.
        p = plan(app, session("17:00", "18:00"), local("16:00"), 20)
        self.assertEqual(p["target_kwh"], 1.0)
        self.assertEqual(p["stop_soc"], 10)
        self.assertLess(p["predicted_export_kwh"], 0.5)

    def test_enough_spare_releases_nothing(self):
        app = App()
        p = plan(app, session("17:00", "18:00"), local("12:00"), 80)
        self.assertEqual(p["released_for_min_export_kwh"], 0)
        self.assertEqual(p["reserve_kwh"], 3.75)

    def test_not_for_peak_windows(self):
        app = App()
        sess = dict(session("17:00", "18:00"), kind="peak")
        p = plan(app, sess, local("16:00"), 40)
        self.assertEqual(p["released_for_min_export_kwh"], 0)
        self.assertFalse(app.worth_exporting(p))

    def test_only_the_rest_once_the_export_has_run(self):
        app = App()
        sess = session("17:00", "18:00")
        # Our slot started at 17:40: 10 minutes at full rate is already more than 0.5 kWh.
        p = plan(app, sess, local("17:50"), 30, programmed_start=local("17:40"))
        self.assertEqual(p["released_for_min_export_kwh"], 0)
        # Started at 17:55: only a little has gone, so the rest is still released.
        p = plan(app, sess, local("17:56"), 30, programmed_start=local("17:55"))
        self.assertGreater(p["released_for_min_export_kwh"], 0)


class PowerDownTokenScenarioTests(unittest.TestCase):
    def test_low_battery_still_arms_the_slot(self):
        app = App()
        app.capture_ops()
        app.set_events(joined=[event("17:00", "18:00")])
        app.g["_slots"]["export"]["unknown"] = False
        app.at("16:50")
        app.set_soc(30)
        app.reconcile()
        _, state, attrs = app.status()
        self.assertEqual(state, "armed")
        self.assertTrue(attrs["slot_enabled"])
        self.assertGreaterEqual(attrs["predicted_export_kwh"], 0.5)


if __name__ == "__main__":
    unittest.main()
