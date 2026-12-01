"""Reproduce the report's data counts and held-out forecast values."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from twin import END, START, TEST, VALID, EnergyForecast, RoomRepository, compare_day, model_frame


def verify():
    path = Path(__file__).resolve().with_name('campus_demo.sqlite')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        tables = ('rooms', 'telemetry', 'timetable', 'attendance')
        counts = {name: db.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0] for name in tables}
        joined = db.execute(
            'SELECT COUNT(*) FROM telemetry JOIN timetable USING(room_id,timestamp) '
            'JOIN attendance USING(room_id,timestamp)').fetchone()[0]
        spans = db.execute(
            'SELECT room_id, COUNT(*), MIN(timestamp), MAX(timestamp) '
            'FROM telemetry GROUP BY room_id ORDER BY room_id').fetchall()
        integrity = db.execute('PRAGMA quick_check').fetchone()[0]
    frame = RoomRepository(path).read(START, END)
    features = model_frame(frame)
    forecast = EnergyForecast(frame)
    return {
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'quick_check': integrity,
        'table_rows': counts,
        'matched_room_time_rows': joined,
        'room_spans': spans,
        'training_windows': int((features.target_end < VALID).sum()),
        'validation_windows': int(((features.timestamp >= VALID) & (features.target_end < TEST)).sum()),
        'held_out_windows': len(forecast.test),
        'positive_held_out_targets': forecast.positive_targets,
        'selected_model': forecast.name,
        'validation_mae_kwh': forecast.validation_mae,
        'held_out_metrics': forecast.metrics,
        'policy_comparison': dict(zip(
            ('fixed_kwh', 'occupancy_aware_kwh', 'saving_percent', 'fixed_band_percent',
             'occupancy_aware_band_percent'), compare_day(frame))),
    }


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2))
