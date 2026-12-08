"""Request guard, upload gate and consistent errors (spec 3.4, 3.7.2, 3.8)."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.config import MB
from app.errors import ApiError
from app.main import create_app
from app.web import UploadGate
from conftest import JPEG_HEADERS, make_jpeg, media_files, upload


def error_code(response) -> str:
    return response.json()["error"]["code"]


# --- Body size ---------------------------------------------------------


def test_declared_oversize_upload_rejected_before_reading(client, settings):
    response = upload(client, b"\xff" * (10 * MB + 1))
    assert response.status_code == 413
    assert error_code(response) == "PAYLOAD_TOO_LARGE"
    assert media_files(settings) == []


def test_oversize_upload_without_content_length_rejected_by_counting(client, settings):
    def chunks():  # a generator makes httpx send Transfer-Encoding: chunked, no Content-Length
        for _ in range(11):
            yield b"\xff" * MB

    response = client.post("/api/media", content=chunks(), headers=JPEG_HEADERS)
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert error_code(response) == "PAYLOAD_TOO_LARGE"
    assert media_files(settings) == []


def test_upload_exactly_at_limit_is_not_rejected_for_size(client):
    # Exactly 10 MB passes the size guard; it then fails content validation instead.
    response = upload(client, b"\xff\xd8\xff" + b"\x00" * (10 * MB - 3))
    assert response.status_code == 422


def test_json_endpoints_have_small_body_limit(client):
    response = client.post(
        "/api/integrity/references",
        content=b'{"label": "' + b"x" * (64 * 1024) + b'"}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert error_code(response) == "PAYLOAD_TOO_LARGE"


def test_invalid_content_length_rejected(client):
    response = client.post("/api/media", content=make_jpeg(), headers={**JPEG_HEADERS, "Content-Length": "abc"})
    assert response.status_code == 400


# --- Host and cross-origin protection ----------------------------------------


def test_unknown_host_rejected(settings):
    with TestClient(create_app(settings), base_url="http://evil.example") as other:
        response = other.get("/api/health")
    assert response.status_code == 400
    assert error_code(response) == "INVALID_HOST"


def test_localhost_with_port_and_loopback_ip_allowed(settings):
    for base in ("http://localhost:4200", "http://127.0.0.1:8000"):
        with TestClient(create_app(settings), base_url=base) as other:
            assert other.get("/api/health").status_code == 200


def test_cross_origin_post_rejected(client, settings):
    response = upload(client, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "https://evil.example"})
    assert response.status_code == 403
    assert error_code(response) == "CROSS_ORIGIN_REJECTED"
    assert media_files(settings) == []


def test_cross_site_fetch_metadata_rejected(client):
    response = upload(client, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403


def test_same_origin_post_allowed(client):
    response = upload(client, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "http://localhost:4200"})
    assert response.status_code == 201


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:9999",  # same hostname, unapproved port
        "https://localhost",  # same hostname and default port, different scheme
        "https://localhost:4200",  # approved development origin, wrong scheme
        "http://127.0.0.1",  # different hostname for the same machine
        "null",  # opaque origin (sandboxed frame or local file)
    ],
)
def test_unapproved_origins_rejected(client, settings, origin):
    response = upload(client, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": origin})
    assert response.status_code == 403
    assert error_code(response) == "CROSS_ORIGIN_REJECTED"
    assert media_files(settings) == []


def test_own_origin_allowed_for_production_same_origin_serving(settings):
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as same_origin:
        allowed = upload(same_origin, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "http://127.0.0.1:8000"})
        other_port = upload(same_origin, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "http://127.0.0.1:8001"})
    assert allowed.status_code == 201
    assert other_port.status_code == 403


def test_default_port_is_normalised(client):
    response = upload(client, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "http://localhost:80"})
    assert response.status_code == 201


@pytest.mark.parametrize(
    "origin",
    [
        "http://[::1",
        "http://localhost:abc",
        "http://localhost:99999",
        "localhost:4200",
        "http://localhost:4200/path",
        "http://user@localhost:4200",
        "ftp://localhost",
        "",
    ],
)
def test_malformed_origin_rejected_with_client_error(client, origin):
    response = upload(client, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": origin})
    assert response.status_code == 400
    assert error_code(response) == "INVALID_ORIGIN"


@pytest.mark.parametrize("host", ["[::1", "localhost:abc", "localhost:99999", "localhost/evil", "user@localhost", ""])
def test_malformed_host_rejected_with_client_error(client, host):
    response = client.get("/api/health", headers={"Host": host})
    assert response.status_code == 400
    assert error_code(response) == "INVALID_HOST"


def test_cross_origin_get_is_not_blocked_but_gets_no_cors_headers(client):
    response = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers  # browser will not expose it


# --- Errors ------------------------------------------------------------------


def test_unknown_route_uses_error_format(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert error_code(response) == "NOT_FOUND"


def test_wrong_method_uses_error_format(client):
    response = client.delete("/api/health")
    assert response.status_code == 405
    assert error_code(response) == "METHOD_NOT_ALLOWED"


def test_unexpected_error_hides_internal_details(settings, monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError("secret internal path /home/user/app")

    monkeypatch.setattr("app.routers.media.validate_image", explode)
    with TestClient(create_app(settings), base_url="http://localhost", raise_server_exceptions=False) as c:
        response = upload(c, make_jpeg())
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred."}}
    assert_security_headers(response)


def assert_security_headers(response) -> None:
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_security_headers_on_guard_rejections(client, settings):
    with TestClient(create_app(settings), base_url="http://evil.example") as other:
        bad_host = other.get("/api/health")
    responses = {
        400: bad_host,
        403: upload(client, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "https://evil.example"}),
        413: upload(client, b"\xff" * (10 * MB + 1)),
        404: client.get("/api/does-not-exist"),
        422: client.get("/api/media/not-a-uuid"),
    }
    for status, response in responses.items():
        assert response.status_code == status
        assert_security_headers(response)


# --- Upload gate (bounded admission, serialised heavy work) -------------------


def test_upload_gate_refuses_when_pending_limit_reached():
    async def scenario():
        gate = UploadGate(max_pending=2, busy_timeout_seconds=1)
        async with gate.admit():
            async with gate.admit():
                with pytest.raises(ApiError) as excinfo:
                    async with gate.admit():
                        pass
        assert excinfo.value.code == "SERVER_BUSY"
        assert gate.pending == 0

    asyncio.run(scenario())


def test_upload_gate_runs_work_one_at_a_time():
    async def scenario():
        gate = UploadGate(max_pending=4, busy_timeout_seconds=5)
        active = 0
        peak = 0

        def work():
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            time.sleep(0.05)  # runs in a worker thread
            active -= 1

        await asyncio.gather(*(gate.run_exclusive(work) for _ in range(4)))
        assert peak == 1

    asyncio.run(scenario())


def test_queued_requests_count_towards_the_pending_limit():
    async def scenario():
        gate = UploadGate(max_pending=2, busy_timeout_seconds=5)
        await gate._lock.acquire()  # a long-running task holds the lock; admitted requests queue behind it

        async def admitted_request():
            async with gate.admit():
                return await gate.run_exclusive(lambda: "done")

        queued = [asyncio.create_task(admitted_request()) for _ in range(2)]
        await asyncio.sleep(0.01)
        assert gate.pending == 2
        with pytest.raises(ApiError) as excinfo:
            async with gate.admit():
                pass
        assert excinfo.value.code == "SERVER_BUSY"
        gate._lock.release()
        assert await asyncio.gather(*queued) == ["done", "done"]
        assert gate.pending == 0

    asyncio.run(scenario())


def post_detection(client, media_id: str):
    return client.post(f"/api/media/{media_id}/detections")


def post_experiment(client, media_id: str):
    return client.post("/api/experiments", json={"media_id": media_id, "transform": {"type": "blur", "value": 2}})


@pytest.mark.parametrize("send", [post_detection, post_experiment])
def test_processing_requests_are_refused_when_admission_is_full(model_client, send):
    media_id = upload(model_client, make_jpeg()).json()["id"]
    gate: UploadGate = model_client.app.state.upload_gate
    gate.pending = gate.max_pending  # every admission slot taken by other requests

    response = send(model_client, media_id)
    assert response.status_code == 503
    assert error_code(response) == "SERVER_BUSY"
    assert gate.pending == gate.max_pending

    gate.pending = 0
    assert send(model_client, media_id).status_code in (200, 201)
    assert gate.pending == 0  # admission released after success


@pytest.mark.parametrize("send", [post_detection, post_experiment])
def test_processing_admission_is_released_after_an_error(model_client, send, monkeypatch):
    gate: UploadGate = model_client.app.state.upload_gate
    original = gate.run_exclusive
    observed = []

    async def observe(work):
        observed.append(gate.pending)
        return await original(work)

    monkeypatch.setattr(gate, "run_exclusive", observe)
    response = send(model_client, "0123456789abcdef0123456789abcdef")
    assert response.status_code == 404
    assert observed == [1]  # the missing-media error happened after admission
    assert gate.pending == 0


def test_upload_gate_times_out_with_server_busy():
    async def scenario():
        gate = UploadGate(max_pending=4, busy_timeout_seconds=0.05)
        await gate._lock.acquire()  # simulate a long-running decode holding the lock
        with pytest.raises(ApiError) as excinfo:
            await gate.run_exclusive(lambda: None)
        assert excinfo.value.status_code == 503

    asyncio.run(scenario())


def test_explicit_https_origin_allowed_behind_tls_terminating_proxy(settings):
    from dataclasses import replace

    configured = replace(settings, allowed_hosts=("demo.example",), allowed_origins=("https://demo.example",))
    with TestClient(create_app(configured), base_url="http://demo.example") as proxy:
        assert upload(proxy, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "https://demo.example"}).status_code == 201
        assert upload(proxy, make_jpeg(), "a.jpg", {**JPEG_HEADERS, "Origin": "https://other.example"}).status_code == 403



def test_chunked_upload_stops_receiving_immediately_at_limit(settings):
    """Use separate ASGI body events, not TestClient's aggregated body."""
    app = create_app(settings)
    reads = 0
    sent = []

    async def receive():
        nonlocal reads
        reads += 1
        assert reads <= 11, "read beyond the first oversized body event"
        return {"type": "http.request", "body": b"x" * MB, "more_body": True}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/api/media", "raw_path": b"/api/media",
        "query_string": b"filename=photo.jpg", "root_path": "",
        "headers": [(b"host", b"localhost"), (b"content-type", b"image/jpeg"),
                    (b"transfer-encoding", b"chunked")],
        "client": ("127.0.0.1", 12345), "server": ("localhost", 80),
    }
    asyncio.run(app(scope, receive, send))
    assert reads == 11
    assert next(m for m in sent if m["type"] == "http.response.start")["status"] == 413
    assert b"PAYLOAD_TOO_LARGE" in b"".join(m.get("body", b"") for m in sent)
    assert app.state.upload_gate.pending == 0


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
def test_other_state_changing_methods_reject_cross_origin(client, method):
    result = client.request(method, "/api/experiments/0123456789abcdef0123456789abcdef",
                            headers={"Origin": "https://unapproved.example"})
    assert result.status_code == 403
    assert error_code(result) == "CROSS_ORIGIN_REJECTED"
