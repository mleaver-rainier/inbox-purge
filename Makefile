.PHONY: dev build dmg clean

dev:
	python app.py

build: clean
	pip install py2app --quiet
	python setup.py py2app

dmg: build
	@if command -v create-dmg >/dev/null 2>&1; then \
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
			"dist/"; \
	else \
		hdiutil create -volname "Inbox Purge" \
			-srcfolder dist/ \
			-ov -format UDZO \
			"Inbox Purge.dmg"; \
	fi

clean:
	rm -rf build dist
