from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["cloud"] == "local"


def test_ui_endpoint():
    response = client.get("/ui")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Multi-Cloud URL Shortener" in response.text


def test_shorten_redirect_and_stats_flow():
    create_res = client.post(
        "/shorten",
        json={
            "url": "https://github.com/dami-akinbi/multicloud-iac-100",
            "custom_code": "portfolio-100",
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["code"] == "portfolio-100"
    assert created["short_url"].endswith("/portfolio-100")

    dup_res = client.post(
        "/shorten",
        json={
            "url": "https://example.com",
            "custom_code": "portfolio-100",
        },
    )
    assert dup_res.status_code == 409

    redirect_res = client.get("/portfolio-100", follow_redirects=False)
    assert redirect_res.status_code == 302
    assert redirect_res.headers["location"] == "https://github.com/dami-akinbi/multicloud-iac-100"

    stats_res = client.get("/stats/portfolio-100")
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["total_clicks"] == 1
    assert len(stats["recent_events"]) == 1
    assert stats["recent_events"][0]["code"] == "portfolio-100"
