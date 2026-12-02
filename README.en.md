# Skyski Shared Email v0.9.6

v0.9.4: Personal/shared mail templates and HTML stationery, with embedded images and fallback text. Recipient and subject fields in the editor expand and shrink as text wraps; wrapping never adds line breaks to the sent headers. Existing review and autosave rules remain in force.


Version 0.9.6 passed automated regression; production security audit and live mailbox integration remain pending.

## Next steps

Validate live Gmail, Outlook and AI integration and long-running operation. Consult the original Chinese README for the version-specific limitations and deployment steps.

## Version history

- v0.1.0: Dual mailbox and multi-user collaboration; Windows deployment.
- v0.2.0: Draft review and AI-assisted email processing.
- v0.3.0: Custom rules and draft autosave.
- v0.4.0: Outgoing attachments.
- v0.5.0: Outlook large attachments and online previews.
- v0.6.0: Office layout previews, forwarding attachments and upload resumption.
- v0.7.0: Preview cache, upload progress and resumable browser uploads.
- v0.8.0: Upload speed and estimated remaining time.
- v0.9.0: Skyski user interface.
- v0.9.1: Simplified navigation and inbox filters.
- v0.9.2: Remove email deletion; retain archiving.
- v0.9.3: Approved brighter hierarchical interface theme.
- v0.9.4: Personal/shared templates, HTML stationery and auto-growing header fields.
- v0.9.5: Recipient chips, dark/system/scheduled appearance, custom palettes and Windows initialization fixes.
- v0.9.6: Auto-growing/shrinking message and template bodies; corrected dark/custom button states.

## Prerequisites

Windows: 64-bit Windows Server 2022 (tested) or Windows 10/11 (not separately tested) and 64-bit Python 3.12 (recommended) or 3.13 with pip and venv. Linux: maintained Docker Engine and Compose v2; the image supplies Python 3.12 and LibreOffice components. Suggested starting resources (not measured minimums): 2 CPU cores, 4 GB RAM and 10 GB free space; 8 GB RAM for multiple users or Office previews. Use a supported browser; port 8080 is bound to loopback by default. Install/build requires access to package/image repositories. Mail requires separately authorized Gmail API or Microsoft Graph OAuth applications and network access; AI is optional and off by default. Office layout preview is optional and off by default; Windows requires LibreOffice if enabled. Remote access should use HTTPS with a valid certificate and matching OAuth callback URLs. Runtime dependency ranges are in requirements.txt; development-only dependencies are in requirements-test.txt. No external SQL server or Node.js is required at runtime. See [full prerequisites and checks (Chinese)](README-Requirements.md). Windows Server 2022 native launcher (Python 3.12/3.13), Docker build and deployment, and real Chromium scenarios passed. Live mail and AI integrations remain unverified.

## Deployment

Windows: follow README-Windows.md. Docker: follow README-Docker.md and the included compose.yaml. Keep the data directory and .env configuration when upgrading. Never commit real mailbox credentials, tokens or database files.

This English overview is an archival summary, not a complete translation of the Chinese manual.

## Actual browser screenshots

Screenshots were captured from the running application using synthetic test data. All screenshots were captured from v0.9.6 using the actual backend; these are not screenshots of a native Windows or Docker installation. No real email was sent.

**Unified inbox**

![Unified inbox](docs/screenshots/inbox.png)

**HTML stationery designer**

![HTML stationery designer](docs/screenshots/stationery-02-stationery-designer.png)

**Auto-growing recipient and subject fields**

![Auto-growing recipient and subject fields](docs/screenshots/header-expanded.png)



Version 0.9.5 adds recipient address chips and per-browser appearance controls. See README-Appearance.md.

**Recipient chips**

![Recipient chips](docs/screenshots/recipient-chips.png)

**Dark appearance settings**

![Dark appearance settings](docs/screenshots/appearance-dark-settings.png)

**Dark compose view**

![Dark compose view](docs/screenshots/dark-compose.png)

**Custom appearance**

![Custom appearance](docs/screenshots/appearance-custom.png)

**Mobile compose**

![Mobile compose](docs/screenshots/mobile-compose.png)

Message and template body fields automatically grow and shrink, preserve explicit newlines and scroll with the editor rather than inside the field. The existing save and review workflow is unchanged.

**Expanded message body**

![Expanded message body](docs/screenshots/header-body-expanded.png)

**Collapsed message body**

![Collapsed message body](docs/screenshots/header-body-collapsed.png)


Development branch: account disable/reactivation, forced password reset, TOTP with recovery codes and browser-native new-mail notifications. See README-Security.md / README-Security.txt; regression results are tracked in GitHub Actions.
