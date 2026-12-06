# winget

winget installs from an installer artifact (exe, msi, msix or a zip of portable
exes). Dormant is a pure Python package published to PyPI and has no such
artifact, so it cannot be submitted to winget yet. The manifests in this folder
are drafts: every `TODO` must be filled in before submission.

## What is needed

1. Build a standalone Windows executable (PyInstaller `--onefile`, or a
   Nuitka build) that runs `dormant.__main__:main`.
2. Attach `dormant-<version>-windows-x64.zip` (containing `dormant.exe`) to the
   GitHub Release. Never replace it after publishing; the hash must stay stable.
3. Compute its sha256 (`Get-FileHash`) and fill in `Dormant.Dormant.installer.yaml`
   (`InstallerUrl`, `InstallerSha256`). The draft uses `InstallerType: zip` with a
   `portable` nested installer.
4. Validate: `winget validate --manifest packaging\winget`, then test locally with
   `winget install --manifest packaging\winget` (needs
   `winget settings --enable LocalManifestFiles`).
5. Submit: `wingetcreate new <zip-url>` for the first release, then
   `wingetcreate update Dormant.Dormant --version <v> --urls <zip-url> --submit`.
   Both open a PR against microsoft/winget-pkgs.

Also confirm the `PackageIdentifier` (`Dormant.Dormant`) is free in winget-pkgs.
