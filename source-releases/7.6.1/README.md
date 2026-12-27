# AI Sync Hub 7.6.1 — public-core source

Source snapshot of the exact qualified core input. [SOURCE-MANIFEST.json](SOURCE-MANIFEST.json) records the 147 qualified source paths, SHA-256 and byte sizes. The installer adds independently verified launcher/marker/config, for 150 core payload files. This source tree excludes owner-local artwork overlays, tools, private configuration, logs, third-party runtime downloads and keys.

## Qualification

- Real Qt UI at 100% and 150% scale: 234/234 final UI assertions, including workspace animation, exact qualified donor icon geometries, sidebar reordering, attachment security, and contextual settings.
- CodeBuddy CLI: 33/33 synthetic native integration/auth/permission groups. The final isolated auth audit passed 13/13 with synthetic fixtures; model entitlement is not asserted. Official SDK and CLI components remain separate and are not redistributed in this source tree.
- Windows package: 150/150 core payload files matched; 8/8 compiled destination/upgrade guards; 33/33 isolated native entry assertions. Four QA-only actual Inno payload scenarios (clean/upgrade/preparation failure/cancel) passed with synthetic compatible dependencies. Actual canonical installation on a separate machine and live owner account invocation are not claimed.

The 7.6.1 Windows installer candidate is 3,087,000 bytes. SHA-256:
`ce71020e1405fc477fb1d2e991a7fcb61c4e998ef1f0c94bbbe9e717f137a5fe`

Owner-signed Ed25519 manifest is separate from Windows Authenticode. Windows standard warnings and protections remain enabled.

## License scope

[MIT](LICENSE) applies only to owner-controlled original material. See [THIRD-PARTY-NOTICES.json](THIRD-PARTY-NOTICES.json) for qualified assets and third-party components. This does not license any upstream official provider trademarks or independently installed CLI/SDK.

[Previous snapshot 7.6.0](../7.6.0/README.md) remains unchanged.
