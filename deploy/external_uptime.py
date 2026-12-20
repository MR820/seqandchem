#!/usr/bin/env python3
"""Best-effort external uptime probe for GitHub Actions.

The Cloudflare Worker ``seqchem-uptime`` and the on-host cron are the primary
checks. This script is only the secondary probe. It has no default URLs and
no default webhook, so tests and local runs cannot reach production or Feishu
unless every target is passed explicitly.

When ``UPTIME_PROBE_KEY`` is set, probe requests send it as
``X-Uptime-Probe-Key``. Notification requests never include that header, and a
redirect to a different host drops it.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

# Honest identity for this secondary probe. It replaces urllib's default
# Python-urllib token, which Cloudflare Browser Integrity Check blocks.
# It is not a browser User-Agent.
MONITOR_USER_AGENT = "SeqChem-Uptime/1.0 (GitHub Actions secondary uptime probe)"

# Optional WAF bypass for the secondary probe. Attached only to target-site
# probe requests, and removed again if a redirect leaves that host.
PROBE_HEADER = "X-Uptime-Probe-Key"
_REDACTED = "[redacted]"


class ProbeKeyError(ValueError):
    """``UPTIME_PROBE_KEY`` is not a safe HTTP header value.

    The message, ``args``, and ``repr`` stay fixed so a rejected secret cannot
    show up in stderr or a traceback.
    """

    message = "UPTIME_PROBE_KEY is not a safe HTTP header value"

    def __init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return "ProbeKeyError()"


def _validate_probe_key(key: str) -> None:
    if "\r" in key or "\n" in key or "\x00" in key:
        raise ProbeKeyError()
    try:
        key.encode("latin-1")
    except UnicodeEncodeError:
        raise ProbeKeyError() from None


def probe_key_from_env(env: dict[str, str] | None = None) -> str:
    """Return the trimmed probe key, or ``""`` when it should be omitted."""
    source = os.environ if env is None else env
    raw = source.get("UPTIME_PROBE_KEY", "")
    if not isinstance(raw, str):
        raise ProbeKeyError()
    key = raw.strip()
    if not key:
        return ""
    _validate_probe_key(key)
    return key


def _probe_key_forms(value: str) -> list[str]:
    """Spellings of ``value`` that a library exception or traceback might use."""
    forms: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        if text and text not in seen and text != _REDACTED:
            seen.add(text)
            forms.append(text)

    add(value)
    stripped = value.strip()
    add(stripped)
    for token in (value, stripped):
        if not token:
            continue
        quoted = repr(token)
        escaped = ascii(token)
        add(quoted)
        add(escaped)
        if len(quoted) >= 2:
            add(quoted[1:-1])
        if len(escaped) >= 2:
            add(escaped[1:-1])
        try:
            encoded = token.encode("latin-1")
        except UnicodeEncodeError:
            encoded = token.encode("utf-8", "backslashreplace")
        encoded_repr = repr(encoded)
        add(encoded_repr)
        if len(encoded_repr) >= 2:
            add(encoded_repr[1:-1])
        add(token.encode("unicode_escape").decode("ascii"))
    return forms


def redact_probe_key(text: str, probe_key: str | None = None) -> str:
    """Remove a probe key from ``text`` without echoing the key back."""
    raw = os.environ.get("UPTIME_PROBE_KEY", "") if probe_key is None else probe_key
    if not isinstance(raw, str) or not text:
        return text
    forms = _probe_key_forms(raw)
    if not forms:
        return text
    spans: list[tuple[int, int]] = []
    for form in forms:
        start = 0
        while True:
            index = text.find(form, start)
            if index < 0:
                break
            spans.append((index, index + len(form)))
            start = index + max(len(form), 1)
    if not spans:
        return text
    spans.sort()
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    pieces: list[str] = []
    cursor = 0
    for start, end in merged:
        pieces.append(text[cursor:start])
        pieces.append(_REDACTED)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _normalized_host(url: str) -> str | None:
    host = urllib.parse.urlsplit(url).hostname
    if not host:
        return None
    host = host.rstrip(".").lower()
    if not host:
        return None
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def _same_host(original: str, target: str) -> bool:
    """True when ``target`` stays on ``original``'s host.

    Scheme and port are ignored, so an HTTP-to-HTTPS or port-only redirect on
    the same site keeps the probe header. Any other hostname drops it.
    """
    absolute = urllib.parse.urljoin(original, target)
    original_host = _normalized_host(original)
    target_host = _normalized_host(absolute)
    return bool(original_host) and original_host == target_host


def _strip_probe_header(request: urllib.request.Request) -> None:
    for name in list(request.headers):
        if name.lower() == PROBE_HEADER.lower():
            request.remove_header(name)
    for name in list(request.unredirected_hdrs):
        if name.lower() == PROBE_HEADER.lower():
            request.remove_header(name)


class _ProbeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Drop ``X-Uptime-Probe-Key`` when a redirect leaves the original host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        absolute = urllib.parse.urljoin(req.full_url, newurl)
        redirected = super().redirect_request(req, fp, code, msg, headers, absolute)
        if redirected is not None and not _same_host(req.full_url, absolute):
            _strip_probe_header(redirected)
        return redirected


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_ProbeRedirectHandler)


def _probe_headers(
    accept: str,
    extra: dict[str, str] | None = None,
    *,
    probe_key: str = "",
) -> dict[str, str]:
    headers = {"User-Agent": MONITOR_USER_AGENT, "Accept": accept}
    if extra:
        headers.update(extra)
    if probe_key:
        headers[PROBE_HEADER] = probe_key
    return headers


def feishu_sign(timestamp: str, secret: str) -> str:
    """Feishu custom-bot signature: HMAC-SHA256 of an empty message.

    The key is ``timestamp + newline + secret``.
    """
    key = f"{timestamp}\n{secret}".encode()
    digest = hmac.new(key, b"", hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def _request(url: str, data: bytes | None, headers: dict[str, str], timeout: float):
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with _opener().open(request, timeout=timeout) as response:
            body = response.read()
            return response.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read()
        return exc.code, body


def _health_error(name: str, status: int, body: bytes) -> str | None:
    if status != 200:
        return f"{name} HTTP {status}"
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return f"{name} payload is not JSON"
    formats = payload.get("formats", 0) if isinstance(payload, dict) else 0
    formats_ok = isinstance(formats, (int, float)) and not isinstance(formats, bool) and formats > 0
    if not isinstance(payload, dict) or payload.get("ok") is not True or not formats_ok:
        return f"{name} payload invalid"
    return None


def run_checks(site: str, site_health: str, api_health: str, convert: str, timeout: float) -> list[str]:
    probe_key = probe_key_from_env()
    errors: list[str] = []
    try:
        status, _body = _request(site, None, _probe_headers("text/html", probe_key=probe_key), timeout)
        if status != 200:
            errors.append(f"site HTTP {status}")
        else:
            print(f"site {status}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        errors.append(f"site: {exc.__class__.__name__}")

    for name, url in (("site /health", site_health), ("api /health", api_health)):
        try:
            status, body = _request(url, None, _probe_headers("application/json", probe_key=probe_key), timeout)
            error = _health_error(name, status, body)
            if error:
                errors.append(error)
            else:
                print(f"{name} {status}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            errors.append(f"{name}: {exc.__class__.__name__}")

    payload = json.dumps({"from": "smi", "to": "inchi", "data": "CCO"}).encode()
    try:
        status, body = _request(
            convert,
            payload,
            _probe_headers(
                "application/json",
                {"Content-Type": "application/json"},
                probe_key=probe_key,
            ),
            timeout,
        )
        if status != 200:
            errors.append(f"api convert HTTP {status}")
        else:
            try:
                parsed = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = None
            if not isinstance(parsed, dict) or parsed.get("ok") is not True:
                errors.append("api convert payload invalid")
            else:
                print(f"api convert {status}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        errors.append(f"api convert: {exc.__class__.__name__}")
    return errors


def build_feishu_payload(text: str, secret: str, timestamp: str | None = None) -> dict:
    payload: dict = {"msg_type": "text", "content": {"text": text}}
    if secret:
        stamp = timestamp if timestamp is not None else str(int(time.time()))
        payload["timestamp"] = stamp
        payload["sign"] = feishu_sign(stamp, secret)
    return payload


def notify(webhook: str, secret: str, text: str, timeout: float) -> int:
    if not webhook:
        print("FEISHU_WEBHOOK is not configured; relying on GitHub Actions failure notifications.")
        return 0
    payload = build_feishu_payload(text, secret)
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        webhook,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # Never forward the site-probe header to Feishu, including after a redirect.
    _strip_probe_header(request)
    with _notify_opener().open(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", "replace")
        status = response.status
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        for key in ("StatusCode", "code"):
            if key in parsed and parsed[key] not in (0, "0"):
                print(f"feishu notify rejected {key}={parsed[key]}", file=sys.stderr)
                return 1
    print(f"feishu notify HTTP {status}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Secondary SeqChem uptime probe")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="Probe explicitly provided URLs")
    check.add_argument("--site", required=True)
    check.add_argument("--site-health", required=True)
    check.add_argument("--api-health", required=True)
    check.add_argument("--convert", required=True)
    check.add_argument("--timeout", type=float, default=20)

    alert = sub.add_parser("notify", help="POST a failure text to a Feishu custom-bot webhook")
    alert.add_argument("--text", required=True)
    alert.add_argument("--webhook", default=os.environ.get("FEISHU_WEBHOOK", ""))
    alert.add_argument("--timeout", type=float, default=20)
    return parser


class _NotifyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Feishu redirects must not carry the site-probe header to any host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        absolute = urllib.parse.urljoin(req.full_url, newurl)
        redirected = super().redirect_request(req, fp, code, msg, headers, absolute)
        if redirected is not None:
            _strip_probe_header(redirected)
        return redirected


def _notify_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NotifyRedirectHandler)


def _run(argv: list[str] | None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "check":
        errors = run_checks(args.site, args.site_health, args.api_health, args.convert, args.timeout)
        if errors:
            print("uptime check failed:", file=sys.stderr)
            for error in errors:
                print(f"- {error}", file=sys.stderr)
            return 1
        return 0
    secret = os.environ.get("FEISHU_WEBHOOK_SECRET", "")
    return notify(args.webhook, secret, args.text, args.timeout)


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv)
    except ProbeKeyError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"notify request failed: {exc.__class__.__name__}", file=sys.stderr)
        return 1
    except Exception:
        sys.stderr.write(redact_probe_key(traceback.format_exc()))
        return 1


if __name__ == "__main__":
    sys.exit(main())
