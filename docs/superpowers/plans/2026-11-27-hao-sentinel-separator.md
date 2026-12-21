# hao sentinel: tolerate token corruption of a "hyphen inserted between the two halves"

> Division: the tech lead designs and verifies; the developer implements. The feature branch (based on main 8303415, PR #12 merged). User has agreed to change the matcher.

## Background (live test 2026-11-27)

In a text-only task, pi printed the completion signal as:

```
HAO_DONE hao-6d913218-c808bdde
```

There is one extra hyphen between the token's two halves (8 hex digits each). `SENTINEL_RE` only accepts consecutive hex digits, so this line is not a sentinel; the waiter gets no completion evidence and waits until timeout (`timeout after 60s; agent_status=done`). The same scenario passed 3/3 on rerun, an occasional model quirk; 1 occurrence in about 80+ text-channel completions.

The impact is greatest in text-only mode: the prompt contains no `hao done` command, so the sentinel is the only completion channel, with a default timeout of 30 minutes.

The protocol docs already listed "repeated segment / dropped prefix / inserted separator" as the three observed typo shapes, but the matcher tolerated only the first two.

## Design principle

**Do not loosen identity verification at all.** The token is hex and cannot contain a hyphen, so "exactly one hyphen between the two halves" can be removed unambiguously; after removal, run the **existing** `SENTINEL_RE` and `_token_matches`, and accept only if the joined halves exactly match the known token. Evidence strength equals a complete token; no false positives introduced.

Tolerate only this shape (a hyphen with 8 digits on each side). Spaces, underscores, various dashes, `..`, multiple segments — all untouched, keeping "prefer a miss over a false positive".

## Changes (`hao/scripts/waiting.py`)

**Unchanged**: `SENTINEL_RE`, `_token_matches`, `_join_wrapped_sentinels`, `_confirm_sentinel`, `_PREFIX_LINE_RE`, `_HEX_CONT_RE`.

**Added** (right after `SENTINEL_RE`):

```python
# Fast-path pattern handed to `pane wait-output` (Rust regex on the herdr
# side: no lookaround, no backreferences). A superset of SENTINEL_RE that
# also matches the token's two 8-hex halves joined by a hyphen; the client
# removes that hyphen and matches with SENTINEL_RE again.
SENTINEL_RE_WIDE = re.compile(
    rf"^\s*(?:[{_PREFIX_CHARS}]|\d+\.|\|)*\s*HAO_DONE:?\s+"
    rf"((?:hao-)?[0-9a-f]{{8}}-[0-9a-f]{{8}}|(?:hao-)?[0-9a-f]{{12,32}})"
    rf"[{_TAIL_CHARS}]*$")

# A peer once printed the two halves joined by a hyphen
# ("HAO_DONE hao-6d913218-c808bdde"). Hex never contains a hyphen, so
# removing it is unambiguous and the existing identity checks then apply
# unchanged: both halves must equal the known token's. Any other separator
# (space, underscore, dash variants, several parts) is left alone.
_SPLIT_TOKEN_RE = re.compile(
    rf"^(\s*(?:[{_PREFIX_CHARS}]|\d+\.|\|)*\s*HAO_DONE:?\s+(?:hao-)?[0-9a-f]{{8}})"
    rf"-([0-9a-f]{{8}})([{_TAIL_CHARS}]*)$")


def _rejoin_split_token(line):
    """Drop a hyphen joining the token's two 8-hex halves; other lines unchanged."""
    return _SPLIT_TOKEN_RE.sub(r"\1\2\3", line, count=1)
```

**Add one normalization step at each of four match points** (first `_rejoin_split_token`, then the original `SENTINEL_RE`):

1. `_sentinel_check`: `pane wait-output --regex` uses `SENTINEL_RE_WIDE.pattern`; after getting `matched_line`, normalize first, then `SENTINEL_RE.search`. The return value is still the **original line** (what the peer actually printed, as evidence).
2. `_sentinel_scan_tail`: in the loop `SENTINEL_RE.match(_rejoin_split_token(line))`; `last` still records the original line.
3. `_tail_from_pane_text`: both loops (the one after joining wrapped lines and the fallback over raw lines) normalize first. This prevents the sentinel line from leaking into `tail` when extracting the reply.
4. These cover all match points (lifecycle mode also goes through `_sentinel_check` and `_sentinel_scan_tail`).

Behavior notes:
- Another task's "hyphen sentinel" hits in the fast path → after normalization `_token_matches` fails → `stale=True`, taking the existing same-round rescan (W2).
- With ledger degradation when the full token is unavailable: 16-digit sentinels (including normalized ones) still do not match (existing rule: "when full token unavailable, anything of 13+ hex does not match").

## Verification already done for the design (the tech lead)

- Prototyped in-process with the code below: hyphen form (with various prefix/suffix decorations) is accepted; spaces, underscores, `–`, `—`, `..`, `--`, three segments, 7- or 9-digit halves all rejected; identity checks (wrong second half, wrong first half, belongs to another task) unchanged; wide mode and `SENTINEL_RE` agree on 14 samples, the only extra match is the hyphen form; wide mode has no lookaround or backreferences; under ledger degradation 16-digit sentinels (including normalized) still do not match.
- Verified server-side on real herdr: `pane wait-output --regex <wide pattern>` matches `HAO_DONE hao-5e1f0a2b-3c4d9a7b` (old pattern skips it), and still matches the normal form.

## Tests (new module `tests/hao/test_sentinel_separator.py`, offline guard, all stubs)

Tokens are always concatenated at runtime: `SID = "5e1f0a2b3c4d"`, `TOKEN = "hao-" + SID + "9a7b"` (halves `5e1f0a2b` / `3c4d9a7b`).

1. **`_rejoin_split_token` changes only this one shape**: `hao-A-B`, `A-B` without prefix, decorated forms (starting with `⏺ `, `│ `, `❯ `; ending with `│`, ` ┃`, `…`) → all become contiguous. These stay unchanged: spaces, underscores, `–`, `—`, `..`, `--`, `A-B-C`, 7- or 9-digit halves, non-8-digit after hyphen.
2. **Identity verification unchanged** (`_sentinel_scan_tail`, stub `pane read` returns screen text):
   - current task's two halves joined by hyphen on screen → returns that original line;
   - second half off by one digit → `None`;
   - halves belong to another task → `None`;
   - same two halves separated by a space → `None`.
3. **Fast path** (`_sentinel_check`, stub `pane wait-output`'s `matched_line`): current task's hyphen sentinel → `(original line, None, False)`; another task's → `(None, None, True)` (stale); and assert that what was passed to wait-output is `SENTINEL_RE_WIDE.pattern`.
4. **End-to-end** (`cmd_wait`, stub herdr: `agent get` → done, `pane wait-output` → current task's hyphen sentinel, `pane read` → `"answer\nHAO_DONE hao-A-B"`): returns `status == "done"`, `matched_line` is the **original** hyphen line, `tail == "answer"` (sentinel line not mixed into the reply).
5. **Ledger degradation**: with only shortid and no full token, the hyphen-form 16-digit sentinel is not accepted.
6. **Wide mode is a strict superset**: for a set of sample lines (all shapes accepted by the old mode: with/without `hao-`, 12–32 digits, various prefix/suffix decorations; and those that should not match: `… printed: HAO_DONE …` appearing mid-line, token without `HAO_DONE`, space/underscore separated), assert `SENTINEL_RE_WIDE` and `SENTINEL_RE` agree; the only extra match is the hyphen shape. Also assert `SENTINEL_RE_WIDE.pattern` has no lookaround or backreferences (`(?=`, `(?<=`, `(?!=`, `\1`), because the herdr side is Rust regex.

Acceptance: pass in both normal and herdr-unreachable modes; integration smoke test passes; **mutation self-check**: run this new module against the unfixed code, items 2–4 must fail.

## Live verification (the tech lead)

Add a **model-independent** deterministic scenario `sentinel_split_by_hyphen_is_accepted` (`tests/hao/live/run_live.py`) to the live suite:

- Add a helper to the suite's `Ctx` that creates only a tab and starts no agent (split a `kind=None` branch out of `new_instance`), yielding a shell pane.
- Seed a running record in the suite's own `HAO_STATE_DIR` (load `hao/scripts/ledger.py` in-process, `Ledger().write_running(sid, token=…, target=<pane>, prompt="probe")`).
- In the background start `hao wait <pane> --token <token> --no-agent --timeout 15 --json`; 2 seconds later `herdr pane run <pane> "printf 'answer\nHAO_DONE hao-5e1f0a2b-3c4d9a7b\n'"`.
- Assert: the wait returns **within 8 seconds** after printf (showing it was recognized by fast-path `pane wait-output --regex SENTINEL_RE_WIDE`, not a 30-second-later large-window rescan), rc 0, `status == "done"`, `matched_line` contains `hao-5e1f0a2b-3c4d9a7b` (original line), `tail == "answer"`.
- Negative case: seed another record, print `HAO_DONE hao-5e1f0a2b-3c4dffff` (wrong second half) → wait with `--timeout 8` returns rc 4.

This scenario also verifies that the herdr server accepts `SENTINEL_RE_WIDE.pattern` (Rust regex), which stub tests cannot verify.

After passing, run the full live suite once (require 44 PASS / 0 FAIL / 1 SKIP, including the new scenario), then open the PR and **do not merge**.

## Docs

In `hao/references/protocol.md`, add to the "matcher" item: accept a hyphen between the two halves only when each side is 8 digits and the joined token exactly matches a known token (fast path uses `SENTINEL_RE_WIDE`, removing that hyphen before matching); other separators not tolerated. After "observed typo shapes: repeated segment / dropped prefix / inserted separator" under "peer completion report", note that all three are now tolerated.

## Constraints

- Except the additions and four normalizations listed above, do not change any wait-kernel or matcher logic; do not change brief wording.
- Self-contained; entry remains `python3 scripts/hao`; zero external dependencies.
- Tests do not start real agents or send keystrokes (the tech lead runs live scenarios); `pkill -f` / `killall` forbidden; hao stays inside the skill directory.
