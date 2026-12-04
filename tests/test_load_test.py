"""
Tests for load_test.py: Authenticated HPA Load Test Generator.
"""
import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

import load_test


class MockHttpResponse:
    def __init__(self, data: bytes, status: int = 200):
        self.data = data
        self.status = status

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass


# ============================================================================
# authenticate tests
# ============================================================================

def test_authenticate_success():
    mock_body = json.dumps({"token": "fake-jwt-token-xyz"}).encode("utf-8")
    mock_resp = MockHttpResponse(mock_body, status=200)

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        token = load_test.authenticate("http://127.0.0.1:5000", "admin", "admin123")
        assert token == "fake-jwt-token-xyz"

        # Verify request details
        req = mock_urlopen.call_args[0][0]
        assert req.full_url == "http://127.0.0.1:5000/auth/login"
        assert req.get_method() == "POST"
        assert json.loads(req.data.decode("utf-8")) == {"username": "admin", "password": "admin123"}
        assert req.headers.get("Content-type") == "application/json"


def test_authenticate_missing_token_in_response():
    mock_body = json.dumps({"message": "Logged in without token"}).encode("utf-8")
    mock_resp = MockHttpResponse(mock_body, status=200)

    with patch("urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(RuntimeError, match="response did not contain 'token'"):
            load_test.authenticate("http://127.0.0.1:5000", "admin", "admin123")


def test_authenticate_invalid_credentials_401():
    http_err = urllib.error.HTTPError(
        url="http://127.0.0.1:5000/auth/login",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=io.BytesIO(b'{"error": "Invalid username or password"}'),
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(RuntimeError, match="invalid credentials \\(HTTP 401\\)"):
            load_test.authenticate("http://127.0.0.1:5000", "admin", "wrongpassword")


def test_authenticate_bad_payload_400():
    http_err = urllib.error.HTTPError(
        url="http://127.0.0.1:5000/auth/login",
        code=400,
        msg="Bad Request",
        hdrs={},
        fp=io.BytesIO(b'{"error": "Username and password are required"}'),
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(RuntimeError, match="HTTP 400"):
            load_test.authenticate("http://127.0.0.1:5000", "", "")


def test_authenticate_server_error_500():
    http_err = urllib.error.HTTPError(
        url="http://127.0.0.1:5000/auth/login",
        code=500,
        msg="Internal Server Error",
        hdrs={},
        fp=io.BytesIO(b"server error"),
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(RuntimeError, match="server returned HTTP 500"):
            load_test.authenticate("http://127.0.0.1:5000", "admin", "admin123")


def test_authenticate_network_error():
    url_err = urllib.error.URLError("Connection refused")

    with patch("urllib.request.urlopen", side_effect=url_err):
        with pytest.raises(RuntimeError, match="unable to connect"):
            load_test.authenticate("http://127.0.0.1:5000", "admin", "admin123")


# ============================================================================
# verify_access tests
# ============================================================================

def test_verify_access_success():
    mock_resp = MockHttpResponse(b'{"resources": []}', status=200)

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        ok, status, msg = load_test.verify_access("http://127.0.0.1:5000", "valid-token")
        assert ok is True
        assert status == 200
        assert "verified" in msg.lower()

        req = mock_urlopen.call_args[0][0]
        assert req.headers.get("Authorization") == "Bearer valid-token"
        assert req.full_url == "http://127.0.0.1:5000/resources?limit=1"


def test_verify_access_401():
    http_err = urllib.error.HTTPError(
        url="http://127.0.0.1:5000/resources?limit=1",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=io.BytesIO(b'{"error": "Invalid token"}'),
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        ok, status, msg = load_test.verify_access("http://127.0.0.1:5000", "bad-token")
        assert ok is False
        assert status == 401
        assert "HTTP 401" in msg


def test_verify_access_403():
    http_err = urllib.error.HTTPError(
        url="http://127.0.0.1:5000/resources?limit=1",
        code=403,
        msg="Forbidden",
        hdrs={},
        fp=io.BytesIO(b'{"error": "Forbidden"}'),
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        ok, status, msg = load_test.verify_access("http://127.0.0.1:5000", "user-token")
        assert ok is False
        assert status == 403
        assert "HTTP 403" in msg


def test_verify_access_network_error():
    url_err = urllib.error.URLError("Connection reset by peer")

    with patch("urllib.request.urlopen", side_effect=url_err):
        ok, status, msg = load_test.verify_access("http://127.0.0.1:5000", "token")
        assert ok is False
        assert status == 0
        assert "Connection error" in msg


# ============================================================================
# send_query tests
# ============================================================================

def test_send_query_success():
    mock_resp = MockHttpResponse(b'{"resources": []}', status=200)

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        ok, status, duration = load_test.send_query(
            "http://127.0.0.1:5000", "my-token", "Cloud Native", timeout=3.0
        )
        assert ok is True
        assert status == 200
        assert duration >= 0.0

        req = mock_urlopen.call_args[0][0]
        assert req.headers.get("Authorization") == "Bearer my-token"
        assert req.full_url == "http://127.0.0.1:5000/resources?query=Cloud%20Native"


def test_send_query_http_error():
    http_err = urllib.error.HTTPError(
        url="http://127.0.0.1:5000/resources?query=error",
        code=500,
        msg="Server Error",
        hdrs={},
        fp=io.BytesIO(b"error"),
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        ok, status, duration = load_test.send_query(
            "http://127.0.0.1:5000", "my-token", "error"
        )
        assert ok is False
        assert status == 500
        assert duration >= 0.0


def test_send_query_network_error():
    with patch("urllib.request.urlopen", side_effect=Exception("Socket timeout")):
        ok, status, duration = load_test.send_query(
            "http://127.0.0.1:5000", "my-token", "timeout"
        )
        assert ok is False
        assert status == 0
        assert duration >= 0.0


# ============================================================================
# calculate_percentiles tests
# ============================================================================

def test_calculate_percentiles_empty():
    stats = load_test.calculate_percentiles([])
    assert stats["min"] == 0.0
    assert stats["avg"] == 0.0
    assert stats["max"] == 0.0
    assert stats["p50"] == 0.0


def test_calculate_percentiles_single():
    stats = load_test.calculate_percentiles([0.05])
    assert stats["min"] == 0.05
    assert stats["avg"] == 0.05
    assert stats["max"] == 0.05
    assert stats["p50"] == 0.05
    assert stats["p95"] == 0.05


def test_calculate_percentiles_multi():
    data = [0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10]
    stats = load_test.calculate_percentiles(data)
    assert stats["min"] == 0.01
    assert stats["max"] == 0.10
    assert abs(stats["avg"] - 0.055) < 1e-6
    assert stats["p50"] > 0.04 and stats["p50"] < 0.07
    assert stats["p95"] > 0.08


# ============================================================================
# run_load_test & format_report tests
# ============================================================================

def test_run_load_test_aggregation():
    # Return 3 successes (200), 1 auth error (401), 1 server error (500)
    mock_responses = [
        (True, 200, 0.02),
        (True, 200, 0.03),
        (True, 200, 0.04),
        (False, 401, 0.01),
        (False, 500, 0.05),
    ]

    with patch("load_test.send_query", side_effect=mock_responses):
        metrics = load_test.run_load_test(
            base_url="http://127.0.0.1:5000",
            token="test-token",
            concurrency=2,
            total_requests=5,
        )

        assert metrics["total_requests"] == 5
        assert metrics["successes"] == 3
        assert metrics["failures"] == 2
        assert metrics["auth_failures"] == 1
        assert metrics["server_errors"] == 1
        assert metrics["status_counts"][200] == 3
        assert metrics["status_counts"][401] == 1
        assert metrics["status_counts"][500] == 1
        assert metrics["throughput"] > 0.0

        report = load_test.format_report(metrics, "http://127.0.0.1:5000")
        assert "Successful (200):  3 (60.0%)" in report
        assert "Auth Failures:   1" in report
        assert "Server Errors:   1" in report


# ============================================================================
# CLI parse_args and main entry tests
# ============================================================================

def test_parse_args_defaults(monkeypatch):
    monkeypatch.delenv("SENTINEL_BASE_URL", raising=False)
    monkeypatch.delenv("SENTINEL_TOKEN", raising=False)
    monkeypatch.delenv("LOAD_TEST_TOKEN", raising=False)
    monkeypatch.delenv("SENTINEL_LOAD_TEST_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    args = load_test.parse_args([])
    assert args.url == "http://127.0.0.1:5000"
    assert args.concurrency == 10
    assert args.requests == 50
    assert args.timeout == 5.0
    assert args.password is None
    assert args.token is None
    assert args.verify_only is False


def test_parse_args_custom():
    args = load_test.parse_args([
        "--url", "http://test-server:8080",
        "--concurrency", "5",
        "--requests", "25",
        "--timeout", "2.5",
        "--username", "custom_user",
        "--password", "custom_pass",
        "--token", "custom_jwt_token",
        "--verify-only",
    ])
    assert args.url == "http://test-server:8080"
    assert args.concurrency == 5
    assert args.requests == 25
    assert args.timeout == 2.5
    assert args.username == "custom_user"
    assert args.password == "custom_pass"
    assert args.token == "custom_jwt_token"
    assert args.verify_only is True


def test_parse_args_valid_boundaries():
    low = load_test.parse_args(["--concurrency", "1", "--requests", "1", "--timeout", "0.1"])
    assert low.concurrency == 1
    assert low.requests == 1
    assert low.timeout == 0.1

    high = load_test.parse_args(["--concurrency", "50", "--requests", "5000", "--timeout", "120"])
    assert high.concurrency == 50
    assert high.requests == 5000
    assert high.timeout == 120.0


@pytest.mark.parametrize(
    "cli_args,expected_fragment",
    [
        (["--concurrency", "0"], "--concurrency must be between 1 and 50"),
        (["--concurrency", "-1"], "--concurrency must be between 1 and 50"),
        (["--concurrency", "51"], "--concurrency must be between 1 and 50"),
        (["--requests", "0"], "--requests must be between 1 and 5000"),
        (["--requests", "-5"], "--requests must be between 1 and 5000"),
        (["--requests", "5001"], "--requests must be between 1 and 5000"),
        (["--timeout", "0"], "--timeout must be greater than 0 and no more than 120 seconds"),
        (["--timeout", "-1"], "--timeout must be greater than 0 and no more than 120 seconds"),
        (["--timeout", "120.1"], "--timeout must be greater than 0 and no more than 120 seconds"),
        (["--timeout", "nan"], "--timeout must be greater than 0 and no more than 120 seconds"),
        (["--timeout", "inf"], "--timeout must be greater than 0 and no more than 120 seconds"),
    ],
)
def test_parse_args_invalid_values(cli_args, expected_fragment, capsys):
    with pytest.raises(SystemExit) as exc_info:
        load_test.parse_args(cli_args)
    assert exc_info.value.code == 2
    stderr = capsys.readouterr().err
    assert expected_fragment in stderr


def test_help_does_not_leak_env_secrets(monkeypatch, capsys):
    monkeypatch.setenv("SENTINEL_LOAD_TEST_PASSWORD", "super-secret-env-pass")
    monkeypatch.setenv("SENTINEL_TOKEN", "super-secret-jwt-token")
    with pytest.raises(SystemExit) as exc_info:
        load_test.parse_args(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "super-secret-env-pass" not in captured.out
    assert "super-secret-jwt-token" not in captured.out


def test_main_missing_credentials_fails_clearly(monkeypatch, capsys):
    monkeypatch.delenv("SENTINEL_TOKEN", raising=False)
    monkeypatch.delenv("LOAD_TEST_TOKEN", raising=False)
    monkeypatch.delenv("SENTINEL_LOAD_TEST_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    with patch("load_test.authenticate") as mock_auth:
        with patch("load_test.verify_access") as mock_verify:
            rc = load_test.main(["--requests", "2", "--concurrency", "1"])
            assert rc == 1
            mock_auth.assert_not_called()
            mock_verify.assert_not_called()

    stderr = capsys.readouterr().err
    assert "missing credentials" in stderr.lower()


def test_main_verify_only():
    with patch("load_test.verify_access", return_value=(True, 200, "OK")):
        rc = load_test.main(["--token", "my-valid-token", "--verify-only"])
        assert rc == 0


def test_main_auth_failure_exits_1():
    with patch("load_test.authenticate", side_effect=RuntimeError("Auth failed")):
        rc = load_test.main(["--username", "bad", "--password", "wrong"])
        assert rc == 1


def test_main_preflight_failure_exits_1():
    with patch("load_test.verify_access", return_value=(False, 401, "Token expired")):
        rc = load_test.main(["--token", "expired-token"])
        assert rc == 1


def test_main_successful_workload(capsys):
    with patch("load_test.authenticate", return_value="jwt-secret-123") as mock_auth:
        with patch("load_test.verify_access", return_value=(True, 200, "OK")):
            with patch("load_test.send_query", return_value=(True, 200, 0.01)):
                rc = load_test.main([
                    "--password", "my-secret-password",
                    "--requests", "5",
                    "--concurrency", "2",
                ])
                assert rc == 0
                mock_auth.assert_called_once()

    captured = capsys.readouterr()
    assert "my-secret-password" not in captured.out
    assert "my-secret-password" not in captured.err
    assert "jwt-secret-123" not in captured.out
    assert "jwt-secret-123" not in captured.err


@pytest.mark.parametrize(
    "env_var,env_value",
    [
        ("SENTINEL_LOAD_TEST_PASSWORD", "env-load-pass-999"),
        ("ADMIN_PASSWORD", "env-admin-pass-888"),
    ],
)
def test_main_env_password_authenticates_without_printing_secret(
    env_var, env_value, monkeypatch, capsys
):
    monkeypatch.delenv("SENTINEL_BASE_URL", raising=False)
    monkeypatch.delenv("SENTINEL_LOAD_TIMEOUT", raising=False)
    monkeypatch.delenv("SENTINEL_LOAD_TEST_USER", raising=False)
    monkeypatch.delenv("ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("SENTINEL_TOKEN", raising=False)
    monkeypatch.delenv("LOAD_TEST_TOKEN", raising=False)
    monkeypatch.delenv("SENTINEL_LOAD_TEST_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv(env_var, env_value)

    with patch("load_test.authenticate", return_value="jwt-from-env-pass") as mock_auth:
        with patch("load_test.verify_access", return_value=(True, 200, "OK")):
            with patch("load_test.send_query", return_value=(True, 200, 0.01)):
                rc = load_test.main(["--requests", "3", "--concurrency", "1"])
                assert rc == 0
                mock_auth.assert_called_once_with(
                    "http://127.0.0.1:5000", "admin", env_value, timeout=5.0
                )

    captured = capsys.readouterr()
    assert env_value not in captured.out
    assert env_value not in captured.err
    assert "jwt-from-env-pass" not in captured.out
    assert "jwt-from-env-pass" not in captured.err


def test_main_token_auth_skips_login_and_hides_token(monkeypatch, capsys):
    monkeypatch.delenv("SENTINEL_LOAD_TEST_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("SENTINEL_TOKEN", "env-jwt-secret-token")

    with patch("load_test.authenticate") as mock_auth:
        with patch("load_test.verify_access", return_value=(True, 200, "OK")) as mock_verify:
            with patch("load_test.send_query", return_value=(True, 200, 0.01)) as mock_query:
                rc = load_test.main(["--requests", "3", "--concurrency", "1"])
                assert rc == 0
                mock_auth.assert_not_called()
                mock_verify.assert_called_once_with(
                    "http://127.0.0.1:5000", "env-jwt-secret-token", timeout=5.0
                )
                assert mock_query.call_count == 3
                assert mock_query.call_args[0][1] == "env-jwt-secret-token"

    captured = capsys.readouterr()
    assert "env-jwt-secret-token" not in captured.out
    assert "env-jwt-secret-token" not in captured.err


# ============================================================================
# Live server integration tests against Flask test application
# ============================================================================

import threading
from wsgiref.simple_server import make_server


@pytest.fixture(scope="module")
def live_server(app):
    """Spins up a lightweight WSGI test server bound to an ephemeral port."""
    server = make_server("127.0.0.1", 0, app)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def test_live_server_full_load_test_flow(live_server):
    """Verifies end-to-end authentication, pre-flight, and query execution against live WSGI app."""
    rc = load_test.main([
        "--url", live_server,
        "--username", "testadmin",
        "--password", "testpassword123",
        "--requests", "6",
        "--concurrency", "2",
        "--timeout", "5.0",
    ])
    assert rc == 0


def test_live_server_invalid_auth_fails_cleanly(live_server):
    """Verifies that bad credentials fail pre-flight authentication with code 1."""
    rc = load_test.main([
        "--url", live_server,
        "--username", "testadmin",
        "--password", "incorrect-password",
        "--requests", "4",
        "--concurrency", "2",
    ])
    assert rc == 1
