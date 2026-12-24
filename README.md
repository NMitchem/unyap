# plainly

Get through the long Markdown files Claude Code writes, without reading every word. In your terminal, with a
key for [Rex](https://www.superlogical.com/rex).

![A progress log as a ring: six plainly named parts inside, their sections around them, every paragraph on the rim, with one sentence about each part and a question to answer below](assets/demo.png)

Markdown viewers make the text prettier. plainly tells you what it says:

- **The whole document as one chart,** in a few parts with everyday names. Bright is worth reading, dark is details.
- **Plain words first.** Click a part to read what it says, with the original below.
- **Answer its questions there,** and they land in your agent's prompt.
- **It remembers what you read,** and shows what is new.

## Install

You need [Claude Code](https://claude.com/claude-code), signed in.

```sh
brew install uv
uv tool install git+https://github.com/NMitchem/plainly
plainly --demo
```

Or tell Claude Code: *Install github.com/NMitchem/plainly and open the last plan you wrote.*

## In Rex

```sh
git clone https://github.com/NMitchem/plainly ~/.config/rex/plugins/plainly
```

```lua
-- ~/.config/rex/init.lua, then run: rex config reload
require("plugins.plainly").setup{ key = "cmd+shift+r" }
```

With [Amber](https://github.com/rawnly/amber): `{ "NMitchem/plainly", opts = { key = "cmd+shift+r" } }`

Press the key beside your agent, or run `plainly PLAN.md`. The document goes to Claude through your own Claude Code;
`--no-claude` sends nothing. A skill for your agent, keys and what is kept: [docs/details.md](docs/details.md).

MIT license.
