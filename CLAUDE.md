# Inbox Purge — Mac Installer Build Instructions for Claude Code

## Project Overview
Inbox Purge is a local Flask web application that connects to Gmail via OAuth2,
scans email category tabs (Promotions, Updates, Forums, Social, Primary),
groups emails by sender, and allows bulk unsubscribing and trash cleanup.
It runs a local web server on port 5555 and opens a browser UI automatically.

## Current Project Structure
```
inbox-purge/
├── app.py              # Flask backend — Gmail API, OAuth, unsubscribe logic
├── requirements.txt    # Python dependencies
├── ui/
│   └── index.html      # Single-file frontend UI
├── .idea/              # PyCharm project files
└── CLAUDE.md           # This file
```

## Goal: Build a macOS Installer (.dmg)

Build a fully self-contained macOS application that:
1. Bundles Python + all dependencies — user needs no Python installed
2. Packages as a proper .app bundle (double-clickable)
3. Wraps in a .dmg installer for distribution
4. Handles first-run setup (credentials file placement guidance)
5. Targets macOS 13 Ventura and later, Apple Silicon (arm64) + Intel (x86_64) universal

---

## Build Approach: py2app

Use `py2app` to create the .app bundle, then `create-dmg` or `hdiutil` for the .dmg.

### Step 1 — Install build tools
```bash
pip install py2app
brew install create-dmg   # optional, hdiutil works too
```

### Step 2 — Create setup.py for py2app

Create `setup.py` in the project root:

```python
from setuptools import setup

APP = ['app.py']
DATA_FILES = [
    ('ui', ['ui/index.html']),
]
OPTIONS = {
    'argv_emulation': False,
    'plist': {
        'CFBundleName':             'Inbox Purge',
        'CFBundleDisplayName':      'Inbox Purge',
        'CFBundleIdentifier':       'com.inboxpurge.app',
        'CFBundleVersion':          '1.0.0',
        'CFBundleShortVersionString': '1.0',
        'NSHighResolutionCapable':  True,
        'LSUIElement':              False,   # Show in dock
        'NSHumanReadableCopyright': '© 2026 Michael Leaver',
    },
    'packages': [
        'flask', 'flask_cors', 'google', 'google.auth',
        'google.oauth2', 'google_auth_oauthlib', 'googleapiclient',
        'anthropic', 'requests', 'msal',
    ],
    'excludes': ['tkinter', 'test', 'unittest'],
    'iconfile': 'icon.icns',   # See Step 4 below
}

setup(
    app=APP,
    data_files=DATA_FILES,
    options={'py2app': OPTIONS},
    setup_requires=['py2app'],
)
```

### Step 3 — Modify app.py for bundled environment

When running as a .app bundle, the working directory and resource paths change.
Update `app.py` to handle both development and bundled modes:

At the top of app.py, after imports, add:
```python
import sys

# Detect if running as a py2app bundle
if getattr(sys, 'frozen', False):
    # Running inside .app bundle
    BUNDLE_DIR = os.path.dirname(sys.executable)
    RESOURCES_DIR = os.path.join(BUNDLE_DIR, '..', 'Resources')
    UI_DIR = os.path.join(RESOURCES_DIR, 'ui')
else:
    # Running in development
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
    UI_DIR = os.path.join(BUNDLE_DIR, 'ui')
```

Then update the Flask static folder init:
```python
app = Flask(__name__, static_folder=UI_DIR, static_url_path="")
```

And update the index route:
```python
@app.route("/")
def index():
    return send_from_directory(UI_DIR, "index.html")
```

### Step 4 — Create app icon

Create `icon.icns` for the app. Options:
- Design a simple scissors/envelope icon at 1024x1024px
- Use `iconutil` to convert a .iconset folder to .icns:

```bash
mkdir icon.iconset
# Add icon_512x512@2x.png (1024px), icon_256x256.png, icon_128x128.png, etc.
iconutil -c icns icon.iconset
```

Or use a placeholder icon for now and note it can be replaced later.

### Step 5 — First-run setup wizard

When the app launches and `~/gmail_unsub_credentials.json` does NOT exist,
instead of crashing, show a setup page in the browser:

Add to app.py a new route `/setup` that serves a setup wizard HTML page explaining:
1. How to create a Google Cloud project
2. How to enable Gmail API
3. How to create OAuth credentials
4. Where to place the downloaded JSON file (renamed to `gmail_unsub_credentials.json`)
5. A "Check again" button that re-checks for the file

The main `/` route should redirect to `/setup` if credentials are missing.

### Step 6 — Build the .app

```bash
# Clean build
rm -rf build dist

# Build
python setup.py py2app

# Result: dist/Inbox Purge.app
```

### Step 7 — Create the .dmg

```bash
# Option A: using create-dmg (prettier)
create-dmg \
  --volname "Inbox Purge" \
  --volicon "icon.icns" \
  --window-pos 200 120 \
  --window-size 600 400 \
  --icon-size 100 \
  --icon "Inbox Purge.app" 175 190 \
  --hide-extension "Inbox Purge.app" \
  --app-drop-link 425 190 \
  "Inbox Purge.dmg" \
  "dist/"

# Option B: using hdiutil (built into macOS, no brew needed)
hdiutil create -volname "Inbox Purge" \
  -srcfolder dist/ \
  -ov -format UDZO \
  "Inbox Purge.dmg"
```

---

## Additional Tasks for Claude Code

### A. Makefile for easy builds
Create a `Makefile` with targets:
- `make dev`    — run in development mode
- `make build`  — build .app
- `make dmg`    — build .dmg
- `make clean`  — remove build artifacts

### B. Setup wizard page
Create `ui/setup.html` — a standalone page (no Flask dependency) that:
- Walks through Google Cloud Console setup step by step
- Has a numbered checklist the user can tick off
- Has a "I've placed the credentials file" button that calls `/api/check-credentials`
- Redirects to `/` when credentials are found
- Matches the visual style of `index.html`

### C. Version info endpoint
Add `GET /api/version` that returns:
```json
{"version": "1.0.0", "build": "py2app", "python": "3.11.x"}
```

### D. Auto-updater stub
Add a `GET /api/check-update` endpoint that checks a GitHub releases URL
for a newer version and returns whether an update is available.

### E. Notarization notes
For distribution outside the Mac App Store, the .app needs to be:
1. Code-signed with an Apple Developer certificate
2. Notarized with Apple's notary service
Document the commands needed but don't run them (requires Apple Developer account).

---

## Important Constraints

- Do NOT change the core Gmail API logic, OAuth flow, or unsubscribe mechanisms
- Do NOT change the UI design or color scheme
- The app MUST work in both development mode (`python app.py`) and bundled mode
- All file paths must use the bundle-aware path detection from Step 3
- The credentials file location (`~/gmail_unsub_credentials.json`) and token
  file (`~/.gmail_unsub_token.json`) must remain in the user's home directory,
  NOT inside the app bundle (they are user-specific)
- The log file (`~/.inbox_purge_log.json`) must also stay in the home directory

## Testing Checklist

Before finalizing the build, verify:
- [ ] App launches and opens browser automatically
- [ ] Missing credentials.json shows setup wizard, not an error
- [ ] OAuth flow completes and token is saved to ~/
- [ ] Scan works and returns correct sender groups
- [ ] Unsubscribe (one-click, mailto, manual) all work
- [ ] History tab loads and trash function works
- [ ] Log persists across app restarts
- [ ] App quits cleanly when browser window is closed or Cmd+Q
- [ ] Works on both Apple Silicon and Intel Macs
