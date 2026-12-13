import io
import openpyxl
from fastapi.testclient import TestClient
from main import _build_sample_file_bytes, app

client = TestClient(app)


def test_health_and_ui():
    client.post("/demo/reset")
    health_res = client.get("/health")
    assert health_res.status_code == 200
    body = health_res.json()
    assert body["status"] == "healthy"
    assert set(body["allowed_file_formats"]) == {".txt", ".csv", ".xlsx", ".pdf"}

    ui_res = client.get("/ui")
    assert ui_res.status_code == 200
    assert "text/html" in ui_res.headers["content-type"]
    assert "Stats for Nerds" in ui_res.text


def test_strict_file_upload_formats_and_grounded_qa():
    client.post("/demo/reset")

    # 1. Disallowed format (.json) must be rejected with 400
    bad_res = client.post(
        "/files/upload",
        files={"file": ("config.json", b'{"secret": 123}', "application/json")},
    )
    assert bad_res.status_code == 400
    assert ".txt, .csv, .xlsx, .pdf" in bad_res.json()["detail"]

    # 2. Upload valid .txt, .csv, .xlsx, and .pdf files
    for fmt in ("txt", "csv", "xlsx", "pdf"):
        fname, raw, mime = _build_sample_file_bytes(fmt)
        up = client.post("/files/upload", files={"file": (fname, raw, mime)})
        assert up.status_code == 201
        assert up.json()["file"]["extension"] == f".{fmt}"

    # 3. Build custom .xlsx and query it via /chat with Stats for Nerds telemetry
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Service", "Monthly_Cost_USD"])
    ws.append(["Cloud Run", 142.50])
    buf = io.BytesIO()
    wb.save(buf)

    xlsx_up = client.post(
        "/files/upload",
        files={
            "file": (
                "cloud-budget.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert xlsx_up.status_code == 201
    fid = xlsx_up.json()["file"]["file_id"]

    chat_res = client.post(
        "/chat",
        json={"prompt": "What is the monthly cost of Cloud Run in this spreadsheet?", "file_id": fid},
    )
    assert chat_res.status_code == 201
    turn = chat_res.json()["turn"]
    assert "142.5" in turn["response_text"]
    assert turn["nerds_stats"]["total_tokens"] > 0
    assert turn["nerds_stats"]["context_tokens"] > 0
    assert "estimated_cost_usd" in turn["nerds_stats"]


def test_image_generation_and_session_nerds_stats():
    client.post("/demo/reset")
    img_res = client.post(
        "/images/generate",
        json={
            "prompt": "Solar cloud data center in Lagos at sunset",
            "style": "photorealistic",
            "aspect_ratio": "16:9",
        },
    )
    assert img_res.status_code == 201
    turn = img_res.json()["turn"]
    assert turn["turn_type"] == "IMAGE_GENERATION"
    assert turn["image_data_uri"].startswith("data:image/svg+xml;base64,")
    assert turn["nerds_stats"]["total_tokens"] > 0

    sess = client.get("/session").json()
    assert sess["session_totals"]["turn_count"] == 1
    assert sess["session_totals"]["total_tokens"] == turn["nerds_stats"]["total_tokens"]
