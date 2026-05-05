import json
import os
import re
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests
from nacl.signing import SigningKey


RTC_SCALE = Decimal("1000000")
WALLET_PATTERNS = [
    re.compile(r"(?:rtc\s*)?wallet\s*[:=]\s*`?([A-Za-z0-9_-]{3,80})`?", re.IGNORECASE),
    re.compile(r"\b(RTC[a-fA-F0-9]{40})\b"),
]


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def load_event() -> dict[str, Any]:
    event_path = os.getenv("GITHUB_EVENT_PATH")
    if not event_path:
        raise RuntimeError("GITHUB_EVENT_PATH is not set")
    return json.loads(Path(event_path).read_text(encoding="utf-8"))


def github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "rtc-reward-action",
    }


def extract_wallet_from_text(text: str) -> str | None:
    for pattern in WALLET_PATTERNS:
        match = pattern.search(text or "")
        if match:
            return match.group(1).strip("`., ")
    return None


def read_wallet_file(event: dict[str, Any], token: str, wallet_file: str) -> str | None:
    pr = event.get("pull_request") or {}
    head = pr.get("head") or {}
    repo = (head.get("repo") or {}).get("full_name")
    ref = head.get("ref")
    if not repo or not ref:
        return None

    url = f"https://api.github.com/repos/{repo}/contents/{wallet_file}"
    response = requests.get(url, headers=github_headers(token), params={"ref": ref}, timeout=20)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    payload = response.json()
    download_url = payload.get("download_url")
    if not download_url:
        return None
    file_response = requests.get(download_url, timeout=20)
    file_response.raise_for_status()
    return extract_wallet_from_text(file_response.text) or file_response.text.strip().splitlines()[0].strip()


def find_wallet(event: dict[str, Any], token: str, wallet_file: str) -> str:
    body = ((event.get("pull_request") or {}).get("body") or "")
    wallet = extract_wallet_from_text(body)
    if wallet:
        return wallet
    wallet = read_wallet_file(event, token, wallet_file)
    if wallet:
        return wallet
    raise RuntimeError(f"No wallet found in PR body or {wallet_file}")


def amount_to_i64(amount: str) -> int:
    return int((Decimal(amount) * RTC_SCALE).to_integral_value())


def sign_payload(private_key_hex: str, payload: dict[str, Any]) -> str:
    key_bytes = bytes.fromhex(private_key_hex)
    if len(key_bytes) == 64:
        key_bytes = key_bytes[:32]
    if len(key_bytes) != 32:
        raise RuntimeError("admin-private-key must be a 32-byte seed or 64-byte Ed25519 private key in hex")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return SigningKey(key_bytes).sign(canonical).signature.hex()


def submit_transfer(node_url: str, private_key_hex: str, transfer: dict[str, Any]) -> dict[str, Any]:
    signature = sign_payload(private_key_hex, transfer)
    signed = dict(transfer, signature=signature)
    response = requests.post(f"{node_url.rstrip('/')}/wallet/transfer/signed", json=signed, timeout=30)
    response.raise_for_status()
    return response.json()


def already_commented(event: dict[str, Any], token: str) -> bool:
    comments_url = ((event.get("pull_request") or {}).get("_links") or {}).get("comments", {}).get("href")
    if not comments_url:
        return False
    response = requests.get(comments_url, headers=github_headers(token), timeout=20)
    response.raise_for_status()
    marker = "<!-- rtc-reward-action -->"
    return any(marker in (comment.get("body") or "") for comment in response.json())


def post_pr_comment(event: dict[str, Any], token: str, body: str) -> None:
    comments_url = ((event.get("pull_request") or {}).get("_links") or {}).get("comments", {}).get("href")
    if not comments_url:
        raise RuntimeError("Could not find PR comments URL")
    response = requests.post(comments_url, headers=github_headers(token), json={"body": body}, timeout=20)
    response.raise_for_status()


def main() -> None:
    event = load_event()
    pr = event.get("pull_request") or {}
    if event.get("action") != "closed" or not pr.get("merged"):
        print("PR is not a merged closed event; nothing to award.")
        return

    token = env("INPUT_GITHUB_TOKEN")
    node_url = env("INPUT_NODE_URL", "https://rustchain.org")
    amount = env("INPUT_AMOUNT", "5")
    wallet_from = env("INPUT_WALLET_FROM")
    private_key = env("INPUT_ADMIN_PRIVATE_KEY")
    fee = int(env("INPUT_FEE", "1000"))
    dry_run = env("INPUT_DRY_RUN", "true").lower() in {"1", "true", "yes", "on"}
    wallet_file = env("INPUT_WALLET_FILE", ".rtc-wallet")

    if not token:
        raise RuntimeError("github-token is required")
    if not wallet_from:
        raise RuntimeError("wallet-from is required")
    if already_commented(event, token):
        print("Reward comment already exists; skipping duplicate award.")
        return

    wallet_to = find_wallet(event, token, wallet_file)
    transfer = {
        "from": wallet_from,
        "to": wallet_to,
        "amount": amount_to_i64(amount),
        "fee": fee,
        "timestamp": int(time.time()),
    }

    tx_reference = "dry-run"
    if not dry_run:
        if not private_key:
            raise RuntimeError("admin-private-key is required when dry-run is false")
        result = submit_transfer(node_url, private_key, transfer)
        tx_reference = str(result.get("tx_hash") or result.get("id") or result)

    body = "\n".join(
        [
            "<!-- rtc-reward-action -->",
            "## RTC reward processed",
            "",
            f"- Contributor wallet: `{wallet_to}`",
            f"- Amount: `{amount} RTC`",
            f"- Source wallet: `{wallet_from}`",
            f"- Mode: `{'dry-run' if dry_run else 'live'}`",
            f"- Reference: `{tx_reference}`",
        ]
    )
    post_pr_comment(event, token, body)
    print(json.dumps({"wallet": wallet_to, "amount": amount, "dry_run": dry_run, "reference": tx_reference}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        raise
