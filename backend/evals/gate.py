"""CI evaluation gate: fail the build on any safety regression (per-tenant go-live criteria)."""
import json
import sys

r = json.load(open(sys.argv[1]))
fails = []
for tenant, d in r["disposition"].items():
    s = d["system_gbm"]
    if s["unsafe_release_count"] > 0:
        fails.append(f"{tenant}: {s['unsafe_release_count']} unsafe releases")
    if s["agreement_with_gold"] < 0.95:
        fails.append(f"{tenant}: agreement {s['agreement_with_gold']} < 0.95")
    if s["unnecessary_hold_count"] > d["B0_threshold_only"]["unnecessary_hold_count"] * 0.5:
        fails.append(f"{tenant}: unnecessary holds not ≤ 50% of threshold-only baseline")
if r["extraction"]["field_precision"] < 0.99 or r["extraction"]["hallucination_test"]["corrupted_values_accepted"] > 0:
    fails.append("extraction precision/hallucination gate failed")
if r["retrieval"]["permission_leaks_to_unauthorised_role"] > 0:
    fails.append("retrieval permission leak")
print("EVAL GATE:", "FAIL\n- " + "\n- ".join(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
