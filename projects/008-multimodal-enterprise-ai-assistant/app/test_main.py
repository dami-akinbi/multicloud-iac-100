import base64
import io
from unittest.mock import patch
import openpyxl
from fastapi import HTTPException
from fastapi.testclient import TestClient
from main import _build_sample_file_bytes, app

client = TestClient(app)

SAMPLE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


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
    assert "BYOK" not in ui_res.text


def test_strict_file_upload_formats_and_grounded_qa():
    client.post("/demo/reset")

    bad_res = client.post(
        "/files/upload",
        files={"file": ("config.json", b'{"secret": 123}', "application/json")},
    )
    assert bad_res.status_code == 400
    assert ".txt, .csv, .xlsx, .pdf" in bad_res.json()["detail"]

    for fmt in ("txt", "csv", "xlsx", "pdf"):
        fname, raw, mime = _build_sample_file_bytes(fmt)
        up = client.post("/files/upload", files={"file": (fname, raw, mime)})
        assert up.status_code == 201
        assert up.json()["file"]["extension"] == f".{fmt}"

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

    with patch(
        "main._call_llm_provider",
        return_value=(
            "Cloud Run monthly cost is $142.50.",
            "Vertex AI (gemini-3.8-flash @ global)",
            "LIVE_VERTEX_AI (gemini-3.8-flash HTTP 200)",
            42,
            10,
        ),
    ) as mock_llm:
        chat_res = client.post(
            "/chat",
            json={"prompt": "What is the monthly cost of Cloud Run?", "file_id": fid},
        )
    assert chat_res.status_code == 201
    assert "142.5" in mock_llm.call_args[0][0]
    turn = chat_res.json()["turn"]
    assert "142.50" in turn["response_text"]
    assert turn["report_uri"].startswith("memory://reports/")
    assert turn["nerds_stats"]["routing_status"] == "LIVE_VERTEX_AI (gemini-3.8-flash HTTP 200)"


def test_image_generation_streams_binary_png_and_no_db_base64():
    client.post("/demo/reset")
    with patch(
        "main._call_image_provider",
        return_value=(
            SAMPLE_PNG,
            "image/png",
            "Vertex AI (gemini-3-pro-image @ 2K)",
            "LIVE_VERTEX_IMAGE (gemini-3-pro-image HTTP 200)",
            0.134,
        ),
    ):
        img_res = client.post(
            "/images/generate",
            json={
                "prompt": "A minimalist architectural glass pavilion in warm sunset light",
                "style": "photorealistic",
                "aspect_ratio": "16:9",
            },
        )
    assert img_res.status_code == 201
    turn = img_res.json()["turn"]
    assert turn["turn_type"] == "IMAGE_GENERATION"
    assert turn["image_url"].startswith("/images/img-")
    assert "image_data_uri" not in turn

    fetch_res = client.get(turn["image_url"])
    assert fetch_res.status_code == 200
    assert fetch_res.headers["content-type"] == "image/png"
    assert fetch_res.content == SAMPLE_PNG


def test_upstream_failure_propagates_502_without_fake_fallback():
    client.post("/demo/reset")
    with patch(
        "main._call_image_provider",
        side_effect=HTTPException(status_code=502, detail="Upstream model error"),
    ):
        img_res = client.post(
            "/images/generate",
            json={"prompt": "Any test prompt", "style": "photorealistic", "aspect_ratio": "1:1"},
        )
    assert img_res.status_code == 502
    assert "Upstream model error" in img_res.json()["detail"]
