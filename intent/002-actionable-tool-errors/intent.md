# Intent: tool errors tell the model what went wrong

Author: Prateek (Tech Miristan). Status: parked. Date: 2026-12-06.

## Problem
In the first live test from Claude Code (2026-12-06), every rejected call came back as a bare
`Error executing tool <name>`: unknown SKU, unknown employee, unknown basket, and `add_item` on a
submitted basket. The model can't tell what to fix, so it guesses or gives up.

## Proposed outcome
A rejected call returns an error result whose text names the problem (e.g. `Unknown sku 'NOPE-99'`),
and Claude corrects itself on the next call.

## Affected users and systems
Anyone using atlas-core from Claude; `servers/core` tools and tests; `clients/smoke.py`.

## Constraints
- Use the installed v2 SDK's error type; check its source and don't guess from v1.
- Never leak internals (stack traces, SQL) in the error text.

## Open questions
- Is the SDK hiding the text of `ValueError`? If so, which exception should the tools raise instead?
