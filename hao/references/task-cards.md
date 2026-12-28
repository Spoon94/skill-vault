# Unified Task Cards

Task cards are the shared collaboration standard for `hao` and `hao-team` (`hao-team` orchestrates panes and roles on top of `hao`). A user states a goal in one natural-language sentence; the coordinator structures it into five business fields, reuses a matching template when helpful, dispatches one card per executor, and separates delivery, claim, and acceptance.

All runnable examples below use `python3 "$CLAUDE_SKILL_DIR/scripts/hao"` with shell variables (`TARGET`, `SID`, `CHILD_SID`) and synthetic data only.

## 1. From One-Sentence Goal to Five Business Fields

Users never hand-write JSON or system metadata. System-managed attributes (identity, session binding, `shortid`, `card_id`, `task_id`, `root_card_id`, `round`, timeout, linkage, and claim authority) are managed automatically by `hao`.

| Field | Required | Type | Purpose |
|---|---|---|---|
| `objective` | Yes | Non-empty string (<=4000 chars) | Concrete goal to accomplish |
| `deliverables` | No | List of non-empty strings (<=32 items) | Exact outputs expected from the executor |
| `acceptance` | No | List of non-empty strings (<=32 items) | Checkable criteria mapped in order to `A1..An` |
| `scope` | No | Non-empty string (<=4000 chars) | Confirmed materials, boundaries, and baseline |
| `constraints` | No | List of non-empty strings (<=32 items) | Rules affecting permissions, safety, or conclusions |

### Coordinator Authoring and Display Rules

1. **Choose a template or author from scratch**: check `references/task-templates.json` first; only populate fields from confirmed materials and instructions.
2. **Default presentation**: display `objective`, `deliverables`, and `acceptance` by default; expand `scope` on demand; **always keep `constraints` visible** when they affect permissions, read-only rules, publishing limits, or calculation rules.
3. **One card, one executor**: each executor receives an independent card and delivers one reviewable result. When another specialist is needed, the local coordinator extracts only necessary, shareable materials into a separate card.
4. **Block on missing inputs**: if required materials or authorization are missing, report blocked inside the original task rather than guessing inputs or assuming approval.
5. **Template non-inheritance**: templates in `references/task-templates.json` contain field-filling guidance only. Never inherit raw materials, sample figures, prior results, identities, grants, tokens, or card IDs from earlier tasks.

### Seven Scenario Templates (`references/task-templates.json`)

| Template ID | Scenario | Typical Additions | Human Review Gate |
|---|---|---|---|
| `engineering` | Software change or bug fix | Baseline commit, file scope, test requirements | Direct coordinator pass when verified; escalate on API/security/release |
| `sre` | Reliability diagnosis or runbook | Blast radius, operational limits, rollback criteria | Normally required (`hold` + designated reviewer) |
| `payment` | Payment and data reconciliation | Formula, sign convention, unit, sanitized dataset | Allows direct coordinator pass after independent local recomputation |
| `agent` | AI agent workflow or evaluation | Tool permissions, fixture inputs, evaluation rubric | Direct pass on objective rubric; hold on subjective/safety changes |
| `product` | Product specification or breakdown | Personas, in-scope/out-of-scope boundaries, outcomes | Direct pass for internal specs; hold on external commitments |
| `editorial` | Announcement or operations copy | Audience, explicit timezone, contact, voice, no-publish rule | Always required (`hold` + designated reviewer `opinion_ref`) |
| `admin` | Administrative coordination | Source scope, output format, dates, designated reviewer | Required for policy-sensitive or external-facing items |

## 2. Explicit Task Dispatch vs Ordinary Questions

Explicit structured tasks use `python3 "$CLAUDE_SKILL_DIR/scripts/hao" ask "$TARGET" --task --json` (accepting positional JSON text or non-TTY stdin; TTY stdin is rejected without reading).

- **Strict pre-dispatch validation**: `hao` validates one strict JSON object (max 16384 bytes; duplicate keys and `NaN`/`Infinity` rejected). Unknown keys (including `type` and system fields on `--task`), wrong types (for example `constraints` passed as a string instead of a string list), or incompatible options (`--feedback`, `--card`, `-f`, `--card-stdin`, `--thread`, `--intent`, `--ref`, `--as-human`, `--wake`, `--text-only`, non-ordinary `--classification`, `--mode`) exit `2` before any backend call, prompt, task record, or occupancy write. Error output names only the safe field and expected type (`{"ok": false, "exit": 2, "error": "invalid_task", "field": "...", "expected": "..."}`) and never echoes raw input. Root-secret matches exit `11` (`E_SECRET_REF_ONLY`).
- **Consistent card type**: explicit tasks (`--task`, or plain `ask` JSON containing `objective`) produce `type: "task"` with all five business fields across allowed routes. Trust tier controls whether a route is permitted and what content may cross it, not whether an explicit task is silently downgraded to `question`.
- **Ordinary collaboration preserved**: natural-language peer asks without `--task` or an `objective` JSON object keep ordinary `question` / existing collaboration behavior.

## 3. Lifecycle: Delivery, Claim, Acceptance, Occupancy, and Expiry

Delivery, claim, and acceptance are separate steps:

1. **Delivery (`done`)**: marks the round ready. Local delivery releases the seat immediately. For a confirmed cross-machine task, the coordinator checks the original registration on the next dispatch. If the result is ready, the coordinator imports it without claiming it and releases the old seat. The executor can take a new task before the first claim or review. An uncertain delivery requires an explicit check of the original task.
2. **Claim (`wait`)**: the original initiating coordinator claims the result once (a second `wait` returns exit `3`). A claimed `--task` assignment enters `review_state: "pending_review"` while keeping the task record consumed.
3. **Review (`review <shortid> show|hold|accept|rework [--json]`)**:
   - Only the original active `trusted_coordinator` may review. Use the original trust domain and task directory. For a cross-machine assignment, a live private locator also lets the coordinator review from a different task directory in that domain. After the locator expires, use the original directory.
   - `show` is read-only (no stdin, no lock, no write).
   - `hold`, `accept`, and `rework` read one strict non-TTY JSON object from stdin (max 16384 bytes) containing `checks` covering every acceptance item `A1..An` exactly once (`state` in `verified|failed|unverified`, optional safe `evidence_ref` matching `^[A-Za-z0-9_.:-]{1,80}$`, optional `note` <=500 chars), plus optional `reviewer`, `opinion_ref` (safe tokens), and `reason` (<=1000 chars, required for `rework`).
   - **Self-check is not automatic acceptance**: an executor's self-check is input evidence only. If any criterion is `unverified` or lacks `evidence_ref`, `accept` refuses with exit `6` (`review_incomplete`) and leaves `review_state: "pending_review"`.
   - **Designated human reviewer**: `hold` may fix `reviewer` on the review record; changing it later exits `6` (`reviewer_mismatch`). Once `reviewer` is set, `accept` requires matching `reviewer` and a non-empty `opinion_ref` or exits `6` (`review_incomplete`). `opinion_ref` records a manual reviewer reference entered by the coordinator; it is not a system-verified cryptographic signature.
   - **Accept records conclusion only**: `accept` writes `review_state: "accepted"` and `accepted_at` locally (`requires_reply: false`), sends zero prompts, takes zero executor seat occupancy, requires no reply from the executor, and is idempotent by decision digest (`already: true`). **Accepting a single task card records only the review conclusion and never automatically authorizes publishing, merging, deploying, or other external actions.**
   - **Linked rework**: `rework` requires a non-blank `reason` and at least one `failed` or `unverified` check. It dispatches a new `--task` round preserving all five original `task_spec` fields verbatim, highlighting only failed/unverified items via `changes` and `reason`, and linking `root_card_id`, `root_sid`, `parent_sid`, `round`, and `reply_to`. Only the latest round can be accepted or reworked; prior rounds remain immutable.
   - **Legacy `--feedback`**: interactive `ask --feedback` remains available when a follow-up reply is genuinely desired, and should not be used to record pass-only acceptance.
4. **Domain seat occupancy and expiry**:
   - Controlled seat occupancy is enforced across task directories (`HAO_STATE_DIR`) within the same trust domain per `(machine, target_pane)`: switching task directories does not allow duplicate dispatch to the same busy executor (exit `6`), while different executors run in parallel.
   - Expiry uses one shared validity check across `status`, `done`, `wait`, and occupancy: expired tasks leave active execution, reject late `done`/`wait` (exit `11`), and cannot overwrite a newer round's result.

## 4. Walkthrough 1: Synthetic Payment Reconciliation (Direct Pass or Rework Then Accept)

User sentence: *"Reconcile these three synthetic payments, find every discrepancy row, and compute the net difference."*

Payment reconciliation allows **direct coordinator acceptance** once every discrepancy row and the net total are independently recomputed locally (no designated human reviewer is required unless downstream ledger adjustments are needed).

### Step 1: Coordinator Dispatches a Structured Task Card

```bash
TARGET="w2:p12"
python3 "$CLAUDE_SKILL_DIR/scripts/hao" ask "$TARGET" --task --json <<'EOF'
{
  "objective": "Reconcile three synthetic payments and find amount discrepancies",
  "scope": "Pairs are (payable_cents, actual_cents): A(1020,1020), B(390,389), C(810,812)",
  "constraints": [
    "Compute actual minus payable in integer cents",
    "Read-only: do not query live transaction ledgers"
  ],
  "deliverables": [
    "Discrepancy row IDs with signed cent differences and net difference"
  ],
  "acceptance": [
    "Recompute every row with no omissions, extras, or sign errors",
    "Net difference equals the sum of all signed row differences"
  ]
}
EOF
```

### Step 2: Claim Result; Direct Pass vs Rework on Missing Row Detail

Capture `SID` from the `shortid` returned by `ask`. After the executor delivers via `done`, claim once:

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" wait "$TARGET" "$SID" --timeout 120 --json
```

- **Direct pass path**: if the executor already delivered `"B -1 cent, C +2 cents, net +1 cent"`, the coordinator independently recomputes `A=0`, `B=-1`, `C=+2`, `net=+1` and records acceptance directly (same `accept` command as Step 3 below, using `"$SID"`).
- **Partial delivery and rework path**: if the executor delivered only `"Net difference: +1 cent"`, local recomputation verifies `A2` (`0 + (-1) + 2 = +1`), while `A1` fails for missing row IDs and signed differences. The coordinator initiates linked rework (preserving all five original fields and highlighting only `A1`):

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" review "$SID" rework --json <<'EOF'
{
  "checks": [
    {
      "id": "A1",
      "state": "failed",
      "note": "Missing discrepancy row IDs and signed per-row cent differences"
    },
    {
      "id": "A2",
      "state": "verified",
      "evidence_ref": "recalc:net-plus-1c",
      "note": "Net total +1 cent matches 0 + (-1) + 2"
    }
  ],
  "reason": "Supply discrepancy row IDs and signed cent differences for A1"
}
EOF
```

### Step 3: Revised Delivery and Acceptance (Conclusion Only, No Reply)

Capture `CHILD_SID` from the rework response's `new_shortid`. After the executor completes round 2 with `"B -1 cent, C +2 cents, net +1 cent"` and the coordinator claims it:

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" wait "$TARGET" "$CHILD_SID" --timeout 120 --json
python3 "$CLAUDE_SKILL_DIR/scripts/hao" review "$CHILD_SID" accept --json <<'EOF'
{
  "checks": [
    {
      "id": "A1",
      "state": "verified",
      "evidence_ref": "recalc:rows-b-1-c-2",
      "note": "Verified A=0, B=-1, C=+2 with no omissions or sign errors"
    },
    {
      "id": "A2",
      "state": "verified",
      "evidence_ref": "recalc:net-plus-1c",
      "note": "Net difference +1 cent equals -1 + 2"
    }
  ]
}
EOF
```

Acceptance records only the conclusion (`requires_reply: false`), sends zero prompts, and leaves the executor seat free.

## 5. Walkthrough 2: Synthetic Announcement Review (Designated Reviewer Hold and Publish Boundary)

User sentence: *"Draft a synthetic maintenance notice for APAC read-only downtime, hold for the communications reviewer, and do not publish."*

Announcement review requires a **designated human reviewer** (`editorial` template): acceptance must wait until the designated reviewer provides a manual `opinion_ref`.

### Step 1: Dispatch With Explicit Timezone, Scope, Contact, and No-Publish Constraint

```bash
TARGET="w2:p12"
python3 "$CLAUDE_SKILL_DIR/scripts/hao" ask "$TARGET" --task --json <<'EOF'
{
  "objective": "Draft a synthetic maintenance notice for planned read-only downtime",
  "scope": "Audience: synthetic APAC sandbox users; window: 2026-12-30 02:00-02:30 UTC+08:00; contact: ops-desk@example.invalid",
  "constraints": [
    "Draft and review only: do not publish, schedule, or send externally",
    "Must include explicit timezone UTC+08:00, affected scope, and contact point",
    "Hold in pending_review until designated reviewer comms-lead provides manual opinion_ref"
  ],
  "deliverables": [
    "Sanitized notice draft with timezone, audience scope, and contact checklist"
  ],
  "acceptance": [
    "Notice states explicit UTC+08:00 timezone, APAC sandbox scope, and contact ops-desk@example.invalid",
    "Draft contains no publishing action and designated reviewer comms-lead opinion is recorded"
  ]
}
EOF
```

### Step 2: Hold While Designated Reviewer Opinion Is Pending

After claiming `"$SID"` with `wait`, the coordinator verifies `A1` while `A2` still awaits the designated reviewer (`comms-lead`). Calling `accept` without `opinion_ref` or with `A2` still `unverified` exits `6` (`review_incomplete`) and keeps `pending_review`. Record the hold explicitly:

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" review "$SID" hold --json <<'EOF'
{
  "checks": [
    {
      "id": "A1",
      "state": "verified",
      "evidence_ref": "check:tz-scope-contact",
      "note": "UTC+08:00, APAC sandbox scope, and ops-desk@example.invalid verified"
    },
    {
      "id": "A2",
      "state": "unverified",
      "note": "Awaiting manual sign-off from designated reviewer comms-lead"
    }
  ],
  "reviewer": "comms-lead",
  "reason": "Hold pending designated reviewer opinion before acceptance"
}
EOF
```

If `A1` were missing the timezone or contact point, call `review "$SID" rework --json` highlighting only `A1`, then re-check the revised round.

### Step 3: Record Manual Reviewer Opinion and Accept (Still Not Publishing Authorization)

Once `comms-lead` provides manual review confirmation (`opinion_ref` records a manual reference entered by the coordinator and is not a system-verified signature), record acceptance locally:

```bash
python3 "$CLAUDE_SKILL_DIR/scripts/hao" review "$SID" accept --json <<'EOF'
{
  "checks": [
    {
      "id": "A1",
      "state": "verified",
      "evidence_ref": "check:tz-scope-contact"
    },
    {
      "id": "A2",
      "state": "verified",
      "evidence_ref": "review:no-publish-draft",
      "note": "Manual reviewer sign-off received; draft only, not published"
    }
  ],
  "reviewer": "comms-lead",
  "opinion_ref": "comms-signoff-2026-12-30"
}
EOF
```

`review_state` becomes `accepted` (`requires_reply: false`), recording the conclusion only. Publishing or sending the notice still requires a separate human-authorized action outside this task card.

## 6. Cross-Machine Roles and Protected-Content Constraints

The following normative constraints govern cross-machine and sensitive task cards (integration details for cross-machine transport and non-echo protected paths are maintained in `references/remote.md` and `references/boundary.md` as each capability is integrated):

- **Strict local/remote role split**: in cross-machine controlled collaboration, the local high-trust coordinator is the sole dispatcher, result claimer, verifier, and rework initiator. The remote executor only executes and delivers the original task; it must not dispatch, forward, open reverse connections, or accept its own delivery.
- **Herdr-only transport**: cross-machine task communication uses Herdr only; `hao` never invokes SSH or SCP directly and never builds an unauthorized side channel. Existing installations do not auto-enable new trust domains and do not ship automated credential or pairing setup scripts.
- **Shareable sanitized outputs only**: raw sensitive code, data, and full logs remain inside the isolated environment. Only allowed sanitized conclusions, scope notes, verification evidence, and unverified items may cross the boundary. Synthetic examples verify rules on sample inputs only and do not by themselves prove live data has been verified.
- **Protected-body isolation**: protected bodies must never enter either side's terminal scrollback, command-line arguments or echo, transport frames, or shared logs. Encoding (such as base64) does not provide confidentiality. When non-echo isolation cannot be guaranteed, delivery must stop with an explicit refusal and must never mark the result claimed; protected cross-machine result delivery over terminal scrollback is unsupported.
- **Verification honesty**: simulated cross-machine paths are `stub-verified only`; real two-machine acceptance requires separate testing on physical machines with synthetic data.
