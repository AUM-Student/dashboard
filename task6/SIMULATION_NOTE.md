# Task 6 — From pipeline test to simulation model

## A. Team decisions

Use Room A (20 students), Room B (40) and Lab A (20). Generate one row per room every 15 minutes from 4 October through 12 December 2026, Kuwait time. The ten-week window matches the D3 prototype and provides 20,160 rows. All weather, schedules, headcounts and readings are synthetic. The prediction target for later work is fixed-schedule electrical cooling energy over the four intervals after the current timestamp. The final four target cells per room are blank because the required future intervals fall outside the dataset.

## B. Reference cooling energy

Each room is a single thermal zone with one indoor temperature. For a 0.25 h step, the sensible heat balance is:

```text
plug gain (kW) = 0.20 + (students / capacity) × Pmax / 4
net gain (kW) = UA × (outdoor − indoor) + solar gain + 0.075 × students + plug gain
required cooling (kW thermal) = net gain + C × (indoor − setpoint) / 0.25
AC on: cooling = clip(required cooling, 0, 3.2 × Pmax)
AC on: electrical power (kW) = 0.18 + cooling / 3.2
AC off: cooling = electrical power = 0
next indoor (°C) = indoor + 0.25 × (net gain − cooling) / C
reference energy (kWh) = electrical power × 0.25
```

| Parameter and unit | Room A | Room B | Lab A | Source |
|---|---:|---:|---:|---|
| Effective envelope conductance, UA (kW/K) | 0.28 | 0.40 | 0.33 | Team prototype assumptions in `twin.py` |
| Effective thermal mass, C (kWh/K) | 1.15 | 1.65 | 1.38 | Team prototype assumptions in `twin.py` |
| Peak effective solar gain (kW) | 1.40 | 2.00 | 1.80 | Team prototype assumptions in `twin.py` |
| Electrical compressor cap, Pmax (kW) | 4.10 | 6.20 | 5.40 | Team prototype assumptions in `twin.py` |

- **Student gains:** 0.075 kW sensible heat per student is a rounded sedentary-activity assumption, guided by the U.S. Department of Energy (2024, §17.1, Fig. 17.1). The heat balance follows the same engineering principle. It is a simplified room model.
- **Equipment and AC:** 0.20 kW idle plug gain, occupancy-dependent plug gain up to Pmax/4 above idle, COP 3.2, and 0.18 kW fan/auxiliary power are team assumptions from `twin.py`. Both policies start at 26 °C and use a 24 °C setpoint. Fixed cooling is enabled Sunday–Thursday from 07:30 to 18:00. Occupancy-aware cooling uses current attendance, bookings and the next four booking slots.
- **Weather and noise:** Team-selected weather uses a 32 °C base, a 5 °C daily swing amplitude, a slower 2 °C fluctuation and 0.105 °C/day seasonal cooling. A daylight sine scales each room's solar peak. Seed 61416 produces repeatable headcounts and Gaussian noise (outdoor SD 0.25 °C, indoor RH SD 1.1 percentage points). RH uses a 51% baseline at 24 °C and falls by 0.8 percentage points per °C of warming, clipped to 25–75%. Energy varies through the inputs. No independent meter noise is added.
- **Schedule and attendance:** The three daily class windows and their room offsets are defined in `twin.py`. Booked headcount is sampled uniformly from 45–100% of capacity. Unbooked teaching-day slots from 08:00 to 18:00 have a 1.8% chance of 1–4 students. The timetable is a team assumption.

## C–D. Dictionary and checks

See [data_dictionary.csv](data_dictionary.csv), [room_simulation.csv](room_simulation.csv) and [plausibility_results.md](plausibility_results.md). Hotter teaching days use more cooling, and matched full-room checks use more cooling than empty-room checks. The values check model behavior and require campus measurements for calibration. No forecasting model was fitted for Task 6.

## E. Team roles

| Responsibility | Lead |
|---|---|
| M1 Data preparation and dictionary | Faisal |
| M2 Thermal simulation and reference energy | Yousef |
| M3 Prediction target and time-window definition | Basel |
| M4 Recommendation inputs and operating assumptions | Abdullah |
| Independent plausibility checks and repository handoff | Saad |

Each module has one distinct lead.

**Reproduce:** From the repository root, run `python task6/generate.py` after installing the repository requirements. This regenerates the CSV and the check results.

**Reference:** U.S. Department of Energy. (2024). [*EnergyPlus engineering reference*, version 24.2, §17.1](https://energyplus.net/assets/nrel_custom/pdfs/pdfs_v24.2.0/EngineeringReference.pdf#page=1321).
