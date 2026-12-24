# plainly: the details

Walk through the long Markdown your coding agent wrote, instead of scrolling it.

![An invented progress log drawn as a small page: every word is a tiny bar in the color of its part, old notes are faded, and a mark in the margin shows where a question waits. Beside it, one sentence about each part](../assets/demo.png)

Agents write plans, reports and logs that run to thousands of words, full of names they made up. Other viewers make that text
prettier. plainly shows you the whole of it first, and lets you go into what matters:

- **The small page is the document.** Every word is a tiny bar, in reading order. Claude sorts the sections into a few parts with
  everyday names, and each part has a color. Bright is worth reading, faded is details and history. A mark in the margin shows
  where a question waits for you, or what is new.
- **Point** at a line to see what it says. **Click** to go in. **Esc** brings you back.
- **A section opens as a page:** what it says in plain words, what its made-up names mean, then the document's own words. The
  small page stays at the side as a map.
- **You answer in place.** Questions the document leaves to you are asked one at a time, with buttons. You can also say
  something about a section. It all lands in your agent's prompt, ready to send.
- **It remembers what you read**, so the second time you see what is new.
- **You don't wait for it.** The page is there at once, colored by the document's own headings, and Claude's parts replace them.

The summaries are Claude's, and it can still misread a document. A question whose evidence isn't
in the document is left out, and a number that isn't there is marked, but read the original before you decide something that matters.

## Install

```sh
brew install uv
uv tool install git+https://github.com/NMitchem/plainly
plainly --demo
```

It needs [Claude Code](https://claude.com/claude-code), signed in, and it's built for [Rex](https://www.superlogical.com/rex). The page is
sharpest in a terminal that can show pictures. Elsewhere it is drawn with colored blocks.

## Use

`plainly PLAN.md` opens a document, and `plainly` alone lets you choose: the ones your agent just named, then
the newest in the project, as small pages side by side.

**With a key, in Rex.** Press it in the agent's pane, and your answers go back to that pane:

```sh
git clone https://github.com/NMitchem/plainly ~/.config/rex/plugins/plainly
```

```lua
-- ~/.config/rex/init.lua, then run: rex config reload
require("plugins.plainly").setup{ key = "cmd+shift+r" }
```

**Your agent opens it.** Copy [`skills/plainly`](../skills/plainly) into its skills folder (`~/.claude/skills` for Claude Code).
It also teaches the agent to write documents that need less of this.

| | |
| --- | --- |
| Point, or `↑` `↓` | See what a line or a part says |
| Click, or Enter | Go in |
| Esc, or the line with ‹ | Go back |
| Wheel, `←` `→` on a page | Read on, previous and next section |
| `1` `2` `3` | Choose an answer |
| `s` | Send your answers |
| `q` | Close |

## What it sends and keeps

The document goes to Claude through your own Claude Code, with no tools, plugins or saved session, and counts
towards your usage. It is asked for the point, the parts, and a sentence for each section (in batches of 24), then once for each
page you open. `--no-claude` sends nothing and shows the document's own headings and words. Of a document over 60,000 words, only
the start of each section is sent, and the page says so.

Answers are kept in `~/.cache/plainly`, so opening a document again is instant. `~/.local/state/plainly` has section titles and
fingerprints of what you read, not the text.

## Something else

[stet](https://github.com/majorgreys/stet) typesets Markdown beautifully in Rex and sends quotes back to your agent. If you want
to read the whole text rather than get through it, use that.

MIT license.
