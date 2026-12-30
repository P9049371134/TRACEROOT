# TRACEROOT 2.0 · MSME walkthrough

Open **Start TRACEROOT.command** on this Mac or visit [Sample factory](http://127.0.0.1:8080/demo). This is a read-only snapshot of fictional training data with simplified outlines. It works without factory credentials. Use Print to save the selected case as a PDF.

## A three-minute demonstration

1. **Where did this product come from?** Start with PRD-I-000001. Select the support bracket. Follow the history from batch BAT-000034 through the sheet, first cut, remnant, second cut and installed part.
2. **Can we reuse leftover steel?** Open Reuse a remnant. Select REM-000004 and then the support bracket. The dark openings show where the flanges came from. The highlighted bracket fits below them. Compare input, parts, reusable area and losses for each cut. Avoid adding the two input areas together because the second input came from the first.
3. **What happened after rework?** Open Review a replacement. Compare removed flange B with installed flange C. Both remain connected to PRD-I-000002.
4. **Which products need attention?** Open Check a batch hold. The two rings passed their own inspections. Their source batch is held, affecting PRD-I-000003 and PRD-I-000004. Show the remaining material as well.

## Demonstrate the working application privately

Use your existing factory login. Open Production history, choose Sample only and search for the codes above. The live system may differ from the frozen examples. Print covers the current page. Check CUT-000001 and CUT-000002 in cutting details for the historical area warnings.

For a planning demonstration, use an eligible sample sheet or REM-000005. Open a new plan, add two small rectangles and use Auto-arrange & validate. Inspect the contours, download the DXF and, with financial access, enter your own trial costs. Leave without saving to keep stock and plans unchanged. Do not approve, execute or release a hold during the presentation.

## Scope

Auto-arrange searches one sheet for up to 30 already-added parts at their current rotations. It can miss feasible placements. Validation, approval and execution remain separate. DXF exports are polygonal R12 drawing outlines in millimetres, without machine instructions. Check scale and contours in the receiving CAD tool. Estimates are temporary pre-tax drafts with user-entered costs and markup. They are neither orders nor invoices.

The [workflow review](production-flow-review.md) describes historical discrepancies and pilot checks. Validate physical dimensions, labels, permissions, backup restoration and operator procedures before running a factory pilot.
