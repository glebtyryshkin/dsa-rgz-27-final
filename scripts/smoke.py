"""Check a newly deployed API via HTTP; this script creates one synthetic record."""

import argparse
import json
import time
from urllib import error, request
from uuid import UUID


def fetch(url, expected, headers=None, body=None, timeout=4.0):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Accept": "application/json", **(headers or {})}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = request.Request(url, data=data, headers=headers)
    with request.urlopen(req, timeout=timeout) as response:
        if response.status != expected:
            raise RuntimeError(f"Expected HTTP {expected}, got {response.status}")
        return json.load(response)


def smoke(base, wait_seconds=120):
    base = base.rstrip("/")
    deadline = time.monotonic() + wait_seconds
    last_error = None
    while time.monotonic() < deadline:
        try:
            fetch(f"{base}/health", 200)
            break
        except (ValueError, error.URLError, OSError, RuntimeError) as exc:
            last_error = type(exc).__name__
            time.sleep(1)
    else:
        raise RuntimeError(f"Health check did not pass within {wait_seconds}s: {last_error}")
    print("GET /health: 200", flush=True)

    headers = {"X-Role": "seller", "X-Actor": "Smoke"}
    path = "/api/v1/seller-applications"
    created = fetch(
        base + path,
        201,
        headers,
        {
            "seller_name": "Test Seller",
            "tax_id": "0000000027",
            "email": "seller@example.test",
            "claimed_monthly_turnover": "1000.00",
            "payout_account": "DEMO-27",
            "documents_confirmed": True,
        },
    )
    identifier = str(UUID(created["id"]))
    if created.get("status") != "draft":
        raise RuntimeError("New application is not in draft")
    print(f"POST {path}: 201, id={identifier}, status=draft", flush=True)

    acted = fetch(
        f"{base}{path}/{identifier}/actions/submit", 200, headers, {"comment": "smoke"}
    )
    if acted.get("id") != identifier or acted.get("status") != "moderation":
        raise RuntimeError("The submitted application did not reach moderation")
    print(f"POST {path}/{identifier}/actions/submit: 200, status=moderation", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--wait", type=int, default=120, help="health wait in seconds")
    args = parser.parse_args()
    smoke(args.base_url, args.wait)
