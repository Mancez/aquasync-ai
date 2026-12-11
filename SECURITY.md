# Security

- **Never commit real credentials.** The public firmware ships with `AP_PASS = "CHANGE-ME-123"` and empty hotspot details. Set your own before flashing, and keep that copy out of the repository.
- The HTTP API has no login. Access is limited to devices on the AquaSync-AI Wi-Fi, so use a strong password (8+ characters, not a dictionary word).
- AquaSync AI is a student prototype. It is not certified for unattended industrial use. Keep the hardware emergency stop within reach.

To report a problem, contact the maintainer listed in the README.
