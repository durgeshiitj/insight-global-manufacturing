---
doc_id: FP-INJ-001
title: Fault Procedure: Injection Molder Faults (I601-I620)
source: maintenance
doc_type: fault_procedure
version: 2.0
effective: 2026-02-01
owner: Maintenance Manager
equipment_type: injection_molder
error_codes: I601, I602, I610, I620
---
# FP-INJ-001 Injection Molder Faults

## I601 Barrel temperature deviation
1. Identify the zone. A deviation above 10 C pauses production.
2. Check the heater band current and the thermocouple. Replace if open.
3. Purge and restart only when all zones are within 5 C of setpoint. Hot barrel up to 260 C: wear heat-resistant gloves and a face shield.

## I602 Short shot
1. Check material level and hopper dryer.
2. Check melt temperature and the check ring for wear.
3. Quarantine all parts since the last good weight check and notify Quality (SOP-QLT-004). Part weight spec for PN-3003 is 48.0 +/- 0.5 g.

## I610 Mold clamp not closed (SAFETY CRITICAL)
Stop. Do not reach into the mold area. Do not bypass the gate switch. Tag out and raise a P1 work order. Function test the gate interlock before restart.

## I620 Hydraulic filter bypass
Schedule filter replacement (HF-22) at the next planned stop. If it occurs with warm oil, raise a P3 work order.
