from __future__ import annotations

import io
import json
import zipfile

import pytest

from conftest import SAMPLE_DIR, login, make_email, register_user, upload_and_require_ready, upload_bytes, upload_sample, wait_for_job


def _admin(client):
    return login(client, "admin@example.com", "AdminPass123!")


def test_registration_login_profile_and_password_flow(client):
    email = make_email("auth")
    r = client.post("/api/auth/register", json={"email": email, "password": "short", "full_name": "A", "organization": ""})
    assert r.status_code == 422  # password too short
    r = client.post("/api/auth/register", json={"email": "not-an-email", "password": "Password123!", "full_name": "A"})
    assert r.status_code == 422

    user = register_user(client, "auth", "Ada Lovelace")
    h = user["headers"]
    assert user["user"]["role"] == "user" and user["user"]["is_active"] is True
    assert "password" not in user["user"] and "password_hash" not in user["user"]

    # Duplicate registration is rejected regardless of email case.
    dup = client.post("/api/auth/register", json={"email": user["email"].upper(), "password": "Password123!", "full_name": "Copy"})
    assert dup.status_code == 409

    # Wrong password and unknown email give the same generic error.
    bad = client.post("/api/auth/login", json={"email": user["email"], "password": "WrongPassword1!"})
    assert bad.status_code == 401 and "Incorrect email or password" in bad.json()["detail"]
    unknown = client.post("/api/auth/login", json={"email": "nobody_" + email, "password": "Password123!"})
    assert unknown.status_code == 401

    # OAuth2 form login works for Swagger.
    token = client.post("/api/auth/token", data={"username": user["email"], "password": user["password"]})
    assert token.status_code == 200 and token.json()["access_token"]

    me = client.get("/api/auth/me", headers=h)
    assert me.status_code == 200 and me.json()["email"] == user["email"]
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"}).status_code == 401

    updated = client.patch("/api/auth/me", headers=h, json={"full_name": "Ada Byron", "organization": "Analytical Engines"})
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Ada Byron" and updated.json()["organization"] == "Analytical Engines"

    wrong = client.post("/api/auth/change-password", headers=h, json={"current_password": "Nope12345!", "new_password": "NewPassword456!"})
    assert wrong.status_code == 400
    same = client.post("/api/auth/change-password", headers=h, json={"current_password": user["password"], "new_password": user["password"]})
    assert same.status_code == 400
    changed = client.post("/api/auth/change-password", headers=h, json={"current_password": user["password"], "new_password": "NewPassword456!"})
    assert changed.status_code == 200
    assert client.post("/api/auth/login", json={"email": user["email"], "password": user["password"]}).status_code == 401
    assert client.post("/api/auth/login", json={"email": user["email"], "password": "NewPassword456!"}).status_code == 200


def test_inspect_upload_validation_duplicates_and_limits(client):
    user = register_user(client, "upload")
    h = user["headers"]

    # Inspect xlsx: sheet names are returned; content-based detection overrides a wrong extension.
    with (SAMPLE_DIR / "inventory.xlsx").open("rb") as fh:
        r = client.post("/api/files/inspect", headers=h, files={"file": ("inventory.xlsx", fh, "application/octet-stream")})
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["format"] == "xlsx" and info["supported"] is True
    assert info["sheets"] == ["Inventory", "Suppliers"]
    assert info["duplicate_dataset_id"] is None

    with (SAMPLE_DIR / "monthly_report.pdf").open("rb") as fh:
        r = client.post("/api/files/inspect", headers=h, files={"file": ("monthly_report.pdf", fh, "application/octet-stream")})
    info = r.json()
    assert info["format"] == "pdf" and info["supported"] is True and info["table_count"] >= 1

    renamed_bytes = (SAMPLE_DIR / "sales_clean.csv").read_bytes()
    r = client.post("/api/files/inspect", headers=h, files={"file": ("sales.xlsx", renamed_bytes, "application/octet-stream")})
    info = r.json()
    assert info["format"] == "csv"
    assert any("content was detected as CSV" in w for w in info["warnings"])

    # Empty file
    empty = client.post("/api/datasets/upload", headers=h, files={"file": ("empty.csv", b"", "text/csv")})
    assert empty.status_code == 422

    # Unsupported ZIP archive -> 415 with explanation
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("notes.txt", "archive content")
    zipped = client.post("/api/datasets/upload", headers=h, files={"file": ("archive.zip", buffer.getvalue(), "application/zip")})
    assert zipped.status_code == 415
    assert "ZIP archive" in zipped.json()["detail"]

    # Oversized upload -> 413 (test limit is 2 MB)
    oversized = client.post("/api/datasets/upload", headers=h, files={"file": ("big.csv", b"a,b\n" + b"1,2\n" * 600000, "text/csv")})
    assert oversized.status_code == 413
    assert "upload limit" in oversized.json()["detail"]

    # Upload one file asynchronously and watch the ETL job finish.
    first = upload_sample(client, h, "sales_clean.csv")
    assert first["response"].status_code == 202
    job = wait_for_job(client, h, first["job"]["id"])
    assert job["status"] == "completed" and job["progress"] == 100 and job["stage"] == "completed"
    assert job["rows_loaded"] == 324 and job["rows_extracted"] == 326 and job["duplicate_records"] == 2
    assert job["duration_ms"] is not None and job["logs"]
    ds = client.get(f"/api/datasets/{first['dataset']['id']}", headers=h).json()
    assert ds["status"] == "ready" and ds["row_count"] == 324 and ds["quality_score"] > 85

    # Duplicate file upload is rejected with a clear message; inspect also flags it.
    dup = upload_sample(client, h, "sales_clean.csv", wait=False)["response"]
    assert dup.status_code == 409
    assert "already uploaded" in dup.json()["detail"]
    with (SAMPLE_DIR / "sales_clean.csv").open("rb") as fh:
        r = client.post("/api/files/inspect", headers=h, files={"file": ("copy_of_sales.csv", fh, "application/octet-stream")})
    assert r.json()["duplicate_dataset_id"] == ds["id"]

    # Cancelling an already completed job is a conflict.
    cancel = client.post(f"/api/jobs/{job['id']}/cancel", headers=h)
    assert cancel.status_code == 409 and "already completed" in cancel.json()["detail"]

    # List, search and paginate datasets.
    listing = client.get("/api/datasets?search=sales&page=1&page_size=10", headers=h).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == ds["id"]
    assert listing["items"][0]["latest_job"]["status"] == "completed"
    assert client.get("/api/datasets?status=failed", headers=h).json()["total"] == 0
    assert client.get("/api/jobs", headers=h).json()["total"] >= 1

    # Delete removes the dataset and its files; a second delete is 404.
    assert client.delete(f"/api/datasets/{ds['id']}", headers=h).status_code == 204
    assert client.get(f"/api/datasets/{ds['id']}", headers=h).status_code == 404
    assert client.delete(f"/api/datasets/{ds['id']}", headers=h).status_code == 404
    # The same file can be uploaded again after deletion because the duplicate no longer exists.
    again = upload_and_require_ready(client, h, "sales_clean.csv")
    assert again["dataset"]["row_count"] == 324


def test_failed_etl_is_reported_and_can_be_retried(client):
    user = register_user(client, "failure")
    h = user["headers"]
    corrupt = upload_bytes(client, h, "broken.pdf", b"%PDF-1.7\nnot a real pdf body")
    assert corrupt["job"]["status"] == "failed"
    assert "PDF" in corrupt["job"]["error"] and corrupt["job"]["error"]
    ds_id = corrupt["dataset"]["id"]
    assert corrupt["dataset"]["status"] == "failed" and corrupt["dataset"]["error"]
    assert client.get(f"/api/datasets/{ds_id}/analytics", headers=h).status_code == 409
    assert client.get(f"/api/datasets/{ds_id}/visualizations", headers=h).status_code == 409
    assert client.get(f"/api/datasets/{ds_id}/quality", headers=h).status_code == 409
    assert client.get(f"/api/datasets/{ds_id}/rows", headers=h).status_code == 409
    assert client.post(f"/api/datasets/{ds_id}/forecast", headers=h, json={"horizon": 3}).status_code == 409
    assert client.post(f"/api/datasets/{ds_id}/reports", headers=h, json={"format": "pdf"}).status_code == 409

    retry = client.post(f"/api/jobs/{corrupt['job']['id']}/retry", headers=h)
    assert retry.status_code == 202, retry.text
    job2 = wait_for_job(client, h, retry.json()["job"]["id"])
    assert job2["status"] == "failed"
    # Retrying a failed job is allowed again; retrying a completed/failed job via the same endpoint remains valid only for failed/cancelled.
    assert client.post(f"/api/jobs/{corrupt['job']['id']}/retry", headers={"Authorization": "Bearer invalid"}).status_code == 401
    # A missing original file cannot be reprocessed.
    from app.core.config import settings

    original = f"uploads/{user['user']['id']}/{ds_id}/original/broken.pdf"
    from app.storage import storage

    storage.delete_prefix(f"uploads/{user['user']['id']}/{ds_id}")
    assert not storage.exists(original)
    reprocess = client.post(f"/api/datasets/{ds_id}/reprocess", headers=h, json={})
    assert reprocess.status_code == 409 and "no longer stored" in reprocess.json()["detail"]

    # Errors are visible to administrators (without dataset contents).
    admin = _admin(client)
    errors = client.get("/api/admin/errors", headers=admin["headers"]).json()
    assert errors["total"] >= 2
    assert any("PDF" in item["message"] for item in errors["items"])


def test_multiple_formats_through_upload_api(client):
    user = register_user(client, "multiformat")
    h = user["headers"]
    expectations = [("customers.json", 12, "json"), ("expenses.csv", 72, "csv"), ("monthly_report.pdf", 12, "pdf"), ("inventory.xlsx", 6, "xlsx"), ("products.parquet", 6, "parquet"), ("events.avro", 40, "avro"), ("employees.docx", 6, "docx"), ("feedback.xml", 12, "xml")]
    uploaded = {}
    for filename, rows, fmt in expectations:
        result = upload_and_require_ready(client, h, filename)
        ds = result["dataset"]
        assert ds["row_count"] == rows, f"{filename}: {ds['row_count']} != {rows}"
        assert ds["format"] == fmt
        assert ds["quality_score"] is not None and ds["column_count"] > 0
        uploaded[filename] = ds

    # Workbook sheet selection at upload time (a second user uploads the same workbook with another sheet selected).
    sheet_user = register_user(client, "sheets")
    sheet_up = upload_and_require_ready(client, sheet_user["headers"], "inventory.xlsx", data={"sheet_name": "Suppliers", "name": "Suppliers sheet"})
    assert sheet_up["dataset"]["row_count"] == 3
    assert sheet_up["dataset"]["name"] == "Suppliers sheet"
    assert "supplier_name" in {c["name"] for c in sheet_up["dataset"]["schema"]}
    assert "product" not in {c["name"] for c in sheet_up["dataset"]["schema"]}

    # PDF table analysis: 6 monthly rows are enough for KPIs and charts, not enough for a forecast.
    pdf = uploaded["monthly_report.pdf"]
    analysis = client.get(f"/api/datasets/{pdf['id']}/analytics", headers=h).json()
    assert analysis["business"]["revenue"]["total"] > 0
    assert analysis["business"]["date_range"] is not None
    forecast = client.post(f"/api/datasets/{pdf['id']}/forecast", headers=h, json={"horizon": 3}).json()
    assert forecast["available"] is False
    assert "at least 8" in forecast["reason"]

    # Excel inventory analysis: quantity + negative stock anomaly.
    inv = uploaded["inventory.xlsx"]
    inv_analysis = client.get(f"/api/datasets/{inv['id']}/analytics", headers=h).json()
    assert inv_analysis["business"]["inventory"]["negative_values"] == 1
    inv_insights = client.get(f"/api/datasets/{inv['id']}/insights", headers=h).json()
    assert any(i["id"] == "inventory" for i in inv_insights["insights"])
    assert inv_insights["ai"]["used"] is False

    # Reprocess the invoice-style PDF? Instead reprocess the workbook with another sheet via the reprocess endpoint.
    reprocessed = client.post(f"/api/datasets/{inv['id']}/reprocess", headers=h, json={"sheet_name": "Suppliers"})
    assert reprocessed.status_code == 202
    job = wait_for_job(client, h, reprocessed.json()["job"]["id"])
    assert job["status"] == "completed" and job["rows_loaded"] == 3
    detail = client.get(f"/api/datasets/{inv['id']}", headers=h).json()
    assert detail["row_count"] == 3 and "supplier_name" in {c["name"] for c in detail["schema"]}

    # Another user cannot see any of these datasets.
    other = register_user(client, "other")
    assert client.get("/api/datasets", headers=other["headers"]).json()["total"] == 0
    assert client.get(f"/api/datasets/{pdf['id']}", headers=other["headers"]).status_code == 404


def test_multi_file_integration_join_preview_execute_and_union(client):
    user = register_user(client, "integrations")
    h = user["headers"]
    sales = upload_and_require_ready(client, h, "sales_clean.csv")["dataset"]
    customers = upload_and_require_ready(client, h, "customers.json")["dataset"]

    suggestions = client.get("/api/integrations/suggestions", headers=h)
    assert suggestions.status_code == 200, suggestions.text
    items = suggestions.json()["suggestions"]
    cand = next((s for s in items if s["how"] != "union" and s["left_key"] == "customer_id" and {s["left_dataset_id"], s["right_dataset_id"]} == {sales["id"], customers["id"]}), None)
    assert cand is not None, items
    assert cand["left_dataset_id"] == sales["id"] and cand["right_dataset_id"] == customers["id"]  # larger table is the base
    assert cand["confidence"] >= 0.6 and cand["overlap_pct"] == 100.0
    assert cand["how"] in ("left", "inner")
    assert any("unique" in reason.lower() or "match" in reason.lower() for reason in cand["reasons"])

    # Preview first.
    preview_req = {"left_dataset_id": sales["id"], "right_dataset_id": customers["id"], "how": cand["how"], "left_key": "customer_id", "right_key": "customer_id"}
    r = client.post("/api/integrations/preview", headers=h, json=preview_req)
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["result_rows"] == 324  # left join or inner join with unique customer keys
    assert "segment" in preview["columns"] and "customer_id" in preview["columns"]
    assert len(preview["rows"]) <= 25
    assert all("segment" in row for row in preview["rows"])

    # Execute the join into a new dataset.
    r = client.post("/api/integrations", headers=h, json={**preview_req, "name": "Sales enriched with customers"})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["integration"]["result_dataset_id"] == created["dataset"]["id"]
    integrated = client.get(f"/api/datasets/{created['dataset']['id']}", headers=h).json()
    assert integrated["status"] == "ready" and integrated["source"] == "integration"
    assert integrated["row_count"] == 324 and integrated["column_count"] == 18
    names = {c["name"] for c in integrated["schema"]}
    assert {"segment", "loyalty_tier", "address_country", "revenue", "cost"} <= names
    assert integrated["extraction_meta"]["derivation"]["how"] == cand["how"]
    assert integrated["source_dataset_ids"] == [sales["id"], customers["id"]]
    # The integrated dataset is first-class: analytics, visualizations and reports work on it.
    analysis = client.get(f"/api/datasets/{integrated['id']}/analytics", headers=h)
    assert analysis.status_code == 200, analysis.text
    business = analysis.json()["business"]
    base_analysis = client.get(f"/api/datasets/{sales['id']}/analytics", headers=h).json()["business"]
    assert business["revenue"]["total"] == pytest.approx(base_analysis["revenue"]["total"], abs=0.05)
    assert business["profit"]["value"] == pytest.approx(base_analysis["profit"]["value"], abs=0.1)
    assert business["customers"] is not None
    region_chart = client.get(f"/api/datasets/{integrated['id']}/visualizations", headers=h).json()
    assert any(c["type"] == "donut" for c in region_chart["charts"])
    # Integration cannot be reprocessed as a file, and its quality report is available.
    assert client.post(f"/api/datasets/{integrated['id']}/reprocess", headers=h, json={}).status_code == 400
    assert client.get(f"/api/datasets/{integrated['id']}/quality", headers=h).status_code == 200
    history = client.get("/api/integrations", headers=h).json()["items"]
    assert any(item["result_dataset_id"] == integrated["id"] for item in history)

    # Invalid join requests fail clearly.
    bad_type = client.post("/api/integrations/preview", headers=h, json={"left_dataset_id": sales["id"], "right_dataset_id": customers["id"], "how": "inner", "left_key": "revenue", "right_key": "customer_name"})
    assert bad_type.status_code == 422 and "incompatible types" in bad_type.json()["detail"]
    missing_key = client.post("/api/integrations/preview", headers=h, json={"left_dataset_id": sales["id"], "right_dataset_id": customers["id"], "how": "left", "left_key": "no_such_key", "right_key": "customer_id"})
    assert missing_key.status_code == 422 and "does not exist" in missing_key.json()["detail"]
    same_dataset = client.post("/api/integrations/preview", headers=h, json={"left_dataset_id": sales["id"], "right_dataset_id": sales["id"], "how": "inner", "left_key": "customer_id", "right_key": "customer_id"})
    assert same_dataset.status_code == 422
    union_wrong = client.post("/api/integrations/preview", headers=h, json={"left_dataset_id": sales["id"], "right_dataset_id": customers["id"], "how": "union"})
    assert union_wrong.status_code == 422 and "UNION needs the same columns" in union_wrong.json()["detail"]

    # UNION ALL: split one CSV into two same-schema files.
    raw_lines = (SAMPLE_DIR / "sales_clean.csv").read_text(encoding="utf-8").splitlines()
    file1 = ("\n".join(raw_lines[:165]) + "\n").encode()
    file2 = ("\n".join([raw_lines[0]] + raw_lines[165:]) + "\n").encode()
    up1 = upload_bytes(client, h, "part1.csv", file1)
    assert up1["job"]["status"] == "completed", up1["job"].get("error")
    up2 = upload_bytes(client, h, "part2.csv", file2)
    assert up2["job"]["status"] == "completed", up2["job"].get("error")
    d1, d2 = up1["dataset"]["id"], up2["dataset"]["id"]
    suggestions2 = client.get("/api/integrations/suggestions", headers=h).json()["suggestions"]
    union_sugg = next((s for s in suggestions2 if s["how"] == "union" and {s["left_dataset_id"], s["right_dataset_id"]} == {d1, d2}), None)
    assert union_sugg is not None
    expected_union_rows = up1["dataset"]["row_count"] + up2["dataset"]["row_count"]
    preview_union = client.post("/api/integrations/preview", headers=h, json={"left_dataset_id": union_sugg["left_dataset_id"], "right_dataset_id": union_sugg["right_dataset_id"], "how": "union"})
    assert preview_union.status_code == 200, preview_union.text
    assert preview_union.json()["result_rows"] == expected_union_rows
    create_union = client.post("/api/integrations", headers=h, json={"left_dataset_id": union_sugg["left_dataset_id"], "right_dataset_id": union_sugg["right_dataset_id"], "how": "union", "name": "Sales combined"})
    assert create_union.status_code == 201, create_union.text
    union_ds = client.get(f"/api/datasets/{create_union.json()['dataset']['id']}", headers=h).json()
    assert union_ds["row_count"] == expected_union_rows
    assert union_ds["extraction_meta"]["derivation"]["how"] == "union"


def test_user_data_isolation_and_admin_permissions(client):
    owner = register_user(client, "owner")
    intruder = register_user(client, "intruder")
    oh, ih = owner["headers"], intruder["headers"]
    up = upload_and_require_ready(client, oh, "messy_sales.csv")
    ds_id = up["dataset"]["id"]
    job_id = up["job"]["id"]

    # Create analytics, history and a report for the owner.
    client.get(f"/api/datasets/{ds_id}/analytics", headers=oh)
    client.get(f"/api/datasets/{ds_id}/insights", headers=oh)
    history = client.get("/api/history", headers=oh).json()["items"]
    hist_id = history[0]["id"]
    report = client.post(f"/api/datasets/{ds_id}/reports", headers=oh, json={"format": "json"}).json()
    report_id = report["id"]

    # Every owner-scoped endpoint returns 404 for the intruder (does not reveal existence).
    for method, path in [
        ("get", f"/api/datasets/{ds_id}"),
        ("get", f"/api/datasets/{ds_id}/rows"),
        ("get", f"/api/datasets/{ds_id}/quality"),
        ("get", f"/api/datasets/{ds_id}/profile"),
        ("get", f"/api/datasets/{ds_id}/analytics"),
        ("get", f"/api/datasets/{ds_id}/visualizations"),
        ("get", f"/api/datasets/{ds_id}/insights"),
        ("get", f"/api/history/{hist_id}"),
        ("delete", f"/api/history/{hist_id}"),
        ("get", f"/api/reports/{report_id}/download"),
        ("delete", f"/api/reports/{report_id}"),
        ("get", f"/api/jobs/{job_id}"),
        ("post", f"/api/jobs/{job_id}/cancel"),
        ("post", f"/api/jobs/{job_id}/retry"),
    ]:
        resp = getattr(client, method)(path, headers=ih)
        assert resp.status_code == 404, f"{method.upper()} {path} returned {resp.status_code}"
    patch_schema = client.patch(f"/api/datasets/{ds_id}/schema", headers=ih, json={"overrides": {"amount": {"semantic": "revenue"}}})
    assert patch_schema.status_code == 404
    assert client.delete(f"/api/datasets/{ds_id}", headers=ih).status_code == 404
    assert client.post(f"/api/datasets/{ds_id}/reprocess", headers=ih, json={}).status_code == 404
    reprocess = client.post(f"/api/jobs/{job_id}/retry", headers=ih)
    assert reprocess.status_code == 404
    # Intruder sees none of the owner's records in lists and cannot use their dataset in integrations.
    assert client.get("/api/datasets", headers=ih).json()["total"] == 0
    assert client.get("/api/jobs", headers=ih).json()["total"] == 0
    assert client.get("/api/reports", headers=ih).json()["total"] == 0
    assert client.get("/api/history", headers=ih).json()["total"] == 0
    assert client.post("/api/integrations/preview", headers=ih, json={"left_dataset_id": ds_id, "right_dataset_id": ds_id, "how": "inner", "left_key": "order_id", "right_key": "order_id"}).status_code == 422
    # Owner still has full access.
    assert client.get(f"/api/datasets/{ds_id}", headers=oh).status_code == 200
    assert client.get(report["download_url"], headers=oh).status_code == 200

    # Non-admin users cannot use admin endpoints.
    for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/jobs", "/api/admin/errors", "/api/admin/api-usage", "/api/admin/config"):
        assert client.get(path, headers=ih).status_code == 403, path
    assert client.get("/api/admin/overview").status_code == 401

    # Administrator can monitor platform metadata, but cannot open private dataset contents via normal endpoints.
    admin = _admin(client)
    ah = admin["headers"]
    assert admin["user"]["role"] == "admin"
    overview = client.get("/api/admin/overview", headers=ah)
    assert overview.status_code == 200, overview.text
    ov = overview.json()
    assert ov["system"]["status"] == "ok" and ov["system"]["database"] == "connected"
    assert ov["users"]["total"] >= 3 and ov["users"]["admins"] >= 1
    assert ov["datasets"]["total"] >= 1 and ov["datasets"]["ready"] >= 1
    assert ov["jobs"]["completed"] >= 1 and ov["jobs"]["by_status"]
    assert ov["storage"]["object_storage_bytes"] > 0 and ov["storage"]["disk"]["total_bytes"] > 0
    assert ov["api"]["requests_total"] > 0 and ov["config"]["ai_configured"] is False
    assert "secret" not in json.dumps(ov["config"]).lower() and "password" not in json.dumps(ov["config"]).lower()

    users = client.get("/api/admin/users?search=owner", headers=ah).json()
    assert users["total"] == 1
    owner_row = users["items"][0]
    assert owner_row["dataset_count"] == 1 and owner_row["storage_bytes"] > 0
    assert "schema" not in owner_row and "rows" not in owner_row  # metadata only, no dataset contents
    jobs = client.get("/api/admin/jobs", headers=ah).json()
    assert jobs["total"] >= 1 and jobs["items"][0]["dataset_name"] and "logs" not in jobs["items"][0]
    assert client.get("/api/admin/api-usage", headers=ah).json()["total"] > 0
    assert client.get("/api/admin/config", headers=ah).json()["secret_key_is_default"] is False

    # An administrator using their own token gets 404 on another user's dataset endpoint (no implicit content access).
    assert client.get(f"/api/datasets/{ds_id}", headers=ah).status_code == 404
    assert client.get(f"/api/datasets/{ds_id}/rows", headers=ah).status_code == 404

    # Self-protection: admin cannot deactivate or demote their own account.
    admin_id = admin["user"]["id"]
    assert client.patch(f"/api/admin/users/{admin_id}", headers=ah, json={"is_active": False}).status_code == 400
    assert client.patch(f"/api/admin/users/{admin_id}", headers=ah, json={"role": "user"}).status_code == 400
    # Deactivate the intruder; they can no longer log in or use their token.
    deactivate = client.patch(f"/api/admin/users/{intruder['user']['id']}", headers=ah, json={"is_active": False})
    assert deactivate.status_code == 200 and deactivate.json()["is_active"] is False
    assert client.post("/api/auth/login", json={"email": intruder["email"], "password": intruder["password"]}).status_code == 403
    assert client.get("/api/auth/me", headers=ih).status_code == 401
    # Reactivate and promote/demote.
    reactivate = client.patch(f"/api/admin/users/{intruder['user']['id']}", headers=ah, json={"is_active": True, "role": "admin"})
    assert reactivate.status_code == 200 and reactivate.json()["role"] == "admin" and reactivate.json()["is_active"] is True
    relog = login(client, intruder["email"], intruder["password"])
    assert client.get("/api/admin/overview", headers=relog["headers"]).status_code == 200
    demote = client.patch(f"/api/admin/users/{intruder['user']['id']}", headers=ah, json={"role": "user"})
    assert demote.status_code == 200
    assert client.get("/api/admin/overview", headers=relog["headers"]).status_code == 403
    assert client.patch("/api/admin/users/does-not-exist", headers=ah, json={"is_active": False}).status_code == 404

    # Owner deletes their dataset + report; everything disappears.
    assert client.delete(f"/api/datasets/{ds_id}", headers=oh).status_code == 204
    assert client.get(f"/api/reports/{report_id}/download", headers=oh).status_code == 404
    assert client.get("/api/history", headers=oh).json()["total"] == 0
    assert client.get("/api/reports", headers=oh).json()["total"] == 0


def test_health_and_invalid_inputs(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    data = health.json()
    assert data["status"] == "ok" and data["version"] == "1.0.0"
    for fmt in ("csv", "xlsx", "json", "xml", "pdf", "docx", "parquet", "avro", "orc", "sql", "sqlite", "png"):
        assert fmt in data["supported_formats"]
    assert client.get("/api/datasets/not-a-real-id").status_code == 401
    user = register_user(client, "inputs")
    h = user["headers"]
    assert client.get("/api/datasets/not-a-real-id", headers=h).status_code == 404
    assert client.get("/api/datasets?page=0", headers=h).status_code == 422
    assert client.get("/api/datasets", headers=h).json()["pages"] == 1
    assert client.post("/api/integrations/preview", headers=h, json={"left_dataset_id": "x", "right_dataset_id": "y", "how": "inner"}).status_code == 404
    assert client.post("/api/integrations", headers=h, json={"left_dataset_id": "x", "right_dataset_id": "y", "how": "cross"}).status_code == 422
    # API documentation is available.
    openapi = client.get("/api/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    for path in ("/api/auth/register", "/api/datasets/upload", "/api/files/inspect", "/api/datasets/{dataset_id}/analytics", "/api/datasets/{dataset_id}/visualizations", "/api/datasets/{dataset_id}/insights", "/api/datasets/{dataset_id}/forecast", "/api/datasets/{dataset_id}/reports", "/api/reports/{report_id}/download", "/api/integrations", "/api/admin/overview"):
        assert path in paths, path
