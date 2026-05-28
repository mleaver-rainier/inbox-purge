"""
Inbox Purge — Gmail Edition (No AI)
Scans Gmail categories/folders of your choice, groups by sender,
lets you pick which senders to unsubscribe from.
"""

import os
import sys

# Early crash reporter — fires even if a later import fails.
# Uses only builtins so nothing can go wrong before this runs.
_EARLY_LOG = os.path.expanduser("~/.inbox_purge_debug.log")
def _early_excepthook(exc_type, exc_value, exc_tb):
    import traceback, datetime
    with open(_EARLY_LOG, "a") as _f:
        _f.write(f"\n--- crash {datetime.datetime.now()} ---\n")
        traceback.print_exception(exc_type, exc_value, exc_tb, file=_f)
    sys.__excepthook__(exc_type, exc_value, exc_tb)
sys.excepthook = _early_excepthook
try:
    with open(_EARLY_LOG, "a") as _f:
        _f.write(f"\n--- launch {__import__('datetime').datetime.now()} Python {sys.version} frozen={getattr(sys,'frozen',False)} ---\n")
except Exception:
    pass
import re
import json
import base64
import logging
import threading
import time
import webbrowser
from email.mime.text import MIMEText
from typing import Optional
from collections import defaultdict

import requests
from flask import Flask, jsonify, request, send_from_directory, redirect
from flask_cors import CORS
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# ─────────────────────────── Bundle-aware paths ───────────────────────

if getattr(sys, 'frozen', False):
    # Running inside .app bundle (py2app)
    BUNDLE_DIR    = os.path.dirname(sys.executable)
    RESOURCES_DIR = os.path.join(BUNDLE_DIR, '..', 'Resources')
    UI_DIR        = os.path.join(RESOURCES_DIR, 'ui')
else:
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
    UI_DIR     = os.path.join(BUNDLE_DIR, 'ui')

# ─────────────────────────── Configuration ───────────────────────────

CREDENTIALS_FILE = os.path.expanduser("~/gmail_unsub_credentials.json")
TOKEN_FILE       = os.path.expanduser("~/.gmail_unsub_token.json")
LOG_FILE         = os.path.expanduser("~/.inbox_purge_log.json")

APP_VERSION = "1.0.0"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
]

# Map of UI key -> Gmail label ID (None = no label filter = All Mail)
LABEL_MAP = {
    "promotions": "CATEGORY_PROMOTIONS",
    "updates":    "CATEGORY_UPDATES",
    "forums":     "CATEGORY_FORUMS",
    "social":     "CATEGORY_SOCIAL",
    "primary":    "INBOX",
    "all":        None,
}

DEFAULT_CATEGORIES = ["promotions", "updates", "forums", "social"]
DEFAULT_MAX        = 500

# ─────────────────────────── App Setup ────────────────────────────────

DEBUG_LOG = os.path.expanduser("~/.inbox_purge_debug.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(DEBUG_LOG, encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)
log.info(f"Inbox Purge starting — Python {sys.version}, frozen={getattr(sys, 'frozen', False)}, UI_DIR={UI_DIR}")

app = Flask(__name__, static_folder=UI_DIR, static_url_path="")
CORS(app)

state = {
    "status":        "idle",
    "scan_progress": {"current": 0, "total": 0, "message": ""},
    "senders":       [],
    "results":       [],
    "scan_config":   {"categories": DEFAULT_CATEGORIES, "max_emails": DEFAULT_MAX},
}

# ─────────────────────────── Gmail Auth ───────────────────────────────

def get_gmail_service():
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                _save_token(creds)
                return build("gmail", "v1", credentials=creds)
            except Exception as e:
                log.warning(f"Token refresh failed: {e}")
                creds = None

        if not os.path.exists(CREDENTIALS_FILE):
            raise FileNotFoundError(
                f"credentials.json not found at {CREDENTIALS_FILE}. "
                "See README for setup instructions."
            )

        flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
        creds = flow.run_local_server(port=8765, open_browser=True,
                                      success_message="Auth complete — return to Inbox Purge.")
        _save_token(creds)

    return build("gmail", "v1", credentials=creds)

def _save_token(creds):
    with open(TOKEN_FILE, "w") as f:
        f.write(creds.to_json())

# ─────────────────────────── Gmail Fetching ───────────────────────────

def fetch_message_ids(service, categories: list[str], max_emails: int) -> list[str]:
    """Fetch message IDs for the selected categories, deduplicated, with proper pagination."""
    seen = set()
    ids  = []

    for cat in categories:
        if len(ids) >= max_emails:
            break
        label_id   = LABEL_MAP.get(cat)
        cat_count  = 0
        next_token = None

        while len(ids) < max_emails:
            try:
                kwargs = {
                    "userId":     "me",
                    "maxResults": min(500, max_emails - len(ids)),
                }
                if label_id:
                    kwargs["labelIds"] = [label_id]
                if next_token:
                    kwargs["pageToken"] = next_token

                resp  = service.users().messages().list(**kwargs).execute()
                msgs  = resp.get("messages", [])

                if not msgs:
                    break

                for m in msgs:
                    if m["id"] not in seen:
                        seen.add(m["id"])
                        ids.append(m["id"])
                        cat_count += 1

                next_token = resp.get("nextPageToken")
                if not next_token:
                    break   # No more pages for this category

            except HttpError as e:
                log.warning(f"Could not fetch {cat}: {e}")
                break

        log.info(f"  {cat}: {cat_count} messages fetched")

    return ids

def get_message_metadata(service, msg_id: str) -> Optional[dict]:
    try:
        return service.users().messages().get(
            userId="me",
            id=msg_id,
            format="metadata",
            metadataHeaders=["Subject", "From", "Date",
                             "List-Unsubscribe", "List-Unsubscribe-Post"],
        ).execute()
    except HttpError as e:
        log.warning(f"Could not fetch {msg_id}: {e}")
        return None

def parse_headers(headers: list) -> dict:
    return {h["name"].lower(): h["value"] for h in (headers or [])}

def parse_from(from_str: str) -> tuple[str, str]:
    m = re.match(r'^"?([^"<]*)"?\s*<([^>]+)>', from_str.strip())
    if m:
        return m.group(1).strip(), m.group(2).strip().lower()
    return "", from_str.strip().lower()

def extract_unsubscribe(headers: dict) -> dict:
    unsub = {"mailto": None, "url": None, "one_click": False}
    raw = headers.get("list-unsubscribe", "")
    if raw:
        mm = re.search(r"<(mailto:[^>]+)>", raw, re.IGNORECASE)
        um = re.search(r"<(https?://[^>]+)>", raw, re.IGNORECASE)
        if mm: unsub["mailto"] = mm.group(1)
        if um: unsub["url"]    = um.group(1)
    if "one-click" in headers.get("list-unsubscribe-post", "").lower():
        unsub["one_click"] = True
    return unsub

def sender_domain(email_addr: str) -> str:
    parts = email_addr.split("@")
    return parts[1] if len(parts) == 2 else email_addr

# ─────────────────────────── Grouping ─────────────────────────────────

def group_by_sender(messages: list[dict]) -> list[dict]:
    groups = defaultdict(lambda: {
        "from_email": "", "from_name": "", "domain": "",
        "count": 0, "subjects": [], "latest_date": "",
        "unsub": {"mailto": None, "url": None, "one_click": False},
        "has_auto_unsub": False, "selected": False, "message_ids": [],
    })

    for msg in messages:
        hdrs       = parse_headers(msg.get("payload", {}).get("headers", []))
        name, addr = parse_from(hdrs.get("from", ""))
        if not addr:
            continue
        unsub   = extract_unsubscribe(hdrs)
        subject = hdrs.get("subject", "(no subject)")
        date    = hdrs.get("date", "")

        g = groups[addr]
        g["from_email"] = addr
        g["from_name"]  = g["from_name"] or name
        g["domain"]     = sender_domain(addr)
        g["count"]     += 1
        g["message_ids"].append(msg["id"])
        if len(g["subjects"]) < 3:
            g["subjects"].append(subject[:80])
        if not g["latest_date"] or date > g["latest_date"]:
            g["latest_date"] = date

        if unsub["one_click"] and not g["unsub"]["one_click"]:
            g["unsub"] = unsub
        elif unsub["url"] and not g["unsub"]["url"]:
            g["unsub"]["url"] = unsub["url"]
        elif unsub["mailto"] and not g["unsub"]["mailto"]:
            g["unsub"]["mailto"] = unsub["mailto"]

        g["has_auto_unsub"] = bool(g["unsub"].get("url") or g["unsub"].get("mailto"))
        g["selected"] = g["has_auto_unsub"]

    # Mark already-unsubscribed senders from the persistent log
    log_dict = load_log()
    for g in groups.values():
        if g["from_email"] in log_dict:
            g["already_unsubscribed"] = True
            g["selected"] = False
            g["unsub_date"] = log_dict[g["from_email"]].get("date", "")
        else:
            g["already_unsubscribed"] = False
            g["unsub_date"] = ""

    return sorted(groups.values(), key=lambda x: x["count"], reverse=True)

# ─────────────────────────── Unsubscribe ──────────────────────────────

def do_unsubscribe(service, sender: dict) -> dict:
    unsub      = sender["unsub"]
    from_email = sender["from_email"]

    if unsub.get("one_click") and unsub.get("url"):
        try:
            r = requests.post(
                unsub["url"],
                data="List-Unsubscribe=One-Click",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=15, allow_redirects=True,
            )
            if r.status_code < 400:
                return {"method": "one_click_post", "success": True, "detail": f"HTTP {r.status_code}"}
        except Exception as e:
            log.warning(f"One-click POST failed for {from_email}: {e}")

    if unsub.get("mailto"):
        try:
            mailto = unsub["mailto"].replace("mailto:", "")
            to_addr, _, qs = mailto.partition("?")
            subject = "Unsubscribe"
            body    = "Please unsubscribe me from this mailing list."
            if qs:
                sm = re.search(r"subject=([^&]+)", qs, re.IGNORECASE)
                bm = re.search(r"body=([^&]+)", qs, re.IGNORECASE)
                if sm: subject = requests.utils.unquote(sm.group(1))
                if bm: body    = requests.utils.unquote(bm.group(1))
            msg = MIMEText(body)
            msg["to"]      = to_addr.strip()
            msg["subject"] = subject
            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
            service.users().messages().send(userId="me", body={"raw": raw}).execute()
            return {"method": "mailto", "success": True, "detail": f"Sent to {to_addr.strip()}"}
        except Exception as e:
            log.warning(f"Mailto failed for {from_email}: {e}")

    if unsub.get("url"):
        return {"method": "manual_url", "success": False,
                "url": unsub["url"], "detail": "Open URL manually"}

    return {"method": "none", "success": False, "detail": "No unsubscribe mechanism found"}

# ─────────────────────────── Background Scanner ───────────────────────

def run_scan(categories: list[str], max_emails: int):
    try:
        state["status"]  = "scanning"
        state["senders"] = []
        state["results"] = []

        def progress(msg, cur=None, tot=None):
            state["scan_progress"]["message"] = msg
            if cur is not None: state["scan_progress"]["current"] = cur
            if tot is not None: state["scan_progress"]["total"]   = tot
            log.info(msg)

        cat_names = ", ".join(categories)
        progress(f"Connecting to Gmail…", 0, 0)
        service = get_gmail_service()

        progress(f"Fetching up to {max_emails} emails from: {cat_names}…")
        msg_ids = fetch_message_ids(service, categories, max_emails)
        total   = len(msg_ids)
        progress(f"Found {total} emails — fetching sender details…", 0, total)

        messages = []
        for i, mid in enumerate(msg_ids):
            detail = get_message_metadata(service, mid)
            if detail:
                messages.append(detail)
            state["scan_progress"]["current"] = i + 1
            if i % 25 == 0:
                progress(f"Fetched {i+1}/{total}…", i+1, total)
            time.sleep(0.03)

        progress("Grouping by sender…", total, total)
        senders = group_by_sender(messages)

        state["senders"] = senders
        state["status"]  = "ready"
        progress(f"Done — {len(senders)} unique senders from {total} emails.")

    except FileNotFoundError as e:
        log.error(str(e))
        state["status"] = "error"
        state["scan_progress"]["message"] = str(e)
    except Exception as e:
        log.error(f"Scan error: {e}", exc_info=True)
        state["status"] = "error"
        state["scan_progress"]["message"] = f"Error: {str(e)}"


# ─────────────────────────── Unsubscribe Log ──────────────────────────

def load_log() -> dict:
    """Load the persistent unsubscribe log. Returns dict keyed by email address."""
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r") as f:
                entries = json.load(f)
            return {e["email"]: e for e in entries}
        except Exception as ex:
            log.warning(f"Could not load log: {ex}")
    return {}

def save_log(log_dict: dict):
    """Save the unsubscribe log to disk."""
    try:
        with open(LOG_FILE, "w") as f:
            json.dump(list(log_dict.values()), f, indent=2)
    except Exception as ex:
        log.warning(f"Could not save log: {ex}")

def append_to_log(results: list):
    """Add newly unsubscribed senders to the persistent log."""
    log_dict = load_log()
    now = time.strftime("%Y-%m-%d")
    for r in results:
        email = r.get("from_email", "").lower().strip()
        if email:
            log_dict[email] = {
                "email":     email,
                "name":      r.get("from_name", ""),
                "date":      now,
                "method":    r.get("method", "unknown"),
                "success":   r.get("success", False),
            }
    save_log(log_dict)
    log.info(f"Log updated: {len(log_dict)} total entries in {LOG_FILE}")

# ─────────────────────────── Flask Routes ─────────────────────────────

@app.route("/")
def index():
    if not os.path.exists(CREDENTIALS_FILE):
        return redirect("/setup")
    return send_from_directory(UI_DIR, "index.html")

@app.route("/setup")
def setup():
    return send_from_directory(UI_DIR, "setup.html")

@app.route("/help")
def help_page():
    return send_from_directory(UI_DIR, "help.html")

@app.route("/api/status")
def api_status():
    return jsonify({
        "status":        state["status"],
        "scan_progress": state["scan_progress"],
        "sender_count":  len(state["senders"]),
        "scan_config":   state["scan_config"],
    })

@app.route("/api/scan", methods=["POST"])
def api_scan():
    if state["status"] in ("scanning", "working"):
        return jsonify({"error": "Already running"}), 409
    data       = request.json or {}
    categories = data.get("categories", DEFAULT_CATEGORIES)
    max_emails = int(data.get("max_emails", DEFAULT_MAX))
    max_emails = max(50, min(max_emails, 5000))  # Clamp to sane range

    # Validate categories
    categories = [c for c in categories if c in LABEL_MAP]
    if not categories:
        categories = DEFAULT_CATEGORIES

    state["scan_config"] = {"categories": categories, "max_emails": max_emails}
    threading.Thread(target=run_scan, args=(categories, max_emails), daemon=True).start()
    return jsonify({"ok": True})

@app.route("/api/senders")
def api_senders():
    return jsonify(state["senders"])

@app.route("/api/unsubscribe", methods=["POST"])
def api_unsubscribe():
    data            = request.json or {}
    selected_emails = set(data.get("emails", []))
    if not selected_emails:
        return jsonify({"error": "No senders provided"}), 400

    state["status"] = "working"
    service = get_gmail_service()
    results = []

    for sender in [s for s in state["senders"] if s["from_email"] in selected_emails]:
        result = do_unsubscribe(service, sender)
        results.append({"from_email": sender["from_email"], "from_name": sender["from_name"],
                        "count": sender["count"], **result})
        time.sleep(0.3)

    append_to_log(results)
    state["results"] = results
    state["status"]  = "ready"
    done = {r["from_email"] for r in results}
    state["senders"] = [s for s in state["senders"] if s["from_email"] not in done]
    return jsonify(results)

@app.route("/api/results")
def api_results():
    return jsonify(state["results"])

@app.route("/api/dismiss", methods=["POST"])
def api_dismiss():
    data   = request.json or {}
    emails = set(data.get("emails", []))
    state["senders"] = [s for s in state["senders"] if s["from_email"] not in emails]
    return jsonify({"ok": True})


@app.route("/api/log")
def api_log():
    """Return the full unsubscribe log."""
    return jsonify(list(load_log().values()))

@app.route("/api/log/import", methods=["POST"])
def api_log_import():
    """
    Import emails from pasted text in the format copied from the results panel:
    ✓ doneCanva <start@engage.canva.com>1 email
    Extracts email addresses from between < and >.
    """
    data = request.json or {}
    text = data.get("text", "")
    if not text:
        return jsonify({"error": "No text provided"}), 400

    # Extract all email addresses from angle brackets
    found = re.findall(r"<([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})>", text)
    if not found:
        return jsonify({"error": "No email addresses found in pasted text"}), 400

    log_dict = load_log()
    now = time.strftime("%Y-%m-%d")
    added = 0
    for email_addr in found:
        email_addr = email_addr.lower().strip()
        if email_addr not in log_dict:
            log_dict[email_addr] = {
                "email":   email_addr,
                "name":    "",
                "date":    now,
                "method":  "imported",
                "success": True,
            }
            added += 1

    save_log(log_dict)
    return jsonify({"ok": True, "added": added, "total": len(log_dict)})

@app.route("/api/log/delete", methods=["POST"])
def api_log_delete():
    """Remove specific emails from the log."""
    data   = request.json or {}
    emails = set(e.lower() for e in data.get("emails", []))
    log_dict = load_log()
    for e in emails:
        log_dict.pop(e, None)
    save_log(log_dict)
    return jsonify({"ok": True, "total": len(log_dict)})


# ─────────────────────────── History & Cleanup Routes ─────────────────

@app.route("/api/history/counts", methods=["POST"])
def api_history_counts():
    """
    For a list of sender email addresses, count how many emails
    from each still exist in Gmail (across all folders).
    Returns {email: count} map.
    """
    data    = request.json or {}
    emails  = data.get("emails", [])
    if not emails:
        return jsonify({}), 400

    service = get_gmail_service()
    counts  = {}

    for addr in emails:
        try:
            # Search for all emails from this sender
            resp = service.users().messages().list(
                userId="me",
                q=f"from:{addr}",
                maxResults=500,
            ).execute()
            count = resp.get("resultSizeEstimate", 0)
            counts[addr] = count
        except HttpError as e:
            log.warning(f"Count failed for {addr}: {e}")
            counts[addr] = -1
        time.sleep(0.05)

    return jsonify(counts)


@app.route("/api/history/trash", methods=["POST"])
def api_history_trash():
    """
    Move all emails from selected senders to Gmail Trash.
    Returns per-sender results with count of messages trashed.
    """
    data    = request.json or {}
    emails  = data.get("emails", [])
    if not emails:
        return jsonify({"error": "No senders provided"}), 400

    service = get_gmail_service()
    results = []

    for addr in emails:
        trashed = 0
        errors  = 0
        try:
            # Fetch all message IDs from this sender
            msg_ids = []
            page_token = None
            while True:
                kwargs = {"userId": "me", "q": f"from:{addr}", "maxResults": 500}
                if page_token:
                    kwargs["pageToken"] = page_token
                resp = service.users().messages().list(**kwargs).execute()
                msgs = resp.get("messages", [])
                msg_ids.extend(m["id"] for m in msgs)
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break

            # Trash in batches using batchModify
            batch_size = 1000
            for i in range(0, len(msg_ids), batch_size):
                batch = msg_ids[i:i+batch_size]
                try:
                    service.users().messages().batchModify(
                        userId="me",
                        body={
                            "ids": batch,
                            "addLabelIds": ["TRASH"],
                            "removeLabelIds": ["INBOX", "CATEGORY_PROMOTIONS",
                                               "CATEGORY_UPDATES", "CATEGORY_FORUMS",
                                               "CATEGORY_SOCIAL", "UNREAD"],
                        }
                    ).execute()
                    trashed += len(batch)
                except HttpError as e:
                    log.warning(f"Batch trash failed for {addr}: {e}")
                    errors += len(batch)
                time.sleep(0.1)

            results.append({
                "email":   addr,
                "trashed": trashed,
                "errors":  errors,
                "success": errors == 0,
            })
        except HttpError as e:
            log.warning(f"Trash failed for {addr}: {e}")
            results.append({"email": addr, "trashed": 0, "errors": 1, "success": False})

    return jsonify(results)

@app.route("/api/check-credentials")
def api_check_credentials():
    exists = os.path.exists(CREDENTIALS_FILE)
    return jsonify({"found": exists, "path": CREDENTIALS_FILE})

@app.route("/api/version")
def api_version():
    build_type = "py2app" if getattr(sys, 'frozen', False) else "development"
    return jsonify({
        "version": APP_VERSION,
        "build":   build_type,
        "python":  sys.version.split()[0],
    })

@app.route("/api/check-update")
def api_check_update():
    RELEASES_URL = "https://api.github.com/repos/mikeleaver0/inbox-purge/releases/latest"
    try:
        r = requests.get(RELEASES_URL, timeout=5,
                         headers={"Accept": "application/vnd.github+json"})
        if r.status_code == 200:
            data = r.json()
            latest = data.get("tag_name", "").lstrip("v")
            has_update = latest and latest != APP_VERSION
            return jsonify({"current": APP_VERSION, "latest": latest,
                            "update_available": has_update,
                            "url": data.get("html_url", "")})
        return jsonify({"current": APP_VERSION, "latest": None,
                        "update_available": False, "error": f"HTTP {r.status_code}"})
    except Exception as e:
        return jsonify({"current": APP_VERSION, "latest": None,
                        "update_available": False, "error": str(e)})


LOCK_FILE = os.path.expanduser("~/.inbox_purge.lock")


def find_free_port(start: int = 5555, max_tries: int = 20) -> int:
    import socket
    for port in range(start, start + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"No free port found in range {start}–{start + max_tries - 1}")


def check_single_instance() -> int | None:
    """Return existing port if another instance is running, else None."""
    if not os.path.exists(LOCK_FILE):
        return None
    try:
        with open(LOCK_FILE) as f:
            data = json.load(f)
        pid  = data["pid"]
        port = data["port"]
        os.kill(pid, 0)   # raises OSError if process is gone
        return port
    except (OSError, KeyError, ValueError):
        os.remove(LOCK_FILE)
        return None


def write_lock(port: int):
    with open(LOCK_FILE, "w") as f:
        json.dump({"pid": os.getpid(), "port": port}, f)


def remove_lock():
    try:
        os.remove(LOCK_FILE)
    except OSError:
        pass


if __name__ == "__main__":
    import atexit

    existing_port = check_single_instance()
    if existing_port:
        log.info(f"Inbox Purge already running on port {existing_port} — opening browser.")
        webbrowser.open(f"http://localhost:{existing_port}")
        sys.exit(0)

    port = find_free_port()
    write_lock(port)
    atexit.register(remove_lock)

    log.info("=" * 55)
    log.info("  Inbox Purge — Gmail Edition (No AI)")
    log.info(f"  http://localhost:{port}")
    log.info("=" * 55)
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    app.run(host="127.0.0.1", port=port, debug=False)
