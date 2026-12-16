# Releasing

The repository's release contract is defined in `AGENTS.md`. Python package
publication must use `tools/release_guard.py publish`; follow its clean-commit,
wheel/sdist, runtime verification, signed attestation, remote-ref, and artifact
hash requirements exactly. Do not publish directly with Twine.

GitHub source archives exclude local symlinks, model weights, private reference
recordings, premade emotion fixtures, environments, binaries, caches, and build
outputs. The explicitly licensed `personas/default/neutral.wav` is included in
source archives and official Sura application packages. Premade emotion
recordings may be attached only as a separate, optional release asset after
their provenance and license are documented. Do not publish the user's private
`reference-audio`.
