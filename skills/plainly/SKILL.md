---
name: plainly
description: Write long Markdown so a person can take it in, and open it for them. Use whenever you write or finish a plan, spec, report, review, progress log or any Markdown file over about 400 words that the user is meant to read, or when the user asks what a document says. Opening it needs Rex.
---

# Documents people can take in

The person reading did not follow the work. They have a minute, and they want to know what happened and whether you need them.

## Write it so
1. **Put the point first.** Start with at most 5 lines: the outcome, the biggest caveat, and what you need from them. If nothing is needed, say so.
2. **Give every decision its own heading** that is a question, with 2 or 3 short answers and the one you recommend. Never bury one in a paragraph.
3. **Make headings say something.** "Imports are 5 times faster" beats "Performance".
4. **Use plain words.** Explain a name you made up the first time, or don't use it. Leave out commit hashes, task numbers and test names unless they need them.
5. **Keep paragraphs under 60 words.** One idea in each.
6. **Say what wasn't checked** as plainly as what was.
7. **Put history and evidence last**, or in another file.

## Open it for them
`plainly open FILE.md` shows it in a pane beside yours, as a small page colored by its parts, which they can click through, with the point and the open questions. It returns at once. Their answers arrive in your prompt when they send them, so don't wait or poll. Open a document once, when it is ready to be read.

`plainly --text FILE.md` prints the same first screen for you: the point, the questions and the parts. Use it to check a document before you hand it over: if the point or the questions are wrong there, the document is unclear.
