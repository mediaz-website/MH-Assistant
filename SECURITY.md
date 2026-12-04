# Security Policy

## Core Security Principles
1. **No OS Security Bypass:** MH Computer Assistant never bypasses Windows UAC, lock screen, protected credentials, or third-party app safeguards.
2. **Allowlisted Actions Only (No Arbitrary Shell):** The Windows agent executes only explicitly typed, allowlisted actions (`L0`–`L3`). Arbitrary AI-generated shell commands are rejected.
3. **Explicit Pairing & Revocation:** Only paired, user-confirmed devices with valid revocable credentials can connect. Revoked or expired tokens are immediately rejected.
4. **Least Privilege & Redaction:** Secrets, tokens, passwords, and OTPs are never logged or sent to AI models. Secrets are stored in OS secure storage (`Windows Credential Manager` via `keyring`).
5. **Physical Local Stop:** The Windows tray app provides an immediate local disconnect/stop control and visible remote-session indicator.
