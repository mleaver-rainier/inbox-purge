from setuptools import setup

APP = ['app.py']
DATA_FILES = [
    ('ui', ['ui/index.html', 'ui/setup.html', 'ui/help.html']),
]
OPTIONS = {
    'argv_emulation': False,
    'plist': {
        'CFBundleName':               'Inbox Purge',
        'CFBundleDisplayName':        'Inbox Purge',
        'CFBundleIdentifier':         'com.inboxpurge.app',
        'CFBundleVersion':            '1.0.0',
        'CFBundleShortVersionString': '1.0',
        'NSHighResolutionCapable':    True,
        'LSUIElement':                False,
        'NSHumanReadableCopyright':   '© 2026 Michael Leaver',
    },
    # google.* are namespace packages — py2app's imp.find_module can't locate
    # them; list only concrete top-level packages here and let the import graph
    # pull in google.auth / google.oauth2 via includes below.
    'packages': [
        'flask', 'flask_cors',
        'google_auth_oauthlib', 'googleapiclient',
        'requests',
    ],
    'includes': [
        'google.auth', 'google.auth.transport.requests',
        'google.auth.transport.urllib3',
        'google.oauth2', 'google.oauth2.credentials',
        'google.oauth2.service_account',
        'googleapiclient.discovery', 'googleapiclient.errors',
    ],
    'excludes': ['tkinter'],
    'iconfile': 'icon.icns',
}

setup(
    app=APP,
    data_files=DATA_FILES,
    options={'py2app': OPTIONS},
    setup_requires=['py2app'],
)
