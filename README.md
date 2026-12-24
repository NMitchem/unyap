# plainly

Read the long Markdown your coding agent wrote. The point comes first, the rest when you ask for it.

![A progress log opened in plainly: one sentence in large type, a map of the whole document made of small squares, a question with buttons to answer it, what changed since last time, a line of stages, and one sentence for each section](assets/demo.png)

Agents write plans, reports and logs that run to thousands of words, full of names they made up. Other viewers make that text
prettier. plainly helps you take it in:

- **The first screen is the document in a few sentences:** the outcome, what needs you, where it stands, what is worth knowing.
- **You see its size before you read it.** The whole document is drawn as small squares: white is worth reading, amber asks you
  something, blue is new, grey is detail and history. Point at a square to see what it is, and click to go there.
- **Each section is one sentence** until you open it. History and evidence are folded away.
- **You can check every line.** Point at one to see the words it came from, and click to see them in place. A line whose
  evidence isn't in the document is left out, and a number that isn't there is marked.
- **It remembers what you read**, so the second time you see what is new.
- **Made-up names have a dotted line under them.** Point at one for its meaning. Guesses say they are guesses.
- **`e` explains a section** in plain words, above the original.
- **You answer in place.** Click an answer or write a comment, press `s`, and it all lands in your agent's prompt, ready to send.

The summaries are Claude's, and it can still misread a document: evidence that exists isn't proof that a sentence is right.
Open the original before you decide something that matters.

## Install

```sh
brew install uv
uv tool install git+https://github.com/NMitchem/plainly
plainly --demo
```

It needs [Claude Code](https://claude.com/claude-code), signed in, and a terminal that can show pictures. I use it in
[Rex](https://www.superlogical.com/rex). Ghostty, kitty and WezTerm have the same graphics protocol, but I haven't tested them.

## Use

`plainly PLAN.md` opens a document, and `plainly` alone lets you choose: the ones your agent just named, then
the newest in the project, with how long each one is and whether it changed since you read it.

**With a key, in Rex.** Press it in the agent's pane, and your answers go back to that pane:

```sh
git clone https://github.com/NMitchem/plainly ~/.config/rex/plugins/plainly
```

```lua
-- ~/.config/rex/init.lua, then run: rex config reload
require("plugins.plainly").setup{ key = "cmd+shift+r" }
```

**Your agent opens it.** Copy [`skills/plainly`](skills/plainly) into its skills folder (`~/.claude/skills` for Claude Code).
It also teaches the agent to write documents that need less of this.

| | |
| --- | --- |
| Click, or `↑` `↓` and Enter | Open or fold a section |
| `1` `2` `3` | Choose an answer |
| `e` / `c` | Explain a section / comment on it |
| `s` | Send your answers and comments |
| `a` | Open everything |
| Space, `b`, `g`, `G` | Page down, page up, top, bottom |
| `q` | Close |

## What it sends and keeps

The document goes to Claude through your own Claude Code, twice, with no tools, plugins or saved session, and counts towards
your usage. `--no-claude` sends nothing and shows each section's first sentence instead. Of a document over 60,000 words, only
the start of each section is sent, and the page says so.

Answers are kept in `~/.cache/plainly`, so opening a document again is instant. `~/.local/state/plainly` has section titles and
fingerprints of what you read, not the text.

## Something else

[stet](https://github.com/majorgreys/stet) typesets Markdown beautifully in Rex and sends quotes back to your agent. If you want
to read the whole text rather than get through it, use that.

MIT license.
