"""An invented document, with the answers Claude would give, for trying the reader and for the tests."""
from .doc import Document

TEXT = """# Import service rewrite: progress ledger (branch import-v2)

## Status at 4f1c2aa
Dual-write is on in staging since T7 (d81e0b3). The backfill has replayed 2,140,000 of 2,600,000 rows; `reconcile --strict` reports 0 mismatches for tenants 1 to 40 and 312 for tenant 41, all of them the known tz-shift class (see R-12). The shim still answers v1 reads. **The load test has not been run against the new index.** The p95 below is from staging traffic only.

## What changed since the plan
- **The queue is gone.** Imports are claimed straight from the table with `FOR UPDATE SKIP LOCKED`, so there is one thing fewer to run. Workers poll every 2 s.
- **Retries are per file, not per row.** A file that fails 5 times is parked and shows up in the dead-letter view, with the first bad line quoted.
- **Tenant 41 is excluded** from the cutover list until R-12 is closed.

## OPEN: old exports
Exports made before March carry no timezone. We can assume UTC, which is right for about 94% of them, or hold them back and ask each customer. The backfill skips them today. Needs a decision before T9, because the cutover makes the skipped files invisible to users.

## Numbers
| what | v1 | v2 |
|---|---|---|
| p95 import, 10 MB file | 48 s | 9 s |
| workers | 12 | 4 |
| failed imports a day | about 30 | 2 |

## T9 cutover plan
1. Freeze v1 writes for ten minutes, late on a weekday evening.
2. Drain the claim table and run `reconcile --strict` once more.
3. Flip `IMPORT_READS=v2` for tenants 1 to 40, then for the rest.
4. Keep dual-write for 14 days so that going back is one flag. The rollback drops nothing, but files imported in the meantime have to be reconciled by hand.

## R-12: tz-shift
The v1 parser read naive timestamps in the worker's local time, which was Pacific until the move to the new region, so rows imported before the move are 7 or 8 hours off depending on daylight saving. v2 parses the same file correctly and strict reconcile flags the difference. The fix is a one-off correction keyed on the import date. It is written (`fix_tz.py`) and has been tried on a copy of tenant 41 only.

## Round 3 review notes
The reviewer asked for the lease timeout to be longer than the longest import seen (31 s); it is now 120 s. A second reader of the dead-letter view was added to the test. Nits taken.

## Round 2 review notes
Renamed `ingest_v2` to `imports`. The migration is now split in two so that the index builds concurrently.

## Test log
`pytest tests/imports`: 214 passed in 38 s at 4f1c2aa. `tests/e2e/test_cutover.py`: 11 passed, 1 skipped (needs the staging key).
"""

FIRST = {
    "point": "The new importer is about five times faster and nearly ready to switch on. It hasn't had a load test, and one customer's old dates are still wrong.",
    "needs_you": [{
        "question": "What should happen to old exports that don't say their time zone?",
        "why": "They are skipped today, and after the switch customers won't see them at all.",
        "options": ["Assume UTC (right for about 94%)", "Hold them and ask customers"],
        "quote": "We can assume UTC, which is right for about 94% of them, or hold them back and ask each customer."}]}

IDEAS = {"ideas": [
    {"name": "Where it stands", "say": "Most old data is copied and clean, but nobody has tested it under load.", "sections": [0, 1]},
    {"name": "What gets better", "say": "Imports take 9 seconds instead of 48, with fewer parts that can break.", "sections": [2, 4]},
    {"name": "Still undecided", "say": "Old exports without a time zone need a decision before the switch.", "sections": [3]},
    {"name": "Switching over", "say": "Ten minutes without imports one evening, and two weeks to change your mind.", "sections": [5]},
    {"name": "The date bug", "say": "One customer's older rows are hours off. The fix is written, barely tried.", "sections": [6]},
    {"name": "History and tests", "say": "Review notes and test runs, kept for later.", "sections": [7, 8, 9]}]}

SECTIONS = {
    "sections": [
        {"id": 1, "name": "How far the copy is", "gist": "Most old data is copied and checks clean, except for one customer. Speed under load is untested.", "weight": "key"},
        {"id": 2, "name": "Fewer moving parts", "gist": "There is no queue any more, and a bad file is set aside instead of retried row by row.", "weight": "key"},
        {"id": 3, "name": "Old exports", "gist": "Someone has to decide what to do with old exports that have no time zone.", "weight": "key"},
        {"id": 4, "name": "Speed", "gist": "A 10 MB file takes 9 seconds instead of 48, with a third of the workers.", "weight": "key"},
        {"id": 5, "name": "The switch", "gist": "The switch pauses imports for ten minutes one evening, and can be undone for 14 days.", "weight": "key"},
        {"id": 6, "name": "Dates that are hours off", "gist": "One customer's older rows are 7 or 8 hours off. A correction is written but barely tried.", "weight": "detail"},
        {"id": 7, "name": "Third review", "gist": "Imports now get 120 seconds before another worker may take them.", "weight": "record"},
        {"id": 8, "name": "Second review", "gist": "Names were tidied, and the index now builds without blocking.", "weight": "record"},
        {"id": 9, "name": "Test runs", "gist": "All 214 import tests pass. One switch-over test was skipped.", "weight": "record"}],
    "terms": [
        {"term": "Dual-write", "meaning": "Saving every import to the old and the new system at once.", "source": "general"},
        {"term": "backfill", "meaning": "Copying the old data into the new system.", "source": "general"},
        {"term": "shim", "meaning": "The small layer that lets old readers keep working.", "source": "guess"},
        {"term": "R-12", "meaning": "The time zone bug that shifts one customer's old rows by 7 or 8 hours.", "source": "document"},
        {"term": "cutover", "meaning": "The moment customers move from the old importer to the new one.", "source": "general"},
        {"term": "dead-letter view", "meaning": "The list of files that failed too often and were set aside.", "source": "document"}]}

SWITCH = """For ten minutes one evening, nobody can import. After that, everyone reads from the new system, and you can go back for two weeks.

- First 40 customers, then the rest
- Going back is one setting, and nothing is deleted
- Files imported in between have to be matched up **by hand**

It doesn't say who decides to go back."""


def answers():
    from . import brief
    doc = document()
    gist = {s["id"]: s["gist"] for s in SECTIONS["sections"]}
    return lambda job, value: brief.check_first(doc, FIRST) if job == "first" else brief.check_ideas(doc, IDEAS) if job == "ideas" else \
        brief.check_sections(doc, SECTIONS) if job == "sections" else SWITCH if value == 5 else gist.get(value, "")


def document():
    return Document(TEXT, "import-v2.md")


def seen():
    """As if it had been read two days ago, before the numbers and the open question were in it."""
    from .history import Seen, snapshot
    old = TEXT.replace(TEXT[TEXT.index("## OPEN"):TEXT.index("## Numbers")], "").replace("| failed imports a day | about 30 | 2 |\n", "")
    return Seen(dict(snapshot(Document(old)), time=0), now=2 * 86400)
