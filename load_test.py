"""
CloudOps Sentinel: Load Test Generator

Sends concurrent search and browse queries against the protected GET /resources
endpoint to measure performance and trigger CPU utilization spikes for
HorizontalPodAutoscaler (HPA) validation.

Authentication:
  Acquires a JWT token via POST /auth/login or accepts a pre-existing token
  via --token or the SENTINEL_TOKEN environment variable. Credentials can be
  provided via --username / --password or environment variables. Tokens and
  passwords are never logged or displayed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_SEARCH_TERMS = [
    "Kubernetes",
    "AWS",
    "Terraform",
    "Docker",
    "DevOps",
    "Guide",
    "Storage",
    "Plan",
]

MAX_CONCURRENCY = 50
MAX_REQUESTS = 5000
MAX_TIMEOUT_SECONDS = 120.0


def authenticate(base_url: str, username: str, password: str, timeout: float = 5.0) -> str:
    """Authenticate against the Sentinel API and return a JWT token.

    Args:
        base_url: Target base URL (e.g. http://127.0.0.1:5000)
        username: Username or email identifier
        password: User password
        timeout: Request timeout in seconds

    Returns:
        str: JWT access token

    Raises:
        RuntimeError: If authentication fails or response schema is invalid
    """
    login_url = f"{base_url.rstrip('/')}/auth/login"
    payload = json.dumps({"username": username, "password": password}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "SentinelLoadTest/1.0",
    }

    req = urllib.request.Request(login_url, data=payload, headers=headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            token = data.get("token")
            if not token:
                raise RuntimeError("Authentication failed: response did not contain 'token'")
            return token
    except urllib.error.HTTPError as e:
        error_body = ""
        try:
            error_body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        if e.code == 401:
            raise RuntimeError("Authentication failed: invalid credentials (HTTP 401)") from None
        if e.code == 400:
            raise RuntimeError(f"Authentication failed: invalid login payload (HTTP 400): {error_body}") from None
        raise RuntimeError(f"Authentication failed: server returned HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Authentication failed: unable to connect to {login_url} ({e.reason})") from None
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Authentication failed: invalid JSON response from server: {e}") from None


def verify_access(base_url: str, token: str, timeout: float = 5.0) -> tuple[bool, int, str]:
    """Perform pre-flight verification against the protected /resources endpoint.

    Args:
        base_url: Target base URL
        token: JWT access token
        timeout: Request timeout in seconds

    Returns:
        tuple[bool, int, str]: (is_valid, status_code, message)
    """
    test_url = f"{base_url.rstrip('/')}/resources?limit=1"
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "SentinelLoadTest/1.0",
    }
    req = urllib.request.Request(test_url, headers=headers, method="GET")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, resp.status, "Access verified successfully"
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return False, e.code, "Authentication rejected: token is invalid or expired (HTTP 401)"
        if e.code == 403:
            return False, e.code, "Authorization denied: user lacks permissions (HTTP 403)"
        return False, e.code, f"Protected endpoint returned unexpected HTTP {e.code}"
    except urllib.error.URLError as e:
        return False, 0, f"Connection error during verification: {e.reason}"
    except Exception as e:
        return False, 0, f"Unexpected error during verification: {e}"


def send_query(
    base_url: str, token: str, query_term: str, timeout: float = 5.0
) -> tuple[bool, int, float]:
    """Send an authenticated search query against GET /resources?query=...

    Args:
        base_url: Target base URL
        token: JWT access token
        query_term: Search query keyword
        timeout: Request timeout in seconds

    Returns:
        tuple[bool, int, float]: (is_success, status_code, duration_seconds)
    """
    encoded_query = urllib.parse.quote(query_term)
    url = f"{base_url.rstrip('/')}/resources?query={encoded_query}"
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "SentinelLoadTest/1.0",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")

    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            duration = time.perf_counter() - start
            return True, resp.status, duration
    except urllib.error.HTTPError as e:
        duration = time.perf_counter() - start
        return False, e.code, duration
    except Exception:
        duration = time.perf_counter() - start
        return False, 0, duration


def calculate_percentiles(durations: list[float]) -> dict[str, float]:
    """Calculate latency statistics from a list of duration measurements in seconds."""
    if not durations:
        return {
            "min": 0.0,
            "avg": 0.0,
            "max": 0.0,
            "p50": 0.0,
            "p90": 0.0,
            "p95": 0.0,
            "p99": 0.0,
        }

    sorted_d = sorted(durations)
    n = len(sorted_d)

    def _percentile(p: float) -> float:
        if n == 1:
            return sorted_d[0]
        k = (n - 1) * (p / 100.0)
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return sorted_d[int(k)]
        return sorted_d[int(f)] * (c - k) + sorted_d[int(c)] * (k - f)

    return {
        "min": sorted_d[0],
        "avg": sum(sorted_d) / n,
        "max": sorted_d[-1],
        "p50": _percentile(50),
        "p90": _percentile(90),
        "p95": _percentile(95),
        "p99": _percentile(99),
    }


def run_load_test(
    base_url: str,
    token: str,
    concurrency: int = 10,
    total_requests: int = 50,
    timeout: float = 5.0,
    search_terms: list[str] | None = None,
) -> dict:
    """Execute concurrent authenticated queries and aggregate performance metrics."""
    terms = search_terms or DEFAULT_SEARCH_TERMS
    status_counts: dict[int, int] = {}
    durations: list[float] = []
    auth_failures = 0
    network_errors = 0
    server_errors = 0
    successes = 0

    wall_start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [
            executor.submit(
                send_query,
                base_url,
                token,
                terms[i % len(terms)],
                timeout,
            )
            for i in range(total_requests)
        ]

        for future in as_completed(futures):
            ok, status, duration = future.result()
            status_counts[status] = status_counts.get(status, 0) + 1

            if ok and status == 200:
                successes += 1
                durations.append(duration)
            else:
                if status in (401, 403):
                    auth_failures += 1
                elif status >= 500:
                    server_errors += 1
                elif status == 0:
                    network_errors += 1

    total_time = time.perf_counter() - wall_start
    throughput = (total_requests / total_time) if total_time > 0 else 0.0
    latency_stats = calculate_percentiles(durations)

    return {
        "total_requests": total_requests,
        "concurrency": concurrency,
        "successes": successes,
        "failures": total_requests - successes,
        "auth_failures": auth_failures,
        "network_errors": network_errors,
        "server_errors": server_errors,
        "status_counts": status_counts,
        "total_time": total_time,
        "throughput": throughput,
        "latencies": latency_stats,
    }


def format_report(metrics: dict, target_url: str) -> str:
    """Format structured test metrics into a human-readable console report."""
    total = metrics["total_requests"]
    succ = metrics["successes"]
    fail = metrics["failures"]
    succ_rate = (succ / total * 100.0) if total > 0 else 0.0
    lat = metrics["latencies"]

    lines = [
        "",
        "============================================================",
        "          CloudOps Sentinel: Load Test Summary              ",
        "============================================================",
        f" Target Endpoint:     {target_url.rstrip('/')}/resources",
        f" Concurrency Level:   {metrics['concurrency']} threads",
        f" Total Requests:      {total}",
        f" Wall-clock Duration: {metrics['total_time']:.2f} s",
        f" Throughput:          {metrics['throughput']:.2f} req/s",
        "------------------------------------------------------------",
        " Execution Results:",
        f"   Successful (200):  {succ} ({succ_rate:.1f}%)",
        f"   Total Failures:    {fail}",
        f"   - Auth Failures:   {metrics['auth_failures']} (401/403)",
        f"   - Server Errors:   {metrics['server_errors']} (5xx)",
        f"   - Network Errors:  {metrics['network_errors']} (timeouts/refused)",
        " Status Breakdown:    "
        + ", ".join(f"HTTP {k or 'ERR'}: {v}" for k, v in sorted(metrics["status_counts"].items())),
        "------------------------------------------------------------",
        " Latency Distribution (Successful Requests):",
        f"   Min:               {lat['min'] * 1000.0:.2f} ms",
        f"   Average:           {lat['avg'] * 1000.0:.2f} ms",
        f"   50th Percentile:   {lat['p50'] * 1000.0:.2f} ms",
        f"   90th Percentile:   {lat['p90'] * 1000.0:.2f} ms",
        f"   95th Percentile:   {lat['p95'] * 1000.0:.2f} ms",
        f"   99th Percentile:   {lat['p99'] * 1000.0:.2f} ms",
        f"   Max:               {lat['max'] * 1000.0:.2f} ms",
        "============================================================",
        "",
    ]
    return "\n".join(lines)


def parse_args(args=None) -> argparse.Namespace:
    """Parse and validate command line arguments and environment defaults."""
    parser = argparse.ArgumentParser(
        description="Sentinel Authenticated HPA Load Test Generator",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--url",
        default=os.getenv("SENTINEL_BASE_URL", "http://127.0.0.1:5000"),
        help="Target base URL",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=int(os.getenv("SENTINEL_LOAD_CONCURRENCY", "10")),
        help="Number of concurrent worker threads",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=int(os.getenv("SENTINEL_LOAD_REQUESTS", "50")),
        help="Total requests to dispatch",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.getenv("SENTINEL_LOAD_TIMEOUT", "5.0")),
        help="Per-request timeout in seconds",
    )
    parser.add_argument(
        "--username",
        default=os.getenv("SENTINEL_LOAD_TEST_USER") or os.getenv("ADMIN_USERNAME") or "admin",
        help="Username or email identifier for login",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Password for authentication (or set SENTINEL_LOAD_TEST_PASSWORD / ADMIN_PASSWORD)",
    )
    parser.add_argument(
        "--token",
        default=None,
        help="Explicit JWT token to bypass login (or set SENTINEL_TOKEN / LOAD_TEST_TOKEN)",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Only verify authentication and protected endpoint access without load testing",
    )

    parsed = parser.parse_args(args)

    if parsed.password is None:
        parsed.password = os.getenv("SENTINEL_LOAD_TEST_PASSWORD") or os.getenv("ADMIN_PASSWORD")
    if parsed.token is None:
        parsed.token = os.getenv("SENTINEL_TOKEN") or os.getenv("LOAD_TEST_TOKEN")

    if not 1 <= parsed.concurrency <= MAX_CONCURRENCY:
        parser.error(f"--concurrency must be between 1 and {MAX_CONCURRENCY}")
    if not 1 <= parsed.requests <= MAX_REQUESTS:
        parser.error(f"--requests must be between 1 and {MAX_REQUESTS}")
    if (
        not math.isfinite(parsed.timeout)
        or parsed.timeout <= 0
        or parsed.timeout > MAX_TIMEOUT_SECONDS
    ):
        parser.error(
            f"--timeout must be greater than 0 and no more than {MAX_TIMEOUT_SECONDS:g} seconds"
        )

    return parsed


def main(argv=None) -> int:
    """Main execution entry point."""
    args = parse_args(argv)

    print(f"=== Sentinel Load Test Initializing ===")
    print(f"Target:      {args.url.rstrip('/')}/resources")
    print(f"Concurrency: {args.concurrency} | Total requests: {args.requests} | Timeout: {args.timeout}s")

    # 1. Acquire JWT token
    token = args.token
    if token:
        print("[Auth] Using provided JWT token (login skipped)")
    else:
        if not args.password:
            print(
                "[Auth Error] Missing credentials: provide --token (or SENTINEL_TOKEN / LOAD_TEST_TOKEN) "
                "or --password (or SENTINEL_LOAD_TEST_PASSWORD / ADMIN_PASSWORD).",
                file=sys.stderr,
            )
            return 1
        print(f"[Auth] Authenticating against {args.url.rstrip('/')}/auth/login as '{args.username}'...")
        try:
            token = authenticate(args.url, args.username, args.password, timeout=args.timeout)
            print("[Auth] Authentication successful: JWT acquired")
        except RuntimeError as e:
            print(f"[Auth Error] {e}", file=sys.stderr)
            return 1

    # 2. Pre-flight verification
    print("[Pre-flight] Verifying protected GET /resources endpoint access...")
    ok, status, msg = verify_access(args.url, token, timeout=args.timeout)
    if not ok:
        print(f"[Pre-flight Failure] Status: {status} | Error: {msg}", file=sys.stderr)
        return 1

    print(f"[Pre-flight OK] Protected endpoint responded with HTTP {status}")

    if args.verify_only:
        print("[Verify-Only] Pre-flight succeeded. Skipping load test workload.")
        return 0

    # 3. Execute load test workload
    print(f"=== Starting Workload: {args.requests} requests across {args.concurrency} workers ===")
    metrics = run_load_test(
        base_url=args.url,
        token=token,
        concurrency=args.concurrency,
        total_requests=args.requests,
        timeout=args.timeout,
    )

    # 4. Print report
    print(format_report(metrics, args.url))

    # Exit code: return non-zero if all requests failed or if authentication errors occurred
    if metrics["auth_failures"] > 0:
        print("[Warning] Authentication failures occurred during workload execution.", file=sys.stderr)
        return 2

    if metrics["successes"] == 0 and metrics["total_requests"] > 0:
        print("[Error] All requests in workload failed.", file=sys.stderr)
        return 3

    return 0


if __name__ == "__main__":
    sys.exit(main())
