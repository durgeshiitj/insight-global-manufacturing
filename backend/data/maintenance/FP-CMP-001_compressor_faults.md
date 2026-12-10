---
doc_id: FP-CMP-001
title: Fault Procedure: Air Compressor Faults (A501-A520)
source: maintenance
doc_type: fault_procedure
version: 2.0
effective: 2026-02-01
owner: Maintenance Manager
equipment_type: compressor
error_codes: A501, A502, A510, A520
---
# FP-CMP-001 Air Compressor Faults

Normal working pressure is 125 psi. The relief valve lifts at 150 psi. The compressor trips on discharge temperature at 110 C.

## A501 High discharge temperature (alert at 100 C)
1. Check the oil level and top up if low.
2. Inspect the cooler fins and clean with low-pressure air when stopped and locked out.
3. Check the ambient temperature and ventilation louvers.
4. If it trips at 110 C, let the unit cool for at least 20 minutes before restart. Raise a P2 work order if it recurs. Plant air loss affects all lines, so inform production.

## A502 Low oil pressure
Stop immediately. Do not restart until the oil level, filter and pump have been checked by maintenance. Raise a P2 work order.

## A510 Pressure relief valve lifted (SAFETY CRITICAL)
1. Shut down the compressor. Do not plug, cap or adjust the relief valve.
2. Vent the system to 0 psi with LOTO before any work.
3. Check the unloader, pressure sensor and downstream valves. Replace the relief valve if it leaks after reseating.
4. Raise a P1 work order.

## A520 Condensate drain fault
Drain manually at the end of each shift. Raise a P3 work order.
