---
doc_id: FP-WLD-001
title: Fault Procedure: Robotic Welding Cell Faults (W401-W420)
source: maintenance
doc_type: fault_procedure
version: 2.2
effective: 2026-02-01
owner: Maintenance Manager
equipment_type: welder
error_codes: W401, W402, W410, W420
---
# FP-WLD-001 Robotic Welding Cell Faults

## W401 Wire feed fault
1. Stop the cell. Lockout per SOP-SAF-001 before entering.
2. Inspect and replace the contact tip and liner if worn or clogged.
3. Check feed roller tension (set to wire diameter) and re-thread the wire.
4. Run a test weld on a scrap coupon before returning to production.

## W402 Shielding gas flow low
1. Check cylinder pressure (replace under 300 psi) and the regulator flow at 12 to 18 L/min.
2. Check hose and fittings with leak-detect solution. Clear spatter from the nozzle.
3. Quarantine and 100% inspect any parts welded since the alarm began (SOP-QLT-004). Low gas causes porosity.

## W410 Arc start failure
Check work clamp contact, contact tip wear, and part cleanliness (oil or mill scale). Retry after cleaning.

## W420 Cell fence or light curtain open (SAFETY CRITICAL)
1. The robot stops by design. Never bypass the gate interlock.
2. If someone needs to enter, use LOTO and key control. Take the entry key with you.
3. If the interlock fails without a person entering, raise a P1 work order. Maintenance must function test before return.
