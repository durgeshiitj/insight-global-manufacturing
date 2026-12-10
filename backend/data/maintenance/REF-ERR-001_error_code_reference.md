---
doc_id: REF-ERR-001
title: Equipment Error Code Reference
source: maintenance
doc_type: reference
version: 2026-Q4
effective: 2026-02-01
owner: Maintenance Manager
---
# Equipment Error Code Reference

## Cnc codes

### E101 Spindle overload
- Severity: high
- Meaning: Spindle load exceeded 110% of rated for more than 3 s.
- Probable causes: Dull or broken tool; Excessive depth of cut or feed; Low spindle lubrication; Workpiece clamping shift
- Immediate action: Press feed hold, retract tool, stop spindle. Do not restart the program until the tool is inspected.
- Procedure: FP-CNC-001

### E102 Spindle over-temperature
- Severity: high
- Meaning: Spindle bearing temperature above 70 C.
- Probable causes: Coolant chiller failure; Blocked chiller filter; Bearing wear; Excess dwell at high rpm
- Immediate action: Stop spindle and allow cooldown below 45 C. Check chiller before restart.
- Procedure: FP-CNC-001

### E110 Axis servo following error
- Severity: medium
- Meaning: Axis position deviation exceeded limit.
- Probable causes: Axis obstruction or crash; Worn ballscrew or way cover; Loose encoder cable; Drive fault
- Immediate action: Stop motion, inspect axis for obstruction, jog axis manually at low feed.
- Procedure: FP-CNC-001

### E120 Coolant level low
- Severity: low
- Meaning: Coolant tank level below minimum float.
- Probable causes: Normal consumption; Leak in hose or fitting; Float sensor fault
- Immediate action: Top up coolant to the mark at the next safe stop.
- Procedure: FP-CNC-001

### E130 Tool changer fault
- Severity: medium
- Meaning: Tool changer arm did not complete its cycle in time.
- Probable causes: Low air pressure; Tool pocket obstruction; Proximity sensor misalignment
- Immediate action: Stop program, check air pressure (90 psi), clear changer only after LOTO if reaching inside.
- Procedure: FP-CNC-001

### E140 Door interlock open during cycle (SAFETY CRITICAL)
- Severity: critical
- Meaning: Guard door interlock signal lost while spindle or axes were active.
- Probable causes: Door opened during cycle; Interlock switch failure; Wiring fault
- Immediate action: Machine is stopped by design. Do NOT bypass the interlock. Tag out and call maintenance.
- Procedure: FP-CNC-001

## Press codes

### P201 Hydraulic pressure low
- Severity: high
- Applies to: hydraulic presses only
- Meaning: System pressure below 2200 psi during a stroke (nominal 2500 psi).
- Probable causes: Low oil level; Worn pump; Internal cylinder leak; Clogged suction strainer
- Immediate action: Stop cycling, check oil level and look for external leaks. Do not operate below 2200 psi.
- Procedure: FP-PRS-001

### P202 Hydraulic oil over-temperature
- Severity: medium
- Applies to: hydraulic presses only
- Meaning: Oil temperature above 65 C.
- Probable causes: Heat exchanger fouled; Low coolant flow; Relief valve bypass
- Immediate action: Reduce duty cycle, check cooler flow, stop if above 70 C.
- Procedure: FP-PRS-001

### P230 Die height mismatch
- Severity: medium
- Meaning: Measured die height differs from recipe by more than 0.5 mm.
- Probable causes: Wrong die installed; Die not seated; Shut-height sensor drift
- Immediate action: Stop and verify die ID against the job card before any further stroke.
- Procedure: FP-PRS-001

### P210 Light curtain breach (SAFETY CRITICAL)
- Severity: critical
- Meaning: Presence-sensing light curtain was interrupted during downstroke.
- Probable causes: Operator hand in point of operation; Curtain misalignment or dirty lens; Safety relay fault
- Immediate action: Press stops by design. Do NOT bypass or mute the curtain. Inspect for cause, lockout if clearing a jam in the die area.
- Procedure: FP-PRS-002

### P220 Two-hand control fault (SAFETY CRITICAL)
- Severity: critical
- Meaning: Two-hand control buttons not pressed within 0.5 s of each other or one is stuck.
- Probable causes: Stuck or taped-down button; Contact welded; Safety relay fault
- Immediate action: Do not operate. Remove any tape or blocking devices, tag out and call maintenance.
- Procedure: FP-PRS-002

## Conveyor codes

### C301 Belt mistracking
- Severity: medium
- Meaning: Belt edge sensor detected drift beyond 15 mm.
- Probable causes: Uneven load; Roller misalignment; Worn or contaminated belt
- Immediate action: Stop conveyor, clear load, inspect rollers. Adjust tracking only under LOTO.
- Procedure: FP-CNV-001

### C302 Drive motor overcurrent
- Severity: high
- Meaning: Drive current above 115% of rated for 5 s.
- Probable causes: Jam or overload; Seized roller or bearing; Motor winding fault
- Immediate action: Stop, lockout and check for jam and seized rollers before reset.
- Procedure: FP-CNV-001

### C310 Jam sensor triggered
- Severity: low
- Meaning: Photo-eye blocked for more than 10 s at transfer point.
- Probable causes: Product jam; Dirty sensor; Misaligned guide rail
- Immediate action: Stop conveyor, lock out, then clear jam. Never clear by hand while running.
- Procedure: FP-CNV-001

### C320 Emergency stop cord pulled (SAFETY CRITICAL)
- Severity: critical
- Meaning: Pull-cord e-stop actuated.
- Probable causes: Person pulled cord; Cord switch fault; Cord slack or snagged
- Immediate action: Identify why it was pulled. Confirm the area is clear of people before resetting the e-stop.
- Procedure: FP-CNV-001

## Welder codes

### W401 Wire feed fault
- Severity: medium
- Meaning: Wire feed motor current or encoder out of range.
- Probable causes: Liner clog; Tension roller worn; Spool tangle; Contact tip burn-back
- Immediate action: Stop cell, replace liner or contact tip under LOTO, re-thread wire.
- Procedure: FP-WLD-001

### W402 Shielding gas flow low
- Severity: medium
- Meaning: Gas flow below 12 L/min.
- Probable causes: Empty cylinder; Leak at hose or fitting; Clogged nozzle
- Immediate action: Check cylinder pressure and fittings. Welds made with low gas must be quarantined.
- Procedure: FP-WLD-001

### W410 Arc start failure
- Severity: medium
- Meaning: Arc did not establish after 3 attempts.
- Probable causes: Poor work clamp contact; Worn contact tip; Part contamination
- Immediate action: Check work clamp and contact tip, inspect part cleanliness.
- Procedure: FP-WLD-001

### W420 Cell fence or light curtain open (SAFETY CRITICAL)
- Severity: critical
- Meaning: Cell safety perimeter interrupted while robot was in auto mode.
- Probable causes: Person entered cell; Gate interlock failure; Curtain misalignment
- Immediate action: Robot stops by design. Do not enter cell without LOTO and key control. Do not bypass.
- Procedure: FP-WLD-001

## Compressor codes

### A501 High discharge temperature
- Severity: high
- Meaning: Discharge air temperature above 100 C (trip at 110 C).
- Probable causes: Fouled cooler; Low oil level; Clogged oil filter; High ambient temperature
- Immediate action: Check oil level and cooler fins, reduce load. If it trips, wait for cooldown before restart.
- Procedure: FP-CMP-001

### A502 Low oil pressure
- Severity: high
- Meaning: Oil pressure below 25 psi.
- Probable causes: Low oil; Clogged filter; Failing oil pump
- Immediate action: Stop compressor immediately to protect the airend.
- Procedure: FP-CMP-001

### A510 Pressure relief valve lifted (SAFETY CRITICAL)
- Severity: critical
- Meaning: System pressure exceeded 150 psi and relief valve opened.
- Probable causes: Unloader failure; Pressure sensor fault; Closed downstream valve
- Immediate action: Shut down compressor. Do not modify or plug the relief valve. Depressurize before service.
- Procedure: FP-CMP-001

### A520 Condensate drain fault
- Severity: low
- Meaning: Automatic drain did not cycle.
- Probable causes: Clogged drain; Failed solenoid
- Immediate action: Manually drain receiver at the next shift change and schedule repair.
- Procedure: FP-CMP-001

## Injection Molder codes

### I601 Barrel temperature deviation
- Severity: medium
- Meaning: A barrel zone is more than 10 C from setpoint.
- Probable causes: Failed heater band; Thermocouple fault; Cold start
- Immediate action: Hold production, check heater band and thermocouple on the affected zone.
- Procedure: FP-INJ-001

### I602 Short shot detected
- Severity: medium
- Meaning: Shot weight below 95% of setpoint.
- Probable causes: Low material; Low melt temperature; Check ring wear; Vent blocked
- Immediate action: Quarantine parts produced since the last good check and notify Quality.
- Procedure: FP-INJ-001

### I610 Mold clamp not closed (SAFETY CRITICAL)
- Severity: critical
- Meaning: Clamp closed signal lost during injection.
- Probable causes: Safety gate open; Limit switch failure; Clamp hydraulic fault
- Immediate action: Stop. Do not reach into the mold area. Do not bypass the gate switch. Tag out for investigation.
- Procedure: FP-INJ-001

### I620 Hydraulic filter bypass
- Severity: low
- Meaning: Filter differential pressure indicator in bypass.
- Probable causes: Clogged filter element; Cold oil
- Immediate action: Schedule filter change at next planned stop.
- Procedure: FP-INJ-001

## Cmm codes

### M701 Probe collision
- Severity: medium
- Meaning: Probe triggered unexpectedly during travel.
- Probable causes: Wrong part offset; Fixture moved; Stylus damaged
- Immediate action: Stop program, inspect stylus, requalify probe before further use.
- Procedure: FP-CMM-001

### M702 Temperature out of range
- Severity: medium
- Meaning: Lab temperature outside 20 C +/- 1 C.
- Probable causes: HVAC fault; Door left open; Heat source nearby
- Immediate action: Do not release measurement results. Wait for the lab to stabilize for at least 1 hour.
- Procedure: FP-CMM-001

### M710 Air supply pressure low
- Severity: medium
- Meaning: Air bearing supply below 70 psi.
- Probable causes: Plant air drop; Clogged regulator filter
- Immediate action: Stop motion immediately to protect air bearings. Check supply and regulator.
- Procedure: FP-CMM-001

## Press codes

### P240 Clutch/brake monitor fault (SAFETY CRITICAL)
- Severity: critical
- Applies to: mechanical presses only
- Meaning: Brake monitor measured a stopping time above the allowed limit (stopping time limit 180 ms) or the clutch did not disengage.
- Probable causes: Worn brake or clutch friction material; Low air pressure to clutch/brake (below 80 psi); Air valve fault; Brake monitor sensor fault
- Immediate action: Do not run the press. Do not bypass the brake monitor. Tag out and call maintenance; the stopping time must be re-tested before release.
- Procedure: FP-PRS-003

### P250 Flywheel speed out of range
- Severity: high
- Applies to: mechanical presses only
- Meaning: Flywheel speed differs more than 5% from the 180 SPM setpoint.
- Probable causes: Drive belt slip or wear; Motor overload; Bearing fault
- Immediate action: Stop the press at the top of stroke and let the flywheel stop completely before any inspection. Raise a P2 work order.
- Procedure: FP-PRS-003
