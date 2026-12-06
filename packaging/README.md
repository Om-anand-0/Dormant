# Packaging drafts

Nothing here is published. Each channel needs a one-time setup by the maintainer,
then a bump on every release.

## Homebrew (`homebrew/dormant.rb`)

Setup: create the repo `Om-anand-0/homebrew-dormant`, copy the formula to
`Formula/dormant.rb`, push.

Test before publishing (macOS or Linux with brew):

```sh
brew install --build-from-source ./Formula/dormant.rb
brew test dormant
brew audit --strict --new dormant
```

Users then run `brew install Om-anand-0/dormant/dormant`.

Bump: update the main `url`/`sha256` (PyPI sdist), then run
`brew update-python-resources dormant` to refresh the `resource` blocks (the
closure matches `uv.lock` minus Windows-only `colorama`). `pydantic-core`
(via typer) builds from source, hence `depends_on "rust" => :build`.

## Scoop (`scoop/dormant.json`)

The manifest creates a venv in the app dir and pip-installs `dormant==$version`
from PyPI, so there is no url/hash to maintain.

Setup: create a bucket repo (for example `Om-anand-0/scoop-dormant`) and put the
file at `bucket/dormant.json`.

Test: `scoop install .\dormant.json`, then `dormant --version`.

Users: `scoop bucket add dormant https://github.com/Om-anand-0/scoop-dormant`
then `scoop install dormant`.

Bump: automatic via `checkver`/`autoupdate` (the bucket's Excavator workflow),
or edit `version` by hand.

## winget (`winget/`)

Blocked on a standalone installer artifact; see `winget/README.md`.
