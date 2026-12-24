# plainly

Walk through the long Markdown your coding agent wrote, instead of scrolling it. A tool for
[Rex](https://www.superlogical.com/rex).

![A progress log as a ring: six plainly named parts inside, their sections around them, every paragraph on the rim, with one sentence about each part and a question to answer below](assets/demo.png)

Claude sorts the document into a few parts with everyday names. Bright is worth reading, dark is details and history. Click to
go in, down to a page that says it in plain words above the original. Answer its questions there, and they land in your
agent's prompt.

## Install

You need [Claude Code](https://claude.com/claude-code), signed in.

```sh
brew install uv
uv tool install git+https://github.com/NMitchem/plainly
plainly --demo
```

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
