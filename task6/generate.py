"""Generate the Task 6 dataset and plausibility checks without fitting a model."""
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from twin import DT, END, ROOMS, START, Room, power_step, simulate  # noqa: E402


def generate():
    readings, bookings, attendance = simulate()
    keys = ['room_id', 'timestamp_kuwait']
    frame = pd.DataFrame(readings, columns=keys + [
        'outdoor_c', 'indoor_fixed_c', 'humidity_fixed_pct', 'cooling_fixed_kw',
        'cooling_fixed_kwh', 'indoor_aware_c', 'cooling_aware_kwh', 'control_decision',
    ])
    frame = frame.merge(pd.DataFrame(bookings, columns=keys + ['booked']), on=keys,
                        validate='one_to_one')
    frame = frame.merge(pd.DataFrame(attendance, columns=keys + ['students_present']),
                        on=keys, validate='one_to_one')
    frame = frame.merge(pd.DataFrame([room[:3] for room in ROOMS],
                                     columns=['room_id', 'room_name', 'student_capacity']),
                        on='room_id', validate='many_to_one')
    frame = frame.sort_values(keys, ignore_index=True)
    grouped = frame.groupby('room_id')['cooling_fixed_kwh']
    frame['target_next_hour_kwh'] = sum(grouped.shift(i) for i in (-1, -2, -3, -4))
    return frame[keys + ['room_name', 'student_capacity', 'booked', 'students_present',
                         'outdoor_c', 'indoor_fixed_c', 'humidity_fixed_pct',
                         'cooling_fixed_kw', 'cooling_fixed_kwh', 'indoor_aware_c',
                         'cooling_aware_kwh', 'control_decision', 'target_next_hour_kwh']]


def verify(frame):
    room_slots = int((END - START) / pd.Timedelta(minutes=15))
    assert len(frame) == room_slots * len(ROOMS)
    assert not frame.duplicated(['room_id', 'timestamp_kuwait']).any()
    assert frame['students_present'].between(0, frame['student_capacity']).all()
    assert (frame[['cooling_fixed_kw','cooling_fixed_kwh','cooling_aware_kwh']] >= 0).all().all()
    assert ((frame.cooling_fixed_kw * DT - frame.cooling_fixed_kwh).abs() < 1e-10).all()
    assert not frame.drop(columns='target_next_hour_kwh').isna().any().any()
    for _, room in frame.groupby('room_id'):
        ts = pd.to_datetime(room.timestamp_kuwait)
        assert len(room) == room_slots and ts.iloc[0] == START
        assert ts.iloc[-1] == END - pd.Timedelta(minutes=15)
        assert ts.diff().dropna().eq(pd.Timedelta(minutes=15)).all()
        assert room.target_next_hour_kwh.isna().sum() == 4
        assert room.target_next_hour_kwh.tail(4).isna().all()

    clock = pd.to_datetime(frame.timestamp_kuwait)
    teaching_days = ~clock.dt.dayofweek.isin([4, 5])
    night = clock.dt.hour < 6
    teaching_hours = teaching_days & clock.dt.hour.between(8, 15)
    avg_teaching = frame.loc[teaching_hours, 'students_present'].mean()
    avg_weekend = frame.loc[~teaching_days, 'students_present'].mean()
    assert avg_teaching > 0 and avg_weekend == 0
    assert frame.loc[night, 'students_present'].eq(0).all()
    assert frame.loc[night, 'cooling_fixed_kwh'].eq(0).all()
    assert frame.loc[~teaching_days, 'cooling_fixed_kwh'].eq(0).all()
    assert frame.loc[teaching_hours, 'cooling_fixed_kwh'].mean() > 0

    daily = frame.loc[teaching_days].groupby(clock[teaching_days].dt.date).agg(
        outside=('outdoor_c','mean'), energy=('cooling_fixed_kwh','sum'))
    mild_days = daily.nsmallest(10,'outside')
    hot_days = daily.nlargest(10,'outside')
    mild_avg, hot_avg = mild_days.energy.mean(), hot_days.energy.mean()
    assert hot_avg > mild_avg

    checks = []
    for values in ROOMS:
        room = Room(*values)
        # Starting temperature, sun and AC settings are matched for each comparison.
        def kwh(outdoor, students):
            return power_step(24.0, outdoor, 0.5, students, room, 24.0, True)[1] * DT

        empty, full, hotter = kwh(30, 0), kwh(30, room.capacity), kwh(36, 0)
        assert full > empty and hotter > empty
        checks.append(f'| {room.name} | {empty:.3f} | {full:.3f} | {hotter:.3f} |')

    return '\n'.join([
        f'- **Coverage:** {len(frame):,} rows, {room_slots:,} per room. Unique keys, complete 15-minute grids, valid headcounts and consistent kWh conversion.',
        f'- **Daily and weekly patterns:** mean headcount during teaching-day hours 08:00–15:59 was {avg_teaching:.1f} students per room. Weekends averaged {avg_weekend:.1f}. Night occupancy and fixed cooling before 06:00 were zero.',
        f'- **Hot versus mild teaching days:** the ten hottest averaged {hot_days.outside.mean():.1f} °C and {hot_avg:.2f} kWh/day across all rooms. The ten mildest averaged {mild_days.outside.mean():.1f} °C and {mild_avg:.2f} kWh/day.',
        '- **Matched interval checks:** kWh per 15 minutes at a 24 °C starting temperature and setpoint, 0.5 kW solar gain and enabled AC.',
        '', '| Room | Empty at 30 °C | Full at 30 °C | Empty at 36 °C |',
        '|---|---:|---:|---:|', *checks, '',
    ])


if __name__ == '__main__':
    dataset = generate()
    report = verify(dataset)
    dataset.to_csv(ROOT / 'room_simulation.csv', index=False, float_format='%.8f')
    (ROOT / 'plausibility_results.md').write_text('# Plausibility results\n\n' + report, encoding='utf-8')
    print(f'Generated and verified {len(dataset):,} simulated records.')
