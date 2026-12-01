# Skyski Shared Email v0.9.4

v0.9.4: Personal/shared mail templates and HTML stationery, with embedded images and fallback text. Recipient and subject fields in the editor expand and shrink as text wraps; wrapping never adds line breaks to the sent headers. Existing review and autosave rules remain in force.


Development preview; not a verified production release.

## Next steps

Validate live Gmail and Outlook integration and real Windows/Docker deployments. Consult the original Chinese README for the version-specific limitations and deployment steps.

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

## Deployment

Windows: follow README-Windows.md. Docker: follow README.md and the included compose.yaml. Keep the data directory and .env configuration when upgrading. Never commit real mailbox credentials, tokens or database files.

This English overview is an archival summary, not a complete translation of the Chinese manual.
