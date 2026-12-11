"""Inbound source adapters, selected by tenant manifest (`ingestion.source`).

- logger_cloud: paginated REST API with bearer key, cursor checkpoints, 429/5xx aware retries.
- csv_drop: SFTP-style drop folder of CSV files that arrive late, duplicated and out of order.
Adding a customer with a new logger vendor = one new adapter class registered in SOURCES.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import os
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx

from kelvin.config import get_settings
from kelvin.ingestion.contracts import apply_column_map
from kelvin.tenancy.manifest import TenantManifest


@dataclass
class RawBatch:
    source_key: str  # checkpoint key (e.g. "logger_cloud:SH123" or "csv:file.csv")
    rows: list[dict]  # canonical keys: shipment_ref, logger_id, timestamp, temperature
    cursor: str  # new checkpoint value after this batch


class SourceError(Exception):
    pass


class LoggerCloudSource:
    name = "logger_cloud"

    def __init__(self, manifest: TenantManifest, client: httpx.AsyncClient | None = None):
        self.m = manifest
        self.base = os.environ.get(manifest.ingestion.options.get("base_url_env", ""), get_settings().mock_url)
        self.key = os.environ.get(manifest.ingestion.options.get("api_key_secret", ""), "dev-logger-key")
        self.client = client

    async def _get(self, client: httpx.AsyncClient, url: str, params: dict) -> dict:
        delay = 0.2
        for attempt in range(6):
            try:
                r = await client.get(url, params=params, headers={"Authorization": f"Bearer {self.key}"}, timeout=10)
            except httpx.TransportError as e:
                err = f"transport: {e}"
            else:
                if r.status_code == 200:
                    return r.json()
                if r.status_code == 429:
                    delay = float(r.headers.get("Retry-After", delay))
                elif r.status_code < 500:
                    raise SourceError(f"logger cloud {r.status_code}: {r.text[:200]}")
                err = f"http {r.status_code}"
            await asyncio.sleep(delay + random.uniform(0, delay / 2))
            delay = min(delay * 2, 5)
        raise SourceError(f"logger cloud unavailable after retries ({err})")

    async def fetch(self, shipment_ref: str, cursor: str | None) -> AsyncIterator[RawBatch]:
        url = f"{self.base}/loggercloud/v1/shipments/{shipment_ref}/readings"
        own = self.client is None
        client = self.client or httpx.AsyncClient()
        try:
            cur = cursor or ""
            while True:
                page = await self._get(client, url, {"cursor": cur, "limit": 500})
                rows = [{"shipment_ref": shipment_ref, "logger_id": it["logger"], "timestamp": it["time"],
                         "temperature": it["celsius"]} for it in page["items"]]
                cur = page.get("next_cursor") or cur
                yield RawBatch(f"logger_cloud:{shipment_ref}", rows, cur)
                if not page.get("next_cursor"):
                    break
        finally:
            if own:
                await client.aclose()


class CsvDropSource:
    name = "csv_drop"

    def __init__(self, manifest: TenantManifest, drop_dir: Path | None = None):
        self.m = manifest
        env = manifest.ingestion.options.get("drop_dir_env", "")
        base = Path(os.environ.get(env) or get_settings().drop_dir)
        self.dir = Path(drop_dir) if drop_dir else base / manifest.slug
        self.colmap = manifest.ingestion.options.get("column_map", {})

    def pending_files(self, seen_hashes: set[str]) -> list[tuple[Path, str]]:
        out = []
        for p in sorted(self.dir.glob("*.csv")):
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            if h not in seen_hashes:  # identical re-sends are skipped at file level
                out.append((p, h))
        return out

    def read(self, path: Path) -> list[dict]:
        with open(path, newline="") as fh:
            return [apply_column_map(r, self.colmap) for r in csv.DictReader(fh)]


SOURCES = {"logger_cloud": LoggerCloudSource, "csv_drop": CsvDropSource}
