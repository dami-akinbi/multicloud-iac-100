import base64
import io
import xml.etree.ElementTree as ET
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

    chat_res = client.post(
        "/chat",
        json={"prompt": "What is the monthly cost of Cloud Run in this spreadsheet?", "file_id": fid},
    )
    assert chat_res.status_code == 201
    turn = chat_res.json()["turn"]
    assert "142.5" in turn["response_text"]
    assert turn["report_uri"].startswith("memory://reports/")
    assert "routing_status" in turn["nerds_stats"]


def test_image_generation_no_truncation_and_valid_xml():
    client.post("/demo/reset")
    long_prompt = "Create a dreamy, cinematic iPhone lock-screen wallpaper inspired by a romantic street in Paris and the Eiffel Tower"
    img_res = client.post(
        "/images/generate",
        json={
            "prompt": long_prompt,
            "style": "cinematic-wallpaper",
            "aspect_ratio": "9:16",
        },
    )
    assert img_res.status_code == 201
    turn = img_res.json()["turn"]
    assert turn["turn_type"] == "IMAGE_GENERATION"
    assert turn["image_data_uri"].startswith("data:image/svg+xml;base64,")

    b64_payload = turn["image_data_uri"].split(",", 1)[1]
    svg_xml = base64.b64decode(b64_payload).decode("utf-8")
    root = ET.fromstring(svg_xml)
    assert root.tag.endswith("svg")
    # Ensure Eiffel Tower is preserved and not truncated at 78 characters
    assert "Eiffel Tower" in svg_xml
