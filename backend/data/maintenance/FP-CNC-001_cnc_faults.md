---
doc_id: FP-CNC-001
title: Fault Procedure: CNC Machining Center Faults (E101-E140)
source: maintenance
doc_type: fault_procedure
version: 2.3
effective: 2026-02-01
owner: Maintenance Manager
equipment_type: cnc
error_codes: E101, E102, E110, E120, E130, E140
---
# FP-CNC-001 CNC Fault Procedures

## E101 Spindle overload
1. Press feed hold and retract the tool. Stop the spindle.
2. Inspect the tool for wear or breakage; replace if worn.
3. Check workholding and that the program feed/speed matches the process sheet.
4. Check the spindle lubrication reservoir and chiller.
5. Restart the program from a safe block at 50% feed override and watch the spindle load meter.
6. If E101 occurs 3 times in one shift on the same machine, stop and raise a P2 work order. Check spindle vibration. Quarantine the parts cut since the first alarm for inspection (SOP-QLT-004).

## E102 Spindle over-temperature
1. Stop the spindle. Let it cool below 45 C.
2. Check chiller level, filter and fan.
3. Restart at reduced speed. If the temperature rises again above 70 C within 30 minutes, stop and raise a P2 work order.

## E110 Axis following error
1. Stop motion. Inspect for obstruction, chips or collision.
2. Jog the axis manually at low feed. Listen for roughness.
3. If a crash occurred, do not resume production; call maintenance for alignment checks.

## E120 Coolant low
Top up with premixed coolant (8 to 10% concentration) at the next safe stop.

## E130 Tool changer fault
1. Check air pressure is at least 85 psi.
2. Do not reach into the changer. If you must clear a tool, apply LOTO per SOP-SAF-001.
3. Call maintenance if the fault repeats.

## E140 Door interlock open during cycle (SAFETY CRITICAL)
1. The machine stops by design. Do not bypass the interlock under any circumstances.
2. Make sure nobody is inside the enclosure.
3. Tag the machine out and raise a P1 work order. Only maintenance may repair the interlock; a function test is required before release.
