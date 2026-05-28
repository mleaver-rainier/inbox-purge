# Inbox Purge — Gmail Edition

Locally-hosted AI tool to find and unsubscribe from marketing emails in your
Gmail Promotions, Updates, Forums, and Social tabs. Nothing leaves your Mac
Mini except email metadata (sender, subject, preview) sent to Claude for
classification. Email body content is never read or transmitted.

---

## Prerequisites

- Python 3.11+ (`brew install python` if needed)
- An Anthropic API key → https://console.anthropic.com
- A Google Cloud project with Gmail API enabled (free, ~5 minutes below)

---

## Step 1 — Google Cloud Setup (one-time)

### 1a. Create a project
1. Go to https://console.cloud.google.com
2. Click the project dropdown (top left) → **New Project**
3. Name it "Inbox Purge" → Create

### 1b. Enable Gmail API
1. In your new project, go to **APIs & Services → Library**
2. Search "Gmail API" → click it → **Enable**

### 1c. Configure OAuth consent screen
1. Go to **APIs & Services → OAuth consent screen**
2. Choose **External** → Create
3. Fill in:
   - App name: `Inbox Purge`
   - User support email: your Gmail address
   - Developer contact: your Gmail address
4. Click Save and Continue through the remaining screens (no scopes needed here)
5. On the **Test users** screen, add your Gmail address → Save

### 1d. Create OAuth credentials
1. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**
2. Application type: **Desktop app**
3. Name: `Inbox Purge Desktop`
4. Click Create → **Download JSON**
5. Rename the downloaded file to `gmail_unsub_credentials.json`
6. Move it to your home folder: `~/gmail_unsub_credentials.json`

---

## Step 2 — Install and run

```bash
# Create a folder for the tool
mkdir ~/inbox-purge && cd ~/inbox-purge

# Copy app.py, requirements.txt, and the ui/ folder here
# (or clone from wherever you saved these files)

# Create a virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run (replace with your actual API key)
ANTHROPIC_API_KEY="sk-ant-..." python app.py
```

Your browser will open automatically to http://localhost:5555

---

## Step 3 — First-time authentication

When you click **Scan inbox** the first time, a browser tab will open asking
you to sign in to Google and grant the app access to your Gmail.

You may see a warning: *"Google hasn't verified this app"*
→ Click **Advanced** → **Go to Inbox Purge (unsafe)**

This is normal for personal OAuth apps not submitted for Google verification.
The app only ever runs locally on your machine.

The token is saved to `~/.gmail_unsub_token.json`. Subsequent scans skip auth.

---

## What gets scanned

Gmail's category tabs map to these labels:
- **CATEGORY_PROMOTIONS** → Promotions tab
- **CATEGORY_UPDATES**    → Updates tab
- **CATEGORY_FORUMS**     → Forums tab
- **CATEGORY_SOCIAL**     → Social tab

Up to 250 emails are fetched per scan (adjust `MAX_EMAILS` in app.py).

---

## How unsubscribing works

For each approved email, the tool tries in order:

1. **RFC 8058 one-click POST** — sends a single HTTP POST to the sender's
   unsubscribe endpoint. Instant, no browser needed. Most major senders support this.

2. **Mailto unsubscribe** — sends an unsubscribe email from your Gmail account
   via the Gmail API. Works for senders that prefer email-based unsubscribes.

3. **Manual URL** — opens the unsubscribe page in your browser for senders
   that require clicking through a web form. You handle the final click.

**Nothing fires until you click the Unsubscribe button in the UI.**

---

## Privacy

- Credentials file: `~/gmail_unsub_credentials.json` (keep this private)
- Token file: `~/.gmail_unsub_token.json` (delete to force re-auth)
- Email body content is **never** fetched or sent anywhere
- Only sender name, email address, subject, and Gmail snippet (first ~200 chars)
  are sent to the Anthropic API for classification
- To fully revoke access: delete the token file AND visit
  https://myaccount.google.com/permissions and remove "Inbox Purge"

---

## Folder structure

```
inbox-purge/
├── app.py            # Flask backend + Gmail API + AI classification
├── requirements.txt
├── README.md
└── ui/
    └── index.html    # Local approval gate UI
```

---

## Troubleshooting

**"credentials.json not found"**
→ Make sure `~/gmail_unsub_credentials.json` exists (Step 1d above)

**Auth loop / token expired**
→ Delete `~/.gmail_unsub_token.json` and re-run

**"This app is blocked"**
→ Your Google Workspace org may block unverified apps.
  Use a personal Gmail account, or have your admin whitelist the Client ID.

**Rate limit errors**
→ Reduce `MAX_EMAILS` in app.py and run multiple sessions

**Promotions tab is empty**
→ Gmail may not have categorized your emails yet, or you have them disabled.
  Check Gmail Settings → Inbox → Categories.
