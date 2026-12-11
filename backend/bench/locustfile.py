"""API load test.  locust -f bench/locustfile.py --headless -u 25 -r 5 -t 45s --host http://localhost:8000 --csv /tmp/kelvin_load"""
import random

from locust import HttpUser, between, task

USERS = ["dana.qa@northwind", "priya.ops@northwind", "sam.qa@meridian"]


class QAUser(HttpUser):
    wait_time = between(0.2, 1.0)

    def on_start(self):
        r = self.client.post("/api/v1/auth/dev-login", json={"username": random.choice(USERS)})
        self.h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        items = self.client.get("/api/v1/cases?limit=50", headers=self.h).json()["items"]
        self.ids = [c["id"] for c in items] or [None]

    @task(5)
    def list_cases(self):
        self.client.get("/api/v1/cases?status=PENDING_QA&limit=25", headers=self.h, name="/cases")

    @task(4)
    def case_detail(self):
        cid = random.choice(self.ids)
        if cid:
            self.client.get(f"/api/v1/cases/{cid}", headers=self.h, name="/cases/{id}")

    @task(2)
    def dashboard(self):
        self.client.get("/api/v1/dashboard", headers=self.h, name="/dashboard")

    @task(1)
    def search(self):
        self.client.post("/api/v1/search", headers=self.h, json={"query": "freezing disposition rule"}, name="/search")
