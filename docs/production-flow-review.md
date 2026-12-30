# TRACEROOT production workflow review

Review date 29 December 2026. Baseline commit `4975c19`.

## Data found in TR-001

The original database was inspected with read-only transactions. Its 193 material items across 36 batches reconciled with zero stock discrepancies. All 23 material outputs had a genealogy edge and all installed assignments pointed to installed items. This is a stock check, not a geometry certification.

The first eight cut components await inspection. The finished assembly uses different parts. Editing their histories to connect those records would misrepresent the work done.

| Record | What to check |
| --- | --- |
| PRD-I-000001 | Three installed parts, including CMP-000016 from the second cut of a remnant |
| PRD-I-000002 | CMP-000010 removed and CMP-000011 installed |
| BAT-000036 | Two affected products on a source batch hold |
| REM-000005 | Two alternative plans, CUT-000009 and CUT-000010 |
| REM-000007 | CUT-000011 |
| CUT-000001 and CUT-000002 | Original area differences of 667.3427 and 203.2798 mm² respectively |

## Verification path

1. Open Production history. Search by product serial, click an output, and check the batch, inspection and originating cut. Search for the remnant code to follow the preceding cut.
2. On Reusable Remnants confirm that REM-000006 explains the hold without offering a cut.
3. Select REM-000005 in the planner. Open a saved layout from the existing plan links. A fresh plan starts empty.
4. Select rectangular raw stock and Circle as the part shape. Validate the preview, save and reopen. Check the part name, position and diameter. Approval and completion are separate actions.
5. On a disposable test sheet, try approving two alternative plans. The second approval must fail while the first is approved or in progress.
6. Verify source, destination, material ID, quantity, recorded process loss and quality decision before using a physical job as a pilot.

## Limits of the verification

The training database was generated separately. The last three plans reproduce the dimensions and placement of the original trial cuts. Its other data can differ from the original, especially historical cutting calculations. No production database corrections were applied.

The initial placement helper uses bounding boxes and simple circular stock checks. Server validation is required for irregular contours and holes. A placement failure does not prove optimal packing is impossible.

Automated coverage includes seed rollback, repeat application, completed product paths, source-batch holds, eligibility parity and conflicting approvals. Remaining release checks include interactive browser and print verification, multiple concurrent users, backup recovery, historical drawing review and an operator-observed pilot. DXF import, automatic nesting and controller-specific CNC paths are outside this repair.
