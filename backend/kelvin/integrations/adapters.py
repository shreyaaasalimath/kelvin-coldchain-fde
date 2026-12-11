"""Outbound connector adapters. Each maps Kelvin's canonical action into one customer system's
protocol, auth and schema. All accept an idempotency key so retried deliveries cannot duplicate.

REAL vs SIMULATED: every adapter here talks to `mock_enterprise` (documented contracts in
docs/guides/integrations.md). Swapping the base URL/credentials for a real system is the only
change for systems whose public API matches; real SAP/Veeva/Jira deployments would need mapping review.
"""
from __future__ import annotations

import time
from xml.sax.saxutils import escape

import httpx
from defusedxml import ElementTree as ET

from kelvin.config import get_settings


class PermanentError(Exception):
    """4xx-class errors: retrying will not help → dead-letter immediately."""


class TransientError(Exception):
    """5xx / timeouts / 429: retry with backoff."""


def _raise_for(r: httpx.Response, system: str) -> None:
    if r.status_code == 429 or r.status_code >= 500:
        raise TransientError(f"{system} {r.status_code}: {r.text[:200]}")
    if r.status_code >= 400:
        raise PermanentError(f"{system} {r.status_code}: {r.text[:200]}")


class Adapter:
    name = "base"
    target = "base"

    def __init__(self, tenant: str, client: httpx.AsyncClient):
        self.tenant, self.client, self.base = tenant, client, get_settings().mock_url

    async def send(self, action: str, payload: dict, idem: str) -> dict:  # pragma: no cover
        raise NotImplementedError

    async def read_status(self, batch_no: str) -> str | None:
        return None


class ErpSoapAdapter(Adapter):
    """Legacy SAP-style SOAP endpoint (Northwind). XML in, XML out."""
    name, target = "erp_soap", "erp"

    def _envelope(self, op: str, body: str) -> str:
        return (f'<?xml version="1.0"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
                f'<soap:Header><IdempotencyKey>{{idem}}</IdempotencyKey></soap:Header><soap:Body><{op}>{body}</{op}>'
                f'</soap:Body></soap:Envelope>')

    async def send(self, action: str, payload: dict, idem: str) -> dict:
        if action != "set_batch_status":
            raise PermanentError(f"erp_soap does not support {action}")
        body = (f"<Batch>{escape(payload['batch_no'])}</Batch><Status>{escape(payload['status'])}</Status>"
                f"<Reason>{escape(payload.get('reason', ''))[:120]}</Reason>")
        xml = self._envelope("SetBatchStatus", body).replace("{idem}", escape(idem))
        r = await self.client.post(f"{self.base}/erp/soap", content=xml,
                                   headers={"Content-Type": "text/xml", "SOAPAction": "SetBatchStatus",
                                            "X-Tenant": self.tenant}, timeout=10)
        _raise_for(r, "erp_soap")
        root = ET.fromstring(r.text)
        doc = root.find(".//DocumentNumber")
        return {"document_number": doc.text if doc is not None else None}

    async def read_status(self, batch_no: str) -> str | None:
        xml = self._envelope("GetBatchStatus", f"<Batch>{escape(batch_no)}</Batch>").replace("{idem}", "read")
        r = await self.client.post(f"{self.base}/erp/soap", content=xml,
                                   headers={"Content-Type": "text/xml", "SOAPAction": "GetBatchStatus", "X-Tenant": self.tenant})
        _raise_for(r, "erp_soap")
        st = ET.fromstring(r.text).find(".//Status")
        return st.text if st is not None else None


class OrderHubAdapter(Adapter):
    """Modern REST ERP (Meridian): lot holds instead of batch statuses — a schema mapping concern."""
    name, target = "orderhub_rest", "erp"
    STATUS_MAP = {"QUALITY_HOLD": ("hold", "quality"), "UNRESTRICTED": ("release", None), "BLOCKED": ("hold", "destroy")}

    async def send(self, action: str, payload: dict, idem: str) -> dict:
        verb, reason = self.STATUS_MAP[payload["status"]]
        r = await self.client.post(f"{self.base}/orderhub/api/lots/{payload['batch_no']}/{verb}",
                                   json={"reason_code": reason, "note": payload.get("reason", "")},
                                   headers={"Idempotency-Key": idem, "X-Tenant": self.tenant}, timeout=10)
        _raise_for(r, "orderhub")
        return r.json()

    async def read_status(self, batch_no: str) -> str | None:
        r = await self.client.get(f"{self.base}/orderhub/api/lots/{batch_no}", headers={"X-Tenant": self.tenant})
        _raise_for(r, "orderhub")
        j = r.json()
        if j["hold"] is None:
            return "UNRESTRICTED"
        return "BLOCKED" if j["hold"] == "destroy" else "QUALITY_HOLD"


class QmsRestAdapter(Adapter):
    """Veeva-style QMS with OAuth2 client-credentials; token cached until expiry."""
    name, target = "qms_rest", "quality"
    _token: tuple[str, float] | None = None

    async def _auth(self) -> str:
        if self._token and self._token[1] > time.time() + 30:
            return self._token[0]
        r = await self.client.post(f"{self.base}/qms/oauth/token",
                                   data={"grant_type": "client_credentials", "client_id": f"kelvin-{self.tenant}",
                                         "client_secret": "dev-qms-secret"})
        _raise_for(r, "qms_auth")
        j = r.json()
        QmsRestAdapter._token = (j["access_token"], time.time() + j["expires_in"])
        return j["access_token"]

    async def send(self, action: str, payload: dict, idem: str) -> dict:
        tok = await self._auth()
        r = await self.client.post(f"{self.base}/qms/api/deviations", json=payload,
                                   headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": idem, "X-Tenant": self.tenant})
        if r.status_code == 401:
            QmsRestAdapter._token = None
            raise TransientError("qms token rejected; will re-authenticate")
        _raise_for(r, "qms")
        return r.json()


class JiraAdapter(Adapter):
    name, target = "jira", "quality"

    async def send(self, action: str, payload: dict, idem: str) -> dict:
        issue = {"fields": {"project": {"key": "QA"}, "issuetype": {"name": "Deviation"},
                            "summary": payload["title"][:250], "description": payload["description"],
                            "labels": ["kelvin", payload["severity"]]}}
        r = await self.client.post(f"{self.base}/jira/rest/api/2/issue", json=issue,
                                   headers={"Idempotency-Key": idem, "X-Tenant": self.tenant})
        _raise_for(r, "jira")
        return r.json()


class TeamsAdapter(Adapter):
    name, target = "teams", "notify"

    async def send(self, action: str, payload: dict, idem: str) -> dict:
        card = {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive",
                "content": {"type": "AdaptiveCard", "body": [{"type": "TextBlock", "text": payload["text"]}]}}]}
        r = await self.client.post(f"{self.base}/chat/teams/{self.tenant}", json=card, headers={"Idempotency-Key": idem})
        _raise_for(r, "teams")
        return {"ok": True}


class SlackAdapter(Adapter):
    name, target = "slack", "notify"

    async def send(self, action: str, payload: dict, idem: str) -> dict:
        r = await self.client.post(f"{self.base}/chat/slack/{self.tenant}", json={"text": payload["text"]},
                                   headers={"Idempotency-Key": idem})
        _raise_for(r, "slack")
        return {"ok": True}


ADAPTERS: dict[str, type[Adapter]] = {a.name: a for a in
                                      [ErpSoapAdapter, OrderHubAdapter, QmsRestAdapter, JiraAdapter, TeamsAdapter, SlackAdapter]}
