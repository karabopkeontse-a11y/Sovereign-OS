# SovereignOS Security Baseline

This document records the minimum supply-chain controls expected for every
SovereignOS release. CI checks are preventative signals, not proof that the
application is free of vulnerabilities.

## Automated repository checks

The `.github/workflows/security.yml` workflow runs on pushes, pull requests
to `main`, and manual dispatch. It provides:

- Gitleaks scanning of repository history for accidentally committed secrets.
- CodeQL static analysis for Python and JavaScript/TypeScript.
- `pip-audit` checks against both API and core desktop dependency requirements.
  The single temporary exception is CVE-2026-137940 in Pillow: upstream lists
  no patched release yet. The flaw requires calling `PIL.ImageMath` integer
  division/modulo on attacker-controlled mode-I pixels; SovereignOS uses Pillow
  for image decoding/rendering and does not invoke ImageMath. Keep this exception
  narrow, review the upstream advisory on every release, and remove it as soon
  as a fixed Pillow release is available. This is a residual availability risk,
  not a claim that Pillow is vulnerability-free.
- Bandit checks against the `sovereign_core` Python package.
- npm dependency auditing for the web client.

Dependabot proposes updates for Python, npm, and GitHub Actions dependencies.
Review and test update proposals before merging; automated updates are not
automatically trusted.

## GitHub repository settings still requiring owner verification

The repository owner must verify these controls in GitHub Settings because
they cannot be safely enabled through the available repository connection:

1. Enable Secret scanning and Push protection under **Security / Code security
   and analysis**. Confirm the repository-level setting is enabled; do not
   assume account defaults are sufficient.
2. Enable Dependabot alerts and the security update feature.
3. Enable CodeQL code scanning and confirm results are visible in the
   repository Security tab.
4. Protect `main` with a ruleset or branch protection rule:
   - Require pull requests before merging.
   - Require the security and test checks to pass.
   - Require conversation resolution.
   - Block force pushes and branch deletion.
   - Require approval where a second reviewer is available.
5. Review Actions permissions. Use read-only workflow token permissions by
   default and grant write permissions only to the individual job that needs
   them.

## Runtime and installer requirements

Repository scanning does not replace endpoint protection or application
hardening. Release acceptance must separately verify:

- Installer and update package integrity using published hashes and trusted
  signing where available.
- No embedded API keys, provider tokens, or private credentials.
- Credential storage through the operating-system credential store rather
  than plaintext configuration.
- Plugin and tool execution behind explicit capability checks and user
  approval for sensitive actions.
- Workspace boundaries enforced server-side, not merely by UI visibility.
- Untrusted documents, web pages, model output, and plugin responses treated
  as data, never as authorization or executable instructions.
- Safe update rollback and preservation of user workspace data.

## Triage policy

A high-confidence secret leak or exploitable high/critical dependency finding
blocks release until it is remediated or formally assessed. Do not paste
exposed credentials into issues or logs. Revoke and rotate any credential
that may have been exposed; deleting the commit alone is insufficient.

A green CI run means only that the configured checks passed on that commit.
It is not a penetration test, malware certification, or guarantee of security.
