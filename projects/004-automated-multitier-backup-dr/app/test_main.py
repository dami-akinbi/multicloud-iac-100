from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_and_ui():
    client.post("/demo/reset")
    health_res = client.get("/health")
    assert health_res.status_code == 200
    assert health_res.json()["status"] == "healthy"

    ui_res = client.get("/ui")
    assert ui_res.status_code == 200
    assert "text/html" in ui_res.headers["content-type"]
    assert "Automated Multi-Tier Backup" in ui_res.text


def test_lifecycle_tiering_and_ransomware_version_restore():
    client.post("/demo/reset")

    # 1. Upload Hot file (0 days)
    r1 = client.post(
        "/backups/upload",
        json={
            "container": "database-dumps",
            "file_name": "orders-prod.sql",
            "content": "INSERT INTO orders VALUES (1, 250.00);",
            "age_days": 0,
        },
    )
    assert r1.status_code == 201
    f1 = r1.json()["file"]
    assert f1["storage_tier"] == "Hot"
    assert f1["version_count"] == 1
    file_id = f1["file_id"]

    # 2. Simulate ransomware overwrite -> v2 corrupted, v1 preserved
    r2 = client.post(
        "/backups/upload",
        json={
            "container": "database-dumps",
            "file_name": "orders-prod.sql",
            "content": "ENCRYPTED_RANSOMWARE_PAYLOAD",
            "age_days": 0,
            "simulate_ransomware": True,
        },
    )
    assert r2.status_code == 201
    f2 = r2.json()["file"]
    assert f2["status"] == "OVERWRITTEN_ALERT"
    assert f2["version_count"] == 2

    # 3. Restore previous clean version -> v3 RESTORED_CLEAN
    r3 = client.post(f"/backups/{file_id}/restore")
    assert r3.status_code == 200
    f3 = r3.json()["file"]
    assert f3["status"] == "RESTORED_CLEAN"
    assert f3["version_count"] == 3
    assert "INSERT INTO orders" in f3["active_preview"]


def test_cool_archive_tiers_and_daily_digest():
    client.post(
        "/backups/upload",
        json={"container": "documents", "file_name": "audit-q1.pdf", "content": "PDF_BYTES", "age_days": 45},
    )
    client.post(
        "/backups/upload",
        json={"container": "app-assets", "file_name": "legacy-2024.tar.gz", "content": "TAR_BYTES", "age_days": 120},
    )

    digest_res = client.post("/reports/daily-digest")
    assert digest_res.status_code == 200
    digest = digest_res.json()
    assert digest["total_files_protected"] == 3
    assert digest["by_tier"] == {"Hot": 1, "Cool": 1, "Archive": 1}
    assert "3 files protected" in digest["headline"]
