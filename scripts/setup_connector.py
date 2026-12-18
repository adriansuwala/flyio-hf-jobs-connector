#!/usr/bin/env python3
"""Create or update the Hugging Face Jobs custom API connector for Sprites.

Stores the Hugging Face token in the Fly.io organization. The token is sent
only to api.sprites.dev and is never printed. Re-running with the same --name
updates the existing custom API connector in place.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request
from typing import Any

DEFAULT_NAME = "huggingface-jobs"
DEFAULT_BASE_URL = "https://huggingface.co"
DEFAULT_TEST_URL = "https://huggingface.co/api/jobs/hardware"
DEFAULT_DESCRIPTION = (
    "Hugging Face Jobs API: create, inspect, watch, cancel, and schedule HF compute jobs."
)
DEFAULT_ENDPOINTS = ["/api/jobs/*", "/api/scheduled-jobs/*", "/api/whoami-v2"]
DEFAULT_API_URL = "https://api.sprites.dev"
API_VERSION = "2026-12-01"


def read_token_file(path: pathlib.Path) -> str:
    return path.read_text().strip()


def find_hf_token(token_file: str | None) -> str:
    if token_file:
        token = read_token_file(pathlib.Path(token_file).expanduser())
        if not token:
            raise SystemExit(f"Token file is empty: {token_file}")
        return token
    for env_name in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        if os.environ.get(env_name):
            return os.environ[env_name].strip()
    default_path = pathlib.Path.home() / ".cache" / "huggingface" / "token"
    if default_path.is_file():
        token = read_token_file(default_path)
        if token:
            return token
    raise SystemExit(
        "No Hugging Face token found. Pass --token-file, set HF_TOKEN, or run `hf auth login`."
    )


def find_sprites_token(api_url: str, org: str | None, token_file: str | None) -> tuple[str, str]:
    if token_file:
        token = read_token_file(pathlib.Path(token_file).expanduser())
        if not token:
            raise SystemExit(f"Token file is empty: {token_file}")
        if not org:
            raise SystemExit("--org is required with --sprites-token-file")
        return token, org
    if os.environ.get("SPRITES_TOKEN") and org:
        return os.environ["SPRITES_TOKEN"].strip(), org

    sprites_json = pathlib.Path.home() / ".fly" / "sprites.json"
    if sprites_json.is_file():
        data = json.loads(sprites_json.read_text())
        resolved_org = org or data.get("default_org")
        if resolved_org:
            key = f"{api_url}|{resolved_org}"
            token = (data.get("tokens") or {}).get(key)
            if not token and api_url == DEFAULT_API_URL:
                # Fly CLI stores tokens keyed by the production API URL and org.
                matches = [v for k, v in (data.get("tokens") or {}).items() if k.endswith("|" + resolved_org)]
                if len(matches) == 1:
                    token = matches[0]
            if token:
                return str(token), str(resolved_org)
    raise SystemExit(
        "No Sprites organization token found. Run `fly auth login` / `fly sprites create ...`, "
        "or pass --org and --sprites-token-file (or set SPRITES_TOKEN)."
    )


def request_json(
    method: str,
    url: str,
    *,
    token: str,
    body: Any = None,
    timeout: float = 60.0,
) -> Any:
    data = None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Sprites-Api-Version": API_VERSION,
    }
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        raise SystemExit(f"Sprites API {method} {url} failed with HTTP {exc.code}: {raw}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Sprites API {method} {url} failed: {exc.reason}") from exc
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def build_connector_body(args: argparse.Namespace, hf_token: str) -> dict[str, Any]:
    policy: dict[str, Any] = {}
    if args.allow_all:
        policy["allow_all"] = True
    else:
        policy["sprite_labels"] = args.sprite_label
    if args.allow_endpoint:
        policy["allowed_endpoints"] = args.allow_endpoint
    body: dict[str, Any] = {
        "name": args.name,
        "base_api_url": args.base_api_url,
        "access_token": hf_token,
        "auth_method": "header",
        "auth_header_prefix": "Bearer",
        "test_url": args.test_url,
        "description": args.description,
        "access_policy": policy,
    }
    return body


def redact(body: dict[str, Any]) -> dict[str, Any]:
    copy = dict(body)
    if "access_token" in copy:
        copy["access_token"] = "<redacted>"
    return copy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default=DEFAULT_NAME, help="Connector name (identity; default %(default)s)")
    parser.add_argument("--org", help="Fly.io organization slug (default from flyctl sprites.json)")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Sprites API base URL")
    parser.add_argument("--base-api-url", default=DEFAULT_BASE_URL, help="Hugging Face API base URL")
    parser.add_argument("--test-url", default=DEFAULT_TEST_URL, help="Credential test URL")
    parser.add_argument("--description", default=DEFAULT_DESCRIPTION)
    parser.add_argument(
        "--sprite-label", action="append", default=None,
        help="Sprite label required for access; repeatable (default: hf-jobs)",
    )
    parser.add_argument(
        "--allow-endpoint", action="append", default=None,
        help="Allowed provider endpoint pattern; repeatable (default: jobs, scheduled jobs, whoami)",
    )
    parser.add_argument("--allow-all", action="store_true", help="Allow every sprite in the org")
    parser.add_argument("--token-file", help="File containing the Hugging Face token")
    parser.add_argument("--sprites-token-file", help="File containing the organization Sprites token")
    parser.add_argument("--dry-run", action="store_true", help="Print the sanitized request body only")
    parser.add_argument("--test", action="store_true", help="Test the stored connector after saving")
    args = parser.parse_args(argv)

    if args.sprite_label is None:
        args.sprite_label = ["hf-jobs"]
    if args.allow_endpoint is None:
        args.allow_endpoint = list(DEFAULT_ENDPOINTS)

    hf_token = find_hf_token(args.token_file)
    body = build_connector_body(args, hf_token)
    if args.dry_run:
        print(json.dumps(redact(body), indent=2))
        return 0

    sprites_token, org = find_sprites_token(args.api_url, args.org, args.sprites_token_file)
    url = args.api_url.rstrip("/") + "/v1/oauth/connections/custom_api"
    response = request_json("POST", url, token=sprites_token, body=body)
    connection = (response or {}).get("connection") if isinstance(response, dict) else None
    if not connection:
        raise SystemExit(f"Unexpected Sprites API response: {response}")

    connection_id = connection.get("id")
    print(f"Organization: {org}")
    print(f"Connector:    {connection.get('provider_account_name') or args.name} ({connection_id})")
    print(f"Policy:       {json.dumps(connection.get('access_policy') or {})}")

    if args.test and connection_id:
        test_url = (
            args.api_url.rstrip("/")
            + f"/v1/oauth/connections/custom_api/test?connection_id={connection_id}"
        )
        test_response = request_json("POST", test_url, token=sprites_token)
        result = (test_response or {}).get("result") if isinstance(test_response, dict) else None
        print(f"Test:         {json.dumps(result)}")
        if not result or result.get("status") != "ok":
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
