---
doc_id: FP-CNV-001
title: Fault Procedure: Conveyor Faults (C301-C320)
source: maintenance
doc_type: fault_procedure
version: 1.8
effective: 2026-02-01
owner: Maintenance Manager
equipment_type: conveyor
error_codes: C301, C302, C310, C320
---
# FP-CNV-001 Conveyor Faults

## C301 Belt mistracking
1. Stop and clear product from the belt.
2. Lock out. Inspect rollers for buildup or misalignment.
3. Adjust the tracking at the tail pulley in quarter-turn increments. Run empty and observe for 5 minutes.

## C302 Drive motor overcurrent
1. Stop and lock out. Check for a jam, then check that every roller turns freely by hand.
2. Check the belt tension. If a roller is seized, replace it (spare IR-12).
3. Do not repeatedly reset the drive. After two trips raise a P2 work order.

## C310 Jam sensor triggered
Stop, lock out, clear the jam, check the guide rails, wipe the photo-eye. Never clear a jam while the belt is running.

## C320 Emergency stop cord pulled (SAFETY CRITICAL)
1. Find out why the cord was pulled and whether anyone was hurt.
2. Walk the conveyor to confirm that nobody is on or near it.
3. Reset the cord switch, and then the e-stop reset button. Test restart without load.
4. If the cord switch will not reset or fails the test, tag out and raise a P1 work order.
