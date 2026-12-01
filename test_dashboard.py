import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from auth import AccountStore, MAX_FAILURES
from twin import END, START, TEST, EnergyForecast, RoomRepository, advise, compare_day, run_scenario

BASE = Path(__file__).resolve().parent


class DashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = RoomRepository(BASE / 'campus_demo.sqlite')
        cls.frame = cls.repo.read(START, END)

    def test_database_keys_units_and_coverage(self):
        frame = self.frame
        self.assertEqual(len(frame), 20160)
        self.assertFalse(frame.duplicated(['room_id', 'timestamp']).any())
        self.assertFalse(frame[['booked', 'occupancy_persons']].isna().any().any())
        self.assertTrue(frame.occupancy_persons.between(0, frame.capacity).all())
        self.assertTrue(((frame.power_kw * 0.25 - frame.energy_kwh).abs() < 1e-8).all())
        for _, room in frame.groupby('room_id'):
            self.assertTrue(room.timestamp.diff().dropna().eq(pd.Timedelta(minutes=15)).all())
        selected = self.repo.read(TEST, TEST + pd.Timedelta(days=1), 'R02')
        self.assertEqual(len(selected), 96)
        self.assertEqual(set(selected.room_id), {'R02'})

    def test_forecast_and_comparison(self):
        model = EnergyForecast(self.frame)
        self.assertTrue(model.test.timestamp.ge(TEST).all())
        self.assertTrue(model.test.target_end.lt(END).all())
        self.assertEqual(len(model.test), 4020)
        self.assertEqual(model.positive_targets, 1350)
        self.assertLess(model.metrics[model.name]['MAE (kWh)'], model.metrics['Persistence']['MAE (kWh)'])
        baseline, scenario, saving, old, new = compare_day(self.frame)
        self.assertAlmostEqual(saving, (baseline - scenario) / baseline * 100)
        self.assertLess(new, old)

    def test_advice_paths(self):
        rows = pd.DataFrame({'booked': [0, 0, 0, 0]})
        now = pd.Series({'booked': 0, 'occupancy_persons': 0, 'temperature_c': 24.0})
        self.assertEqual(advise(now, rows)[0], 'Review setback')
        self.assertEqual(advise(now, rows.iloc[:3])[0], 'Hold for review')
        rows.loc[2, 'booked'] = 1
        self.assertEqual(advise(now, rows)[0], 'Prepare for class')
        now.occupancy_persons = 4
        self.assertEqual(advise(now, rows)[0], 'Maintain cooling')


    def test_what_if_controls_and_matched_baseline(self):
        start = pd.Timestamp('2026-12-01 11:15', tz=START.tz)
        readings = self.repo.read(start, start + pd.Timedelta(hours=2, minutes=15), 'R01')
        current, future = readings.iloc[0], readings.iloc[1:]
        settings = dict(setpoint=24.0, occupancy=18, ac_power=True, automatic=False)
        manual = run_scenario(current, future, **settings)
        self.assertEqual(len(manual), 4)
        self.assertEqual(manual.timestamp.iloc[-1], start + pd.Timedelta(hours=1))
        self.assertTrue(manual.scenario_kwh.eq(manual.reference_kwh).all())

        off = run_scenario(current, future, **(settings | {'ac_power': False, 'automatic': True}))
        self.assertEqual(off.scenario_kwh.sum(), 0)
        self.assertFalse(off.cooling_enabled.any())
        self.assertTrue(off.decision.eq('AC off by user').all())
        self.assertGreater(off.scenario_temp_c.iloc[-1], manual.scenario_temp_c.iloc[-1])

        colder = run_scenario(current, future, **(settings | {'setpoint': 22.0}))
        empty = run_scenario(current, future, **(settings | {'occupancy': 0}))
        self.assertGreater(colder.scenario_kwh.sum(), manual.scenario_kwh.sum())
        self.assertLess(empty.scenario_kwh.sum(), manual.scenario_kwh.sum())
        with self.assertRaisesRegex(ValueError, 'complete next hour'):
            run_scenario(current, future.iloc[:3], **settings)

        evening = pd.Timestamp('2026-12-01 16:00', tz=START.tz)
        readings = self.repo.read(evening, evening + pd.Timedelta(hours=2, minutes=15), 'R01')
        automatic = run_scenario(readings.iloc[0], readings.iloc[1:], setpoint=24,
                                 occupancy=0, ac_power=True, automatic=True)
        self.assertTrue(automatic.decision.eq('Review setback').all())
        self.assertEqual(automatic.scenario_kwh.sum(), 0)
        self.assertGreater(automatic.reference_kwh.sum(), 0)

    def dashboard(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = {'AUM_ACCOUNTS_DB': str(Path(tmp.name) / 'accounts.sqlite'),
               'AUM_ADMIN_EMAIL': 'test-admin@example.com',
               'AUM_ADMIN_PASSWORD': 'Test-only-local-setup-19!'}
        mock = patch.dict(os.environ, env)
        mock.start()
        self.addCleanup(mock.stop)
        app = AppTest.from_file(str(BASE / 'app.py'), default_timeout=20).run()
        self.assertIn('Sign in', [button.label for button in app.button])
        app.text_input[0].set_value(env['AUM_ADMIN_EMAIL'])
        app.text_input[1].set_value(env['AUM_ADMIN_PASSWORD'])
        app.button[0].click().run()
        self.assertFalse(app.exception)
        return app

    def test_overview_readings_are_unchanged_by_simulation(self):
        at = self.dashboard()

        def temperatures():
            return [m.value for m in at.metric if m.label == 'Recorded indoor temperature']

        self.assertEqual(temperatures(), ['24.0 °C'] * 3)
        self.assertFalse(at.slider)
        at.button(key='open_R01').click().run()
        next(b for b in at.button if b.label == 'Open room simulation').click().run()
        at.button(key='lower_scenario_R01').click().run()
        self.assertIn('23.5 °C', [m.value for m in at.metric if m.label == 'Temperature after one hour'])
        at.radio(key='screen').set_value('Room overview').run()
        self.assertEqual(temperatures(), ['24.0 °C'] * 3)
        self.assertFalse(at.exception)

    def test_admin_controls_account_lifecycle(self):
        with TemporaryDirectory() as tmp:
            store = AccountStore(Path(tmp) / 'accounts.sqlite')
            email, password = 'admin@example.com', 'Test-only-local-admin-22!'
            store.initialize(email, password)
            admin = store.authenticate(email, password)
            user_email = 'reader@example.com'
            old = 'Test-only-local-reader-25!'
            new = 'Test-only-local-revised-28!'
            store.create_account(admin, user_email, 'Analyst', old)
            analyst = store.authenticate(user_email, old)
            self.assertEqual(store.identity(analyst)['role'], 'Analyst')
            with self.assertRaises(PermissionError):
                store.update_account(analyst, user_email, 'Administrator', True)
            store.update_account(admin, user_email, 'Manager', False, new)
            self.assertIsNone(store.identity(analyst))
            self.assertIsNone(store.authenticate(user_email, new))
            store.update_account(admin, user_email, 'Manager', True)
            self.assertIsNone(store.authenticate(user_email, old))
            self.assertEqual(store.identity(store.authenticate(user_email, new))['role'], 'Manager')
            for _ in range(MAX_FAILURES):
                self.assertIsNone(store.authenticate(user_email, 'wrong'))
            self.assertIsNone(store.authenticate(user_email, new))
            self.assertEqual(len(store.activity(admin)), 3)

    def test_simulator_screen_reacts_to_controls(self):
        at = self.dashboard()
        next(b for b in at.button if b.label == 'Open Room B').click().run()
        next(b for b in at.button if b.label == 'Open room simulation').click().run()
        self.assertIn('Room simulation · Room B', [h.value for h in at.subheader])

        def energy():
            return next(m.value for m in at.metric if m.label == 'Scenario energy · next hour')

        original = energy()
        at.slider[0].set_value(22.0).run()
        self.assertNotEqual(energy(), original)
        at.slider[1].set_value(0).run()
        at.toggle[0].set_value(False).run()
        self.assertEqual(energy(), '0.00 kWh')
        self.assertTrue(at.dataframe[0].value['Decision'].eq('AC off by user').all())
        at.selectbox(key='room').set_value('R03').run()
        self.assertIn('Room simulation · Lab A', [h.value for h in at.subheader])
        self.assertTrue(at.toggle[0].value)
        at.date_input[0].set_value((END - pd.Timedelta(days=1)).date()).run()
        at.select_slider[0].set_value(95).run()
        self.assertTrue(any('complete next hour' in item.value for item in at.info))
        self.assertFalse(at.exception)

    def test_navigation_and_filter_updates(self):
        at = self.dashboard()
        for name in ['Room A', 'Room B', 'Lab A']:
            next(b for b in at.button if b.label == f'Open {name}').click().run()
            self.assertFalse(at.exception)
            self.assertIn(f'Room detail · {name}', [h.value for h in at.subheader])
            self.assertTrue(any('Next-hour cooling forecast' in m.label for m in at.metric))
            next(b for b in at.button if b.label == 'View recommendations').click().run()
            self.assertFalse(at.exception)
            self.assertIn(f'Recommendations · {name}', [h.value for h in at.subheader])
            at.radio(key='screen').set_value('Room overview').run()
        at.date_input[0].set_value(START.date()).run()
        at.select_slider[0].set_value(0).run()
        next(b for b in at.button if b.label == 'Open Room A').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any('held-out dates' in box.value for box in at.info))


if __name__ == '__main__':
    unittest.main()
