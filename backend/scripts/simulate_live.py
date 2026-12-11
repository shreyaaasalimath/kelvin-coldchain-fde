"""Stream a SIMULATED in-transit shipment through the signed ingestion webhook.

    python -m scripts.simulate_live --tenant northwind --minutes 90 [--realtime]

Creates shipment LIVE-<n> (no arrival yet) whose reefer slowly fails, then posts readings in batches
like a cellular logger would. Watch /live in the UI: the forecaster flags it AT RISK before 8 °C is crossed.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import random
import time
from datetime import timedelta

import httpx

from kelvin.config import get_settings
from kelvin.db import tenant_session
from kelvin.models import Batch, Shipment
from kelvin.services import now


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="northwind")
    ap.add_argument("--minutes", type=int, default=90)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--realtime", action="store_true", help="post one batch every 3 s instead of all at once")
    a = ap.parse_args()
    rng = random.Random()
    start = now() - timedelta(minutes=a.minutes)
    ref = f"LIVE-{int(time.time()) % 100000}"
    with tenant_session(a.tenant) as s:
        batch = s.query(Batch).first()
        s.add(Shipment(tenant_id=a.tenant, shipment_ref=ref, batch_no=batch.batch_no, leg_no=9, origin="Memphis 3PL DC",
                       destination="Dallas hospital group", carrier="PolarLine Express", departed_at=start, arrived_at=None,
                       expected_loggers=["LG-LIVE1", "LG-LIVE2"], notes="Reefer unit service due."))
    temps, t = [], 5.0
    n = a.minutes // 5
    for i in range(n):
        if i > n * 0.55:  # reefer degrading toward 14 °C ambient
            t += (14 - t) / 18
        temps.append(t)
    secret = get_settings().webhook_hmac_secret.encode()
    for chunk in range(0, n, 6):
        rows = [{"shipment_ref": ref, "logger_id": lg, "timestamp": (start + timedelta(minutes=5 * i)).isoformat(),
                 "temperature": round(temps[i] + rng.gauss(0, 0.06) + off, 2)}
                for i in range(chunk, min(n, chunk + 6)) for lg, off in (("LG-LIVE1", 0), ("LG-LIVE2", -0.2))]
        raw = json.dumps({"readings": rows}).encode()
        r = httpx.post(f"{a.api}/api/v1/ingest/readings", content=raw, headers={
            "X-Kelvin-Tenant": a.tenant, "X-Signature": hmac.new(secret, raw, hashlib.sha256).hexdigest()})
        r.raise_for_status()
        if a.realtime:
            time.sleep(3)
    print(json.dumps({"shipment_ref": ref, "readings": n * 2, "last_temp": round(temps[-1], 2)}))


if __name__ == "__main__":
    main()
