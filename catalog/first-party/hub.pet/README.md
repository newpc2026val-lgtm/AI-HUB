# Orbit companion, first-party Hub package 1.0.0

Existing Orbit presentation code and CSS, physically separated from the Hub install. The three exact pinned files under `1.0.0/` are the installable artifact; this README, scoped MIT LICENSE and attribution notice intentionally sit one level above it. The complete MIT notice and its scope are also embedded in each installed JS/CSS artifact. It imports only the Hub's trusted UI primitives and has no network requests, binary files, remote script execution, or added runtime permissions.

Hub must confirm a matching host-pinned first-party index, fetch each exact file from the immutable GitHub commit, verify size and SHA-256, and publish to a guarded local cache. The user must then explicitly select Install inside Hub. Disabling/uninstalling uses the existing local transactional registry. No generic executable plugin capability is granted.

This is the first intended publication of 1.0.0. Its reviewed license-only revision replaces the earlier unpublished, uninstalled candidate pins. Do not modify these bytes after publication while retaining 1.0.0; new first-party artifacts require new reviewed host pins.
