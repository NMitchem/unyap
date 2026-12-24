# unyap

Claude yaps. Get through the long Markdown files it writes without reading every word. In your terminal, with a key for
[Rex](https://www.superlogical.com/rex).

![An invented progress log drawn as a small page: every word is a tiny bar in the color of its part, old notes are faded, and a mark in the margin shows where a question waits. Beside it, one sentence about each part](assets/demo.gif)

Markdown viewers make the text prettier. unyap tells you what it says:

- **The whole document as one small page,** colored by what each part is about. Bright is worth reading, faded is history.
- **Plain words first.** Click a part to read what it says, with the original below.
- **Answer its questions there,** and they land in your agent's prompt.
- **It remembers what you read,** and shows what is new.

## Install

You need [Claude Code](https://claude.com/claude-code), signed in.

```sh
brew install nmitchem/tap/unyap
unyap --demo
```

Or with [uv](https://docs.astral.sh/uv), much quicker on an Intel Mac: `uv tool install git+https://github.com/NMitchem/unyap`

Or tell Claude Code: *Install github.com/NMitchem/unyap and open the last plan you wrote.*

## In Rex

```sh
git clone https://github.com/NMitchem/unyap ~/.config/rex/plugins/unyap
```

```lua
-- ~/.config/rex/init.lua, then run: rex config reload
require("plugins.unyap").setup{ key = "cmd+shift+r" }
```

With [Amber](https://github.com/rawnly/amber): `{ "NMitchem/unyap", opts = { key = "cmd+shift+r" } }`

Press the key beside your agent, or run `unyap PLAN.md`. The document goes to Claude through your own Claude Code;
`--no-claude` sends nothing. A skill for your agent, keys and what is kept: [docs/details.md](docs/details.md).

MIT license.
