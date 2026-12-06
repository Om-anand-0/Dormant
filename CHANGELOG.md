# Changelog

All notable changes to Dormant are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-06

### Added

- `dormant scan` shows how long the scan took, and `dormant hibernate` shows the elapsed time and why folders were skipped (too small, in use, git-tracked, hard-linked).
- `dormant scan --profile` shows where scan time goes and the five slowest projects.
- `dormant doctor` prints diagnostics (version, Python, OS, install method, data folder, index, git) to paste into bug reports; `--json` is supported.
- `dormant status --history` shows, per month, how many archives were made, the space they freed and how many have since been woken.
- `dormant prune` can keep the archive store under an opt-in size limit (`max_store_size` in config, or `--max-store-size`): it turns the oldest dependency archives whose project still has a lockfile into reinstall-on-wake records. Build archives and anything without a lockfile are never dropped.
- `dormant schedule add|remove|show` registers a daily or weekly `hibernate` job with Windows Task Scheduler, a systemd user timer or launchd.

### Changed

- `dormant scan` and `dormant hibernate` check each project's last activity in parallel, so scanning many git repositories is faster.

### Fixed

- On Windows, `dormant update` no longer fails because the running `dormant.exe` can't be replaced: it is moved aside during the upgrade and put back if the installer fails or leaves it untouched.

## [0.1.1] - 2026-12-06

### Added

- `dormant update` upgrades Dormant with the tool that installed it (`uv tool upgrade`, `pipx upgrade` or `pip install --upgrade`), after asking unless `--yes`.

### Changed

- `dormant scan` hides folders smaller than `min_archive_size` from its table and says how many it hid; `--all` lists them. `--json` output still includes every folder.
- `dormant tui` looks nicer: a header, coloured sizes and kinds, zebra rows, a spinner while it scans, and a live summary bar.

### Fixed

- On Windows, `dormant hibernate` no longer skips a project as "in use by a running process" when the only such process is Dormant's own launcher (`python.exe` / `dormant.exe`), `uv`, or the shell it was run from.
- `dormant scan` no longer walks into a `node_modules`, `.venv`, `vendor` or similar folder whose parent isn't a recognised project, where it listed hundreds of packages as projects.
- On Windows, `dormant hibernate` no longer fails on a folder that contains a junction (npm `file:` dependencies, Next.js `.next/dev`). The junction is archived as a link, never followed, and `wake` recreates it as a junction, which needs no Developer Mode.
- On Windows, `dormant wake` and `dormant hibernate` no longer fail with "Access is denied" when antivirus briefly holds a just-extracted or just-written file: the final rename is retried with backoff, and if it still fails the archive is left untouched.

## [0.1.0] - 2026-11-11

### Added

- `dormant scan` lists projects, their reclaimable folders, sizes and last activity, with `--json` output.
- `dormant hibernate` archives dependency and build folders in stale projects into checksum-verified zstd archives, previewing and asking first unless `--yes` is passed.
- `dormant hibernate --purge` deletes dependency folders that have a lockfile and reinstalls them on wake; mostly hard-linked folders (pnpm, uv) are purged by default.
- `dormant wake` restores hibernated folders byte-for-byte, or reinstalls from the lockfile with `--reinstall`.
- `dormant status` shows hibernated projects, archive sizes and total space saved.
- `dormant prune` deletes archives whose project is gone or whose folder was recreated; it never deletes the only copy of hibernated data.
- `dormant tui` is an interactive picker (`pip install 'dormant[tui]'`): select folders with space, confirm, and hibernate them.
- Shell hooks for zsh, bash, fish and PowerShell (`dormant hook <shell>`) that wake a project when you `cd` into it.
- A VS Code extension (in `extensions/vscode/`) that wakes a workspace when it opens.
- Detectors for Node.js, Python, Rust, Maven, Gradle, Flutter, PHP, .NET, CocoaPods and Unity.
- `config.toml` settings: `older_than`, `ignore`, `confirm_restore_above`, `compression_level` and `min_archive_size` (folders under 1 MB are skipped by default, since their archive would not save space).

### Security

- Git runs with the repository's `core.fsmonitor` and signature-verification programs overridden, so a cloned repo's config can't make Dormant run a program.
- The `.dormant/` marker and `.git/info/exclude` are never written through a symlink or junction.

[Unreleased]: https://github.com/Om-anand-0/Dormant/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Om-anand-0/Dormant/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Om-anand-0/Dormant/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Om-anand-0/Dormant/releases/tag/v0.1.0
