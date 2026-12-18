# Local material archive, 2026-12-18

[简体中文](README.md)

This branch preserves local source, documentation and review helpers whose contents were not found in the fetched remote Git history. [source-manifest.json](source-manifest.json) records each original location, base commit and SHA-256. Diagnostic variants remain in separate directories and do not replace product code.

Original logs, review bundles and experiment records are attached to the [historical archive release](https://github.com/NoctilumeDev/test/releases/tag/local-archive-2026-12-18). Its file manifest records original locations, archive members and SHA-256 values. Both failed and successful runs are retained without rewriting their bytes.

This preserves materials; it does not qualify a new product version. Rebuildable caches, virtual environments and private configuration are excluded from public evidence packages. Excluded materials are not deleted on that basis.

Additional standalone experiment runners and notes are indexed in [supplement-source-manifest.json](supplement-source-manifest.json). Supplemental release assets have their own manifest and checksums. Identical files can share a ZIP member; `original_member` retains each original relative location.

After downloading all assets, run `python restore_evidence.py DOWNLOAD_DIRECTORY` to verify the main manifest, or add `--manifest supplement-evidence-manifest.json` for the supplement. Add `--output NEW_DIRECTORY` to restore the relative tree. Local paths inside historical scripts identify their original environment and may need adjustment for replay.
