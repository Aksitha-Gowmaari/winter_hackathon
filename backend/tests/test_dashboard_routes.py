from fastapi.testclient import TestClient
from backend.app.main import app
client=TestClient(app)
def test_dashboard_contracts():
    assert client.get("/grid").status_code==200
    assert client.get("/risk").json()["is_demo"] is True
    assert client.get("/forecast").json()["status"]=="not_configured"
    assert client.get("/alerts").json()["is_demo"] is True
def test_subscription_does_not_claim_delivery():
    r=client.post("/subscribe",json={"email":"demo@example.com"})
    assert r.status_code==200 and r.json()["notification_sent"] is False
def test_route_does_not_fabricate_score():
    r=client.post("/score-route",json={"coordinates":[{"latitude":28.6,"longitude":77.2},{"latitude":28.7,"longitude":77.1}]})
    assert r.status_code==200 and r.json()["risk_score"] is None
