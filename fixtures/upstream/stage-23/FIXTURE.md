# Fallback for Stage 23's exports

Stage 24 reads `exports/stage-23/`. It uses these files only if those are missing or do not match their manifest.

- **Should come from:** Stage 23, `python -m meridian demo`.
- **Invented here:** all 12 cases, their amounts, payees and proposals. Every record carries `"fixture": true`.
- **What it means:** any result built on them is SIMULATED ONLY, and the Stage 24 manifest lists both files in `fixture_inputs`.
- **Replaced by:** running Stage 23 again. The committed Stage 24 results use the real exports, not these.
