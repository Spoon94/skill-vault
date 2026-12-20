# herdr-agent-ops design draft v32

> Awaiting forge re-review → user authorization · 2026-11-22 · branch docs/herdr-agent-team-design
> v32: close the two P3 items from round-31 — remove the "seq+final decides completion" wording left in §8 intro and §8.2 lifecycle, unifying that seq+final is only the activity gate/activity evidence and completion confirmation is always sentinel/ledger done; change "best-effort reduce irrelevant-event false wakeup frequency" to best-effort wording (the activity gate may be advanced by irrelevant events and wake up falsely, but completion confirmation always requires this task's sentinel/ledger done, so it only wastes polling and never falsely completes).

## 1. Background
herdr multi-agent: missing task-level wait, non-persistent names, hard naming.

## 2. Naming and invocation
skill herdr-agent-ops; CLI hao; label prefix hao-. Invoke ${CLAUDE_SKILL_DIR}/scripts/hao or PATH; remote without python3/hao degrades to manual printing. doctor checks python3≥3.9/herdr/HERDR_ENV/machine/resume/XDG default. --json + human-readable; --progress/logs on stderr; **hao done exception: sentinel is last stdout line, JSON on stderr (written into protocol.md schema)**. Short aliases unambiguous: n=name r=restore a=ask w=wait d=done l=list s=suggest c=clear st=status sy=say rs=result; doctor/cancel/abort have no alias. **wait flags: --accept-unknown (accept unknown after stability window), --no-agent (skip status gate for agent-less pane), --mode sentinel|lifecycle|file; done flags: --final (write done only when agent idle/done, otherwise warning). All in help/error codes.**

## 3. Key decisions
- Name mapping has zero registry: hao- label is the sole name carrier (session.json stores label; agent_name/resume best-effort, not a contract).
- Task coordination uses a cleanable temporary ledger (not a name registry): $XDG_STATE_HOME/hao/tasks/<shortid>.json, default ~/.local/state/hao/tasks (must implement when XDG unset), directory 0700 files 0600, absolute path+realpath. Fields: token/shortid(12hex,deduped before creation)/target/machine/caller/mode/status/created/**updated**/result_path/**summary**/submit_state/submit_seq/wait_consumed/result_consumed. waiter_pid is display-only, not killed, **not used for liveness judgment (liveness uses updated heartbeat)**. **per-shortid lock: lock record {owner_pid, fencing_token, acquired_at}; **fencing_token persists in the ledger record (releasing lock clears owner_pid/acquired_at but keeps token; not deleted/reset on release)**; acquire uses **CAS monotonically increasing** token; lock timeout 5s + lease TTL; stale-lock breaking requires **PID liveness check + fencing/owner check** (PID dead, or lease expired→new owner CAS increments token and rejects old token; threshold > max critical section to avoid breaking a live slow holder; **PID reuse also rejects old token because token increases, preventing permanent stuck locks**); writes carry fencing token, non-current owner/old token rejected (prevents concurrent overwrite); lock contention/stale lock are transient→retry inside lock; heartbeat/done write repeated failure (unwritable/lock timeout)→retry next round+warning; when ledger stays unwritable, doctor conservatively skips orphan cleanup (avoid misjudging active wait) and warns**. **Concurrency atomicity: all ledger writes run under per-shortid lock with fresh read-modify-write field-level merge** — heartbeat merges only updated; done/cancel merge status+relevant fields; **never rewrite whole file from stale snapshot** (prevents racing with hao done/cancel/other waiter and overwriting terminal state); physical write temp+rename. **Ledger is best-effort coordination cache; pane sentinel evidence is completion ground truth; status enum is always running|done|cancelled (no pending_done)**. done write and heartbeat use **the same per-shortid lock atomic field merge** ("no independent failure mode"=done has no failure path distinct from heartbeat; lock contention/stale lock/disk permissions are shared failure causes, retried uniformly, persistent failure triggers the same degradation); ledger wholly unwritable or lock times out persistently→**graceful degradation**: wait/hao done confirms completion from pane evidence (regex+agent idle/done+stable window) and returns success+warning "ledger unavailable"; status/wait via target resolution can derive from pane+warning; **result when ledger unreadable needs --target/--pane or --file to derive from pane (no shortid→target/result_path mapping), else exit3+warning** (result_path/summary may be missing; summary from hao done --summary is best-effort preserved with pane tail); cancel/wake depend on ledger, if unavailable warn+caller degrades to host scheduler/poll. **After ledger becomes writable again, doctor reconciles running-but-completed (reuse last match+agent idle/done+stable window to prevent early reference), reconciliation precedes orphan/TTL cleanup**; TTL/doctor apply only to ledger records, and do not clear unreconciled records independently of doctor.
- **Unified terminal-state model**: ledger records status∈{running,done,cancelled}. **Any wait success (sentinel/lifecycle/file, hao or no-hao) writes status=done**: sentinel/lifecycle record matched_line/tail, file records result_path, hao done also records summary; set updated, wait_consumed. **no-hao tasks also have a terminal state** (no leftover running). cancel only affects running/unknown→cancelled; done is no-op exit6; cancelled is idempotent no-op. **Terminal records (done/cancelled) retained until TTL** (default 24h, judged by updated), fields token/shortid/status/updated/wait_consumed/result_consumed/optional summary/result_path/matched_line (same <shortid>.json reduced fields, schema in protocol.md); **repeated wait/cancel/abort reads terminal record** (wait returns status+existing summary/result_path/matched_line, cancel/abort on done exit6, on cancelled no-op); **active waiter definition = hao wait short loop refreshes updated each round (heartbeat); running liveness judged by updated freshness, not waiter_pid (avoid PID reuse/staleness). TTL/doctor clears terminal/stale and orphan running (updated beyond TTL without heartbeat, e.g. async ask with no waiter + peer no hao); active running (fresh updated = waiter heartbeat) not cleared** — long tasks with active waiter refresh updated so not cleared; after TTL delete, wait/result/cancel exit3. result reads done result_path; without result_path (sentinel/lifecycle no-hao) or already deleted exit3. Write failure degradation: ask still sends but disables wake/cancel and warns (--strict-ledger errors). token written to disk (not secret, honest).
- Naming ^[a-z]{4,6}$ unique per-machine; one codename one agent; scope only label annotation. Wait defaults sentinel, canonical = final assistant message prints sentinel. Long wait ask async + wake; termination cancel/abort. Restore only at skill entry, no hook installed. Cross-machine: no local profile, stub only.

## 4. Directory
herdr-agent-ops/{SKILL.md,scripts/hao,references/{names,protocol,restore}.md,tests/{test_hao,test_names}.py+integration/}. Customization only --custom (validated).

## 5. Target resolution
hao-→label; w<N>:p<M>→pane id (compat w:t:p normalization); else→live name. Unique pane; zero matches exit3, multiple exit6 needs --pick. Target machine resolution; ask echoes stable target. Pane id may contain letters; after move use new id/label.

## 6. Naming model
name ^[a-z]{4,6}$ unique per-machine; label ^hao-([a-z]{4,6})(?:-([a-z0-9][a-z0-9-]{0,11}))?$, scope 1–12 lowercase/digit/hyphen, label≤23. One codename one agent; name precheck across entire machine: all live names + all workspace label roles + stale, conflict exit6. name required (non-TTY), --suggest auto-picks one and prints it. shell-only sets label only; non-hao- needs --force. Label first then name; rename failure leaves label for restore. clear label first then name; do not touch non-hao- (unless --force); doctor hints leftover names.

## 7. restore
Rules: session.json stores label+agent_name; resume=true restores supported agent; label decouples slot. Fallback: exited/replaced/unsupported/resume=false/failure.
1. scope only decides which labels to restore (default current workspace, --workspace/--all). 2. name occupancy scanned across entire machine; same name in different workspaces exit6. 3. pre-flight detects conflict/occupancy/startup pending/stale/invalid. 4. Do not auto-pick winner: multiple panes with same role all ambiguous exit6+candidates; --pick restores only chosen one. 5. Default adopt: non-empty name unequal to label changes role; --no-adopt only fills unnamed; --dry-run; non-hao- needs --force. 6. Idempotent + partial failure report; startup pending wait/retry/report. doctor lists stale/invalid/dup+resume; clear before repurpose; restart tests isolate named session. list/doctor default current workspace (--all expands), output explicit machine/workspace/tab/pane/cwd/agent, name uniqueness per-machine annotated to avoid misleading.

## 8. Wait protocol

**Wait architecture (user-specified herdr agent wait backstop)**: sentinel is only one implementation of task-level signal; long waits must use `herdr agent wait` (server-side lifecycle wait with `--until idle/done`) as the efficient backstop — ledger done/sentinel handle "task completion confirmation", `agent wait` handles "reliable wakeup of long blocking", avoiding text sentinel scroll-loss/busy polling/hang. **Fast path**: short polling for sentinel task-level detection. **Switch wiring**: after sentinel short poll T seconds (default 30s) incomplete or detects scroll loss → **activity gate (enter backstop, including fast coverage)**: ① working/blocked transition relative to submit_state (idle/done→working proves this task started; when submit_state=working, wait for previous round to finish then observe new working; its completion does not count as this task's completion), or ② submit_seq advances + short-window final idle/done (activity evidence for fast/back-to-back tasks); either means this task is active, otherwise continue sentinel/backoff 1s→10s without entering backstop. **Completion confirmation (sole authority, task-level evidence, degradable)**: sentinel `HAO_DONE <token>` or ledger `status=done` (hao done), **either suffices**; when ledger is unwritable, sentinel still confirms (graceful degrade, not ledger-only); no-hao peer uses sentinel, hao peer prefers ledger done else sentinel fallback. **seq+final (state_change advance + final idle/done) is only an activity gate/activity evidence in every mode (sentinel/lifecycle/file), never completion alone** — previous round/session resume/other client advancing seq+final idle without this task's sentinel/ledger done re-arms backoff and never completes, best-effort reduces irrelevant-event false wakeups. → after gate, enter **`agent wait --timeout 5–10s --until idle/done/blocked` short-loop backstop** (blocked runs agent get in parallel and exits 5 immediately; each round checks ledger done to allow cancel). **working/activity gate (activity evidence only, not completion confirmation)**: submit_seq advance + final idle/done are only activity evidence for entering backstop, **not completion confirmation**; completion is always judged by sentinel/ledger done. After wake, no this-task sentinel/ledger done → re-arm to 1s→10s backoff+activity gate (do not immediately re-enter agent wait to avoid busy-loop when already idle). **best-effort**: activity gate may be advanced by irrelevant events (previous round/session resume/other client) causing false wakeup, but completion always requires this task's sentinel/ledger done, so it only wastes one poll and never falsely completes; re-arm backoff reduces frequency, not absolute prevention. **--timeout 0 omits flag** (never pass literal 0). **unknown/no-agent do not enter agent wait** (until set excludes/not_found), **always use pane wait-output sentinel** (consistent with --accept-unknown/--no-agent). lifecycle (§8.2) is the concrete form of this backstop.

### 8.1 canonical completion + matcher (server-side tolerant regex primary, no monotonic cursor)
- canonical=peer's final assistant message prints HAO_DONE <token> on its last line. Bash tool stdout does not enter pane snapshot (forge measured); hao done's stdout via tool execution is unreliable, but **hao done's ledger/wake side effects still work** (see 8.3).
- token=hao-<12–16hex>; task marker short id [TASK <shortid>] does not contain full token; prompt splits token into two halves for peer concatenation; ask rejects/rewrites if the whole final prompt contains the full token.
- **Primary detection = server-side pane wait-output --regex tolerant regex** (short-timeout loop also handles cancel): `^\s*(?:[⏺●✻│⎿`>*+\-•·#]|\d+\.|\|)*\s*HAO_DONE:?\s+<token>[\s.。!！│`*|]*$`. Requires HAO_DONE adjacent to token → token-only quotes do not match, naturally no busy-loop; tolerates TUI indentation/⏺ prefix/Markdown quote >, list -, numbered 1., backtick `, bold **, heading #, table |, colon HAO_DONE:, trailing punctuation/border. **Exotic formats fall back to --match + adjacency** (suffix overlap avoids busy-loop); strict regex is not the sole gate. **Does not rely on pane read monotonic cursor** (pane read has no offset/absolute line number; scroll window line 0 changes, cannot be monotonic cursor).
- Post-hit validation: same matched_line contains HAO_DONE+full token (allows Markdown prefix/colon/trailing punctuation/border). **Last match + agent status gate + stability window**: after hit record that line and continue short polling; gate = **reject working/blocked; accept idle/done; unknown default exit9, agent-less pane default exit3, must explicitly use --accept-unknown / --no-agent to enable "last match + 2s stable + no new output" acceptance** (default safe reject, flags non-redundant). lifecycle mode on unknown/no-agent exits6 directly (unsupported). Window (2s) with no later match and that line is the last HAO_DONE match line completes; if agent still working keep waiting. No footer condition. **Early reference best-effort**: agent referencing sentinel then going idle may still complete early; protocol.md states "sentinel must be final line, do not reference early", ledger done is stronger authority; acceptance covers reference gap >2s. Invalid hit → pane read suffix overlap advances past it, do not re-arm same match.
- **Scroll-loss fallback**: sentinel may be pushed out of window by lots of output; after timeout pane read --lines large window rescans that regex; still none → continue short poll or exit4. --match full token only optional wakeup prefilter; every round new lines unconditionally run adjacency check; prefilter miss also falls back to scanning whole window.
- baseline old-token precheck: generate token → read snapshot confirm absent, else regenerate; send split prompt; optionally wait for [TASK shortid] then confirm token absent; if hit belongs to pre-send snapshot old token → exit9 without looping.
### 8.2 Wait modes
- sentinel (default core): as above.
- **lifecycle = concrete herdr agent wait backstop**: --mode lifecycle implies --wait, rejects async; use `agent prompt` (no wait) to submit + state_change_seq activity gate (seq advance + final idle/done only as this task's activity evidence, not completion confirmation; already idle/previous round done not miscounted) + first relative to submit_state working/blocked transition or submit_seq+short-window final idle/done (fast coverage) as activity gate; completion confirmation must have sentinel/ledger done (either suffices, ledger unwritable degrades to sentinel), seq+final only activity gate and never completion alone (same as §8), then `agent wait --timeout 5–10s --until idle/done/blocked` short loop+each round checks ledger (can cancel), blocked runs agent get in parallel and exits5 immediately; unknown/no-agent switches to pane wait-output sentinel. hao ask uses **agent prompt (without --wait) to submit**, then **implements activity gate itself (state_change_seq only as activity evidence, not missing fast tasks)**: record submit_seq, 50–100ms short poll agent get; this-task activity = state_change_seq advances + (working/blocked observed after submit or short-window final idle/done), only for entering backstop/activity determination, **not completion confirmation**; completion confirmation still sentinel/ledger done. Fast task seq advance+idle/done only activity evidence; 5s no seq change no output → activity never started exit9. best-effort limitation documented. Then agent wait --timeout 5–10s loop + each round checks ledger (can be cancelled). Single round only; **hao ask --mode lifecycle when target working/blocked exits6 directly without submitting** (no queue semantics), must not treat current turn as task completion.
- file local-only: ask --mode file creates tasks/<shortid>/result.md, result_path written to ledger (tombstone kept); peer atomically writes temp+rename or completion marker/length check against partial; hao result <shortid> uses ledger result_path+realpath+symlink/traversal protection, rejects other peer paths or needs --file. Cross-machine result experimental/unsupported.
- metadata side-channel experimental. No pluggable framework.
### 8.3 Long wait and wakeup
- ask defaults to async immediate return of token+shortid; --wait inline (lifecycle enforces). Default timeout 30m, --timeout 0 unlimited; --progress heartbeat stderr. Ledger caller-local + machine key.
- **--wake effective condition**: only when peer runs hao done (or equivalent completion hook) **and can access caller-local ledger (same machine)**; hao done writes ledger status=done and injects fixed template [HAO_WAKE] <shortid> <status> (without peer summary) to caller. **Final message printing sentinel is only a wait signal, does not produce wake**. Cross-machine caller-local ledger unreachable → peer cannot wake, **caller must poll**. **--wake must confirm caller-target and peer on same machine (by ledger machine key); if caller is on another machine, reject directly exit7 without injecting; same machine but different XDG_STATE_HOME ledger unreachable → best-effort warning, degrade to host scheduler/poll**.
- **Main fallback = host scheduler (ScheduleWakeup) periodic recheck with short hao wait --timeout + caller-side short poll**; token stable, wait repeatable. hao watch experimental (--once/timeout/idempotent/cleanup, non-hidden daemon, no acceptance promise). caller blocked → agent_blocked wake lost best-effort; caller absent exit3.
### 8.4 Termination and timeout (all modes cancellable)
- All modes short-timeout poll + check ledger each round + **refresh updated each round (heartbeat, marks active waiter)**: **ledger status=done returns success directly (with existing result_path/summary/matched_line) — authoritative completion signal, covers stdout invisibility.** Any wait success writes done terminal state: sentinel/lifecycle no-hao→done records matched_line (no result_path/summary, result request exit3); **file mode (hao or no-hao) wait detects result file (atomic write/completion marker)→done records result_path, hao result can read**. **Collaboration contract (protocol.md): hao done only for task completion, called before/together with final sentinel, not a checkpoint; detecting agent working outputs warning; --final checks immediately, working/blocked exits5 without waiting (not "until"); repeated done idempotent only while done record exists (update summary and **refresh updated/TTL**, preventing immediate expiry after read); **when done exists, --final skips working check, idempotent update first**, --final working/blocked exit5 only on first write; after TTL delete exit3**. lifecycle wait checks ledger done first (including terminal record) returns if present, else agent wait short loop. cancelled exit10, running continues. sentinel uses wait-output --regex short loop; lifecycle uses agent wait short loop; file polls file. cancel stops any blocking wait (distinct from timeout4).
- cancel <token|shortid> only marks ledger cancelled (idempotent, doesn't touch peer); waiter stops; late sentinel ignored; done after cancel must not mark done; token absent exit3. **Terminal priority done>cancelled: cancel/abort on status=done tombstone is no-op exit6, does not overwrite done; cancel only applies to running/unknown**.
- abort <token> [--interrupt]: cancel + optionally send keys esc→ctrl+c. **Under blocked, --interrupt only recognizes user-level authorization: TTY second confirmation, or user-owned 0600 approval file/standalone approval token**; HAO_ABORT_ALLOW=1 is only a "user pre-authorization" convention, **not a security boundary** (agent can set env in its own shell, or even call herdr send-keys directly to bypass hao). Docs state clearly: abort authorization is guardrail not security boundary; esc/ctrl+c may drop approvals. abort blocked without authorization exit5. Does not close pane or stop server. cancel and abort are separate.
- Timeout exit4+status+tail→orchestrator decides retry/cancel/abort; blocked exit5→hand to user approval or abort, never auto-click approvals; exited/closed exit3. One pane one task best-effort (ledger busy, no distributed lock); no --queue.
- hao done --token T [--summary]: **check ledger before writing; if cancelled tombstone exists, refuse to mark done**; print summary first then sentinel as last stdout line; write ledger done+tombstone result_path; if same-machine --wake exists, inject; stdout may be invisible but ledger/wake/result side effects work (wait reads ledger done); done not in pane/unrenderable exit8; remote no hao prints manually (wait signal only).
- **status** defaults target=current pane (HERDR_PANE_ID), outputs agent status/label/mode/outstanding shortid; **say** target optional default current pane (**no HERDR_PANE_ID exit3**); fire-forget no sentinel no ledger, blocked exit5, working best-effort default, --strict exit6. **result** reads terminal record result_path by shortid (**repeatable read-only until TTL**, result_consumed only marked not deleted); no result_path (sentinel/lifecycle no-hao) or **after TTL delete exit3**. **status** no HERDR_PANE_ID exit3; no agent outputs shell/pane info (schema includes) exit0. **wait resolves whether pane has agent first: no agent needs --no-agent (skip status gate, accept last match+2s), unknown agent needs --accept-unknown (stable window); flags apply by object: agent-less pane needs --no-agent (exit3 if missing), unknown agent needs --accept-unknown (exit9 if missing); **both flags together apply by actual object and ignore non-applicable one (no error)**; only error when the object's required flag is missing**. wait success sets wait_consumed; hao done writes summary updates updated; result consume sets result_consumed; --match fallback suffix overlap combined with idle gate prevents early reference repeated advance. **status lists running/done/cancelled terminal states (no-hao tasks also have terminal state), agent-less pane outputs shell info exit0**.

## 9. Error codes
0 success/2 usage (invalid_agent_name·invalid mode·result path rejected·unknown alias·illegal --file·HAO_ABORT_ALLOW bad format)/3 target absent·exited·closed·result file missing·cancel token absent·wake caller absent·status no HERDR_PANE_ID/4 timeout/5 blocked·abort blocked unauthorized·say to blocked/6 conflict·ambiguous·name taken·say --strict to working/7 machine unavailable·wake caller cross-machine·result --machine/8 herdr/server error (prompt_stalled·remote failure·agent_not_ready·agent_pane_not_found·stale_pane_target·invalid_agent_timeout·watch failure·ledger corrupt/unwritable·done not in pane·result --machine unsupported)/9 protocol error (baseline old token·lifecycle never observed working transition·unknown without --accept-unknown)/10 cancelled. **agent-less pane without --no-agent exits3; lifecycle on unknown/no-agent exits6; no-hao request result exits3; done --final checks immediately, working/blocked exits5 without waiting; without --final working is only warning**. startup pending retryable. Parse herdr JSON error.code/stderr, do not pass through; mutating no blind retry.

## 10. Cross-machine
Local machine list=[]; only stub annotation, unverified. --machine not combined with --session/--remote, no --current/local ID. name/clear/suggest/list/restore/ask/wait/cancel/abort support --machine, target resolved remotely. result cross-machine experimental/unsupported (file local-only; --machine only peer final message already contains content). **wake cross-machine unsupported** (caller-local ledger unreachable → caller polls/host scheduler). doctor --machine uses machine status; no/unknown profile exit7. Ledger caller-local+machine key caller-side poll. Remote server must run compatible API; connection failure ≠ did not happen.

## 11. suggest
Each group has Chinese and English keyword aliases + deterministic scoring; group exhausted → adjacent group/--custom. Unoccupied = per-machine all live names + all label roles + stale. Exclude reserved words (whole command surface); --suggest non-interactive; --json candidates/group/reason; acceptance 3–5 Chinese/English tasks.

## 12. Five dimensions
Function: name/restore/ask/wait/done/list/suggest/clear/doctor/status/say/result/cancel/abort+target normalization+stable echo+--json+short aliases. Deferred broadcast/export-import; removed pluggable framework/names.local/hook/interactive input/--queue. watch/metadata/file cross-machine/result cross-machine/wake cross-machine=experimental, no acceptance promise, does not affect sentinel main path.
Performance: server-side wait-output --regex/agent wait short-timeout polling (also cancel); --lines bounded; restore single-pass pre-flight; suggest static index; rename loop not batch.
Resilience: anti-echo+anti-false-negative+tolerant regex naturally avoids busy-loop+old-token precheck+scroll-loss rescan fallback; blocked/exited/closed return immediately; timeout gives status tail; mutating no blind retry; restore idempotent+partial-failure report; cancel idempotent stops blocking in all modes+ignores late sentinel; ledger atomic write+lock+tombstone+does not clear active running; clears orphan running (no heartbeat and over TTL) only+write-failure degradation; doctor checks stale/invalid/dup+resume.
Extensibility: --custom (validated); three modes; multiple machines; **known-state agents independent of kind, unknown/no-agent use --accept-unknown/--no-agent or ledger done**; reserved-word filter covers entire command surface.
Usability: no args = help+roster; name required+--suggest; short aliases unambiguous; errors give next step; all mutating support --dry-run; doctor offers executable fixes; --progress on stderr; list/doctor explicit scope.

## 13. Security
Do not touch server stop/do not proactively close panes; only modify hao- labels+explicit target name; restore defaults to current workspace+adopt controllable; non-hao- needs --force; cross-machine profile check, never guess SSH; never auto-click approval (abort blocked needs TTY/0600 approval, guardrail not security boundary); result limited to safe temp-directory realpath; **--file safe-root containment uses dirfd chain (not dev/ino comparison; subdirectory dev/ino differs from root anyway): open safe-root dir fd→walk each segment with openat(dirfd, seg, O_NOFOLLOW|O_DIRECTORY), rejecting `..`/absolute paths/any symlink segment (O_NOFOLLOW fails on symlink)→open final segment with openat(O_NOFOLLOW)→fstat verify S_ISREG only (regular file); containment guaranteed by dirfd ancestry, preventing intermediate symlink/`..` escape and realpath→open TOCTOU. macOS: openat+O_NOFOLLOW supported; dir fd uses O_RDONLY|O_NOFOLLOW (no O_PATH), intermediate segments O_DIRECTORY. Any path needs --allow-any-path+warning (user explicit responsibility); threat model: local single-user, safe root owned by user**; wake fixed template does not inject summary; never kill arbitrary PID.

## 14. Sensitive review
test_names.py asserts only decidable sets: completeness+explicit deny+reserved words (covering current full command surface including watch/cancel/abort/say/result/status). External policy = no explicit deny words+no reserved words, does not claim full coverage of grey words.
Reserved-word deny: wait done list read test agent name ask clear doctor suggest status export import restore pane idle working blocked unknown hat hao herdr task token scope label role machine session tab workspace terminal send prompt focus split close attach config input layout move resize server start swap update open report view watch cancel abort say result.
Grey deny: religion/mystic corona coven chapel censer bless karma creed faith oath angel spirit grace mercy pardon lamb dove revere saint fairy genie magic spell; violence combat bruise attack harm hurt abuse evil vice cull clash claw crack cringe crook crush; body diet beard brawn; ethnicity/language greek roman latin kanji hanzi pinyin hangul kana hira hebrew arabic cyril thai hindi urdu farsi tamil telugu zulu maori.
allow-list: literature/narrative myth saga fable tale verse prose story lyric sonnet rhyme stanza; nature/animals/tools/colors/materials/food neutral words; ethics-domain abstract blame shame misuse harden cynic opaque curb brake. round-4 watch→rook. Completeness 40×40=1600 unique all 4–6 lowercase, no reserved words, no explicit grey. round-1 marked historical, do not rebuild.

## 15. Acceptance (per command/mode)
Unit stubs + integration named session (real split/label/start/restore/ask/wait/cancel/abort, echo+TUI indentation positive cases).
1. name w2:p9 hawk --scope api→hawk+hao-hawk-api
2. alias start temp reopen→restore adopt back to hawk; --no-adopt skips
3. label=yaml not touched by restore
4. two hao-hawk→both ambiguous exit6 no rename; --pick restores only chosen
5. hao-hawk-api/hao-hawk-web→name hawk conflict exit6
6. another workspace has live hawk→this workspace restore/name exit6
7. pre-seeded sentinel/prompt echo wait does not succeed; real final message (TUI indent/⏺/trailing punctuation/code block/backtick/quote>/list-/numbered1./heading#/table|/bold/colon) matches; **unknown default exit9/agent-less default exit3, --accept-unknown/--no-agent explicitly enable stability-window acceptance; lifecycle on unknown/no-agent exit6; no-hao peer wait returns only status+matched line, request result exit3**; **reference first then print (gap >2s)→agent idle/done gate+last match+stability window no early completion**; bold/numbered 1./heading #/table | positive matches; Bash tool hao done stdout invisible but **wait reads ledger done successfully**; token-only quote no busy-loop; scroll pushed out→timeout rescan fallback
8. machine fixture: list two shapes/unknown/remote down/machine+session; local no profile annotated; result/wake cross-machine experimental/unsupported
9. suggest 3–5 Chinese/English tasks; live duplicate scan names+labels+stale
10. cancel stops blocking wait in all modes exit10+idempotent+ignores late sentinel+done-after-cancel rejected+**cancel-after-done no-op exit6 (done>cancelled)**+token absent exit3; abort blocked without TTY/0600 approval exit5 (HAO_ABORT_ALLOW doesn't count); timeout exit4 with status tail; blocked exit5
11. lifecycle synchronously cancellable: **target working/blocked submit exit6**; agent prompt submit+state_change_seq gate (fast task seq advance+idle/done only activity evidence, completion confirmation must sentinel/ledger done (no false exit9); 5s no change no output then exit9)+agent wait short loop checks ledger; rejects async
12. file: partial does not return early; result uses ledger tombstone result_path+realpath, traversal rejected; shortid 12hex anti-collision; **terminal record read-only until TTL not deleted; result repeatable, after TTL delete exit3**
13. wake only effective same-machine hao done+ledger reachable, fixed template excludes summary; final message print produces no wake; caller blocked best-effort loss; caller absent exit3; cross-machine caller-side poll
14. ledger 0700/0600+atomic write+lock+**unified terminal state (any wait success writes done; no-hao/file all have terminal state)**+terminal record retained until TTL (repeatable wait/cancel)+does not clear active running, clears orphan running (no heartbeat and over TTL) only+write-failure degradation; no kill PID; repeated done idempotent only while done record exists, refresh updated/TTL, after delete exit3; hao done working warning/--final first time immediate exit5 (if done exists idempotent skip check); **file no-hao result readable, sentinel no-hao result exit3, result repeatable read until TTL**; --no-agent/--accept-unknown both flags ignore non-applicable, missing required flag error exit3/9; orphan running (updated over TTL no heartbeat) doctor/TTL cleanup, active running (wait refreshes updated each round) not cleared; liveness by updated not PID
15. status default current pane (no HERDR_PANE_ID exit3, no agent shell info exit0)/say target optional default current pane (no HERDR_PANE_ID exit3), best-effort, --strict exit6/result reads tombstone read-only no delete (no result_path or already deleted exit3); summary persisted wait returns; hao done repeated idempotent; early reference best-effort documented; wake caller cross-machine exit7; done checks cancelled before writing; each output/exit/JSON schema (protocol.md, including done exception)
16. test_names: completeness+reserved words (full command surface)+explicit deny; list/doctor default current workspace+per-machine annotation

## 16. Vocabulary (40×40, after round-4)
| # | Function | Theme | 40 candidates |
|---|---|---|---|
| 1 | Planning and orchestration | map/direction/starlight/order | `atlas` `north` `lumen` `vega` `orion` `polar` `lyra` `aegis` `ethos` `prime` `alba` `alto` `amber` `axis` `order` `logic` `arch` `amble` `nova` `aurora` `vision` `intent` `arbor` `ardor` `vista` `rudder` `tack` `spire` `apex` `summit` `zenith` `peak` `crest` `cycle` `phase` `stage` `step` `scheme` `tactic` `method` |
| 2 | Requirements and product | value/user/market/goal | `value` `worth` `lily` `brief` `pitch` `angle` `lotus` `demand` `offer` `solve` `case` `aria` `listen` `market` `growth` `trend` `goal` `core` `first` `seed` `need` `want` `wish` `must` `armor` `aroma` `aspen` `survey` `niche` `epic` `maple` `ticket` `beta` `pilot` `launch` `deck` `deal` `query` `agile` `sprint` |
| 3 | User research | observation/listening/behavior/group | `study` `learn` `sense` `feel` `mood` `quote` `heat` `funnel` `drop` `churn` `retain` `habit` `aura` `cohort` `panel` `poll` `group` `circle` `avian` `azure` `field` `shadow` `notice` `meadow` `talk` `chat` `reply` `depth` `broad` `narrow` `babel` `bail` `spot` `bale` `bark` `barn` `baron` `basil` `basin` `mind` |
| 4 | Architecture and interfaces | structure/boundary/contract/skeleton | `frame` `shell` `layer` `bayou` `proto` `module` `plugin` `spine` `base` `form` `shape` `span` `dome` `vault` `keel` `mast` `pillar` `column` `scale` `plane` `beam` `girder` `joist` `rafter` `lintel` `corbel` `plinth` `atrium` `facade` `link` `schema` `driver` `model` `object` `entity` `bean` `tree` `heap` `myrtle` `trie` |
| 5 | Design and experience | color/form/brushstroke/rhythm | `muse` `iris` `opal` `forma` `motif` `verve` `poise` `glint` `bloom` `tint` `tone` `shade` `brush` `easel` `craft` `sculpt` `chisel` `etude` `lyric` `sonnet` `draft` `wire` `hornet` `space` `align` `margin` `border` `radius` `ombre` `glow` `matte` `glass` `frost` `noise` `grain` `stripe` `color` `chroma` `swatch` `icon` |
| 6 | Visual and brand | identity/typography/texture/style | `brand` `logo` `mark` `emblem` `badge` `sigil` `banner` `poster` `flyer` `cover` `spread` `type` `serif` `sans` `font` `weight` `italic` `bold` `light` `heavy` `gothic` `rhythm` `photo` `crop` `blur` `sharp` `horse` `filter` `gloss` `satin` `linen` `paper` `paint` `stroke` `beast` `deco` `retro` `modern` `clean` `subtle` |
| 7 | Frontend experience | interaction/motion/component/interface | `cursor` `click` `touch` `swipe` `motion` `anim` `ease` `flow` `fluid` `smooth` `crisp` `nettle` `glide` `slide` `shift` `hover` `canvas` `sketch` `menu` `theme` `render` `reflow` `bundle` `chunk` `beech` `fetch` `state` `store` `props` `hook` `jackal` `toggle` `slider` `picker` `modal` `toast` `card` `drawer` `sheet` `dialog` |
| 8 | Backend services | service/queue/protocol/concurrency | `serve` `route` `queue` `beetle` `cron` `beige` `socket` `stream` `buffer` `pipe` `broker` `router` `kitten` `engine` `retry` `batch` `async` `event` `shard` `raft` `topic` `pubsub` `fanout` `rest` `grpc` `soap` `http` `cookie` `header` `body` `orchid` `code` `koala` `join` `berry` `offset` `commit` `bevel` `lease` `atomic` |
| 9 | Mobile and desktop | touch/device/offline/sync | `mobile` `birch` `hybrid` `tablet` `bison` `wear` `haptic` `vibe` `shake` `tilt` `rotate` `orient` `screen` `palm` `tray` `widget` `hotkey` `pull` `stash` `online` `sync` `local` `remote` `push` `notify` `power` `drain` `sleep` `wake` `resume` `pause` `play` `retina` `inset` `notch` `keypad` `share` `petal` `blade` `lemur` |
| 10 | Implementation and build | forging/metal/structure/fire | `forge` `flint` `ember` `anvil` `cedar` `kiln` `steel` `iron` `bolt` `gear` `lever` `pylon` `truss` `brick` `mortar` `weld` `solder` `alloy` `smelt` `hearth` `cast` `mold` `mint` `carve` `lathe` `mill` `blaze` `clamp` `vise` `file` `rasp` `bleak` `wrench` `pliers` `ruler` `tape` `glue` `epoxy` `resin` `clay` |
| 11 | Data engineering | pipeline/storage/format/lineage | `ingest` `dedupe` `enrich` `merge` `pine` `arrow` `avro` `json` `yaml` `lake` `pond` `mart` `cube` `fact` `star` `snow` `origin` `source` `target` `sink` `spigot` `faucet` `valve` `null` `blank` `empty` `dupe` `stale` `fresh` `late` `drift` `skew` `sched` `poplar` `backup` `save` `loader` `parser` `mapper` `sorter` |
| 12 | Data science | statistics/inference/chart/probability | `stats` `blimp` `median` `range` `quart` `season` `factor` `latent` `poppy` `train` `score` `rank` `topk` `lizard` `infer` `causal` `effect` `impact` `lift` `uplift` `pivot` `slice` `dice` `rollup` `plot` `legend` `tick` `bins` `blitz` `bluff` `prior` `bayes` `markov` `blurb` `blush` `random` `resid` `ridge` `lasso` `gini` |
| 13 | Machine learning | model/training/inference/neural | `neuron` `neural` `boat` `epoch` `embed` `reed` `window` `rose` `reward` `action` `head` `norm` `relu` `tanh` `gelu` `lstm` `unet` `lora` `qlora` `peft` `rlhf` `search` `grad` `bobbin` `warmup` `prune` `sparse` `dense` `tune` `steer` `logit` `spike` `micro` `macro` `fold` `expert` `small` `large` `tiny` `giant` |
| 14 | Testing and experiments | trial/benchmark/fuzz/canary | `trial` `sample` `bench` `bough` `assert` `expect` `bourn` `stub` `suite` `golden` `bower` `canary` `chaos` `stress` `load` `surge` `burst` `quota` `metric` `grade` `shrub` `verify` `plan` `setup` `before` `after` `unit` `brace` `brass` `brave` `happy` `corner` `flaky` `line` `branch` `soak` `perf` `blue` `green` `check` |
| 15 | Debugging and repair | trace/probe/healing/patch | `hound` `trace` `probe` `spark` `rivet` `mend` `heal` `cure` `balm` `salve` `suture` `splint` `remedy` `tinker` `patch` `clue` `trail` `track` `llama` `ferret` `bisect` `repro` `bread` `breeze` `brew` `warn` `root` `cause` `reason` `hotfix` `reduce` `shrink` `marten` `briar` `brim` `brine` `brisk` `brook` `loop` `broom` |
| 16 | Verification and review | keen eye/measurement/proof/guard | `hawk` `lens` `prism` `ward` `proof` `verity` `broth` `edge` `sift` `trust` `gauge` `plumb` `level` `square` `assay` `valid` `scan` `sweep` `shield` `lynx` `glance` `peer` `skim` `sprig` `bubble` `spec` `canon` `stamp` `pass` `buckle` `veto` `assent` `ruling` `appeal` `patrol` `scout` `ranger` `vigil` `look` `rule` |
| 17 | Security and privacy | lock/key/protection/threat | `guard` `lock` `crypt` `buff` `bulb` `permit` `policy` `safe` `secure` `seal` `sign` `auth` `login` `access` `grant` `deny` `threat` `bumper` `sentry` `moat` `hash` `salt` `nonce` `hmac` `vuln` `bunch` `burl` `bush` `bustle` `butte` `button` `cabin` `zero` `least` `purple` `cactus` `cadet` `cage` `cairn` `cake` |
| 18 | Infrastructure | cloud/network/storage/platform | `cloud` `infra` `deploy` `subnet` `switch` `tunnel` `egress` `packet` `swarm` `hive` `host` `image` `volume` `disk` `mount` `blob` `bucket` `pool` `mirror` `memory` `hyper` `calf` `metal` `chip` `board` `fabric` `vlan` `vxlan` `dhcp` `ipam` `cidr` `ospf` `mpls` `callus` `mole` `init` `monkey` `param` `cert` `jump` |
| 19 | Release and operations | beacon/harbor/navigation/signal | `beacon` `harbor` `anchor` `helm` `pulse` `signal` `rook` `port` `dock` `gate` `tower` `keep` `ferry` `orbit` `comet` `cameo` `radar` `sonar` `buoy` `canal` `ship` `revert` `moth` `bump` `repo` `binary` `dist` `prod` `sanity` `undo` `redo` `freeze` `thaw` `flag` `health` `vendor` `roll` `stable` `latest` `pinned` |
| 20 | Monitoring and cost | alert/budget/metering/thrift | `candle` `canoe` `canopy` `canyon` `cape` `limit` `rate` `util` `usage` `caper` `carol` `cask` `castle` `cater` `stat` `tally` `count` `spruce` `thrift` `frugal` `dash` `uptime` `floor` `cavern` `ceil` `cellar` `cement` `thorn` `chafe` `chaff` `spare` `oncall` `pager` `chair` `rota` `quiet` `silent` `chalk` `chant` `twig` |
| 21 | Network communication | protocol/signal/transmission/connection | `https` `smtp` `imap` `sftp` `mqtt` `amqp` `coap` `quic` `radio` `wave` `fiber` `coax` `cable` `ping` `pong` `call` `dial` `ring` `beep` `buzz` `feed` `cell` `slot` `band` `modem` `codec` `demux` `parley` `chirp` `squawk` `shout` `speak` `flare` `uplink` `roam` `tether` `pair` `bond` `hail` `blink` |
| 22 | Storage and retrieval | index/structure/container/search | `folder` `seek` `find` `lookup` `match` `sort` `btree` `mvcc` `chase` `crdt` `paxos` `chasm` `mmap` `cold` `warm` `tier` `hnsw` `chaste` `radix` `octree` `extent` `inode` `dentry` `vacuum` `parse` `format` `cheek` `fifo` `lifo` `pack` `shelf` `rack` `locker` `chest` `crate` `pallet` `carton` `desk` `closet` `spool` |
| 23 | Research and retrieval | wisdom/index/decrypt/explore | `sage` `index` `cipher` `quest` `raven` `wren` `lark` `finch` `heron` `swift` `robin` `magpie` `merlin` `cheese` `rune` `lore` `riddle` `enigma` `lexis` `path` `browse` `chef` `delve` `scent` `eagle` `falcon` `osprey` `condor` `kite` `stork` `ibis` `egret` `swan` `goose` `teal` `cherry` `gull` `tern` `puffin` `petrel` |
| 24 | Documentation and expression | writing/verse/story/clarity | `quill` `verse` `fable` `glyph` `tome` `prose` `story` `voice` `echo` `page` `leaf` `scroll` `rhyme` `stanza` `meter` `chess` `phrase` `syntax` `lucid` `memo` `write` `edit` `copy` `paste` `clip` `note` `digest` `title` `style` `term` `jargon` `slang` `cite` `claim` `essay` `blog` `post` `book` `issue` `figure` |
| 25 | Localization and translation | language/script/region/culture | `locale` `lingua` `verb` `noun` `script` `violet` `willow` `yarrow` `badger` `beagle` `beaver` `choir` `chorus` `chrome` `text` `word` `clause` `idiom` `tongue` `globe` `global` `region` `zone` `area` `custom` `chuck` `chum` `char` `ascii` `boar` `bobcat` `camel` `cider` `cigar` `cinder` `cinema` `circus` `citrus` `city` `clam` |
| 26 | Compliance and governance | deliberation/contract/ruling/order | `nexus` `envoy` `herald` `relay` `clang` `bridge` `warden` `keeper` `forum` `agora` `quorum` `proxy` `accord` `truce` `pact` `clap` `civic` `polis` `realm` `mouse` `ethic` `moral` `clasp` `newt` `cleat` `cleft` `clever` `cliff` `cattle` `house` `cling` `cloak` `clod` `clog` `peace` `cloth` `clover` `honor` `equity` `fair` |
| 27 | Legal and risk control | law/contract/risk/insurance | `clown` `clump` `terms` `breach` `waiver` `patent` `docket` `hedge` `damage` `clutch` `coast` `coat` `cobalt` `cougar` `coyote` `will` `estate` `heir` `settle` `defend` `accuse` `plead` `cobble` `alibi` `motive` `notary` `clerk` `scribe` `assure` `insure` `surety` `cobra` `cocoa` `coil` `liable` `caveat` `umpire` `deed` `lien` `escrow` |
| 28 | Teaching and explanation | mentor/lesson/practice/inspiration | `tutor` `mentor` `coach` `guide` `lesson` `course` `class` `quiz` `exam` `hint` `demo` `show` `tell` `wonder` `answer` `simple` `plain` `skill` `repeat` `recall` `teach` `myth` `tale` `saga` `school` `campus` `studio` `ponder` `think` `recap` `flash` `praise` `tweak` `easy` `hard` `vivid` `cola` `novice` `collar` `mentee` |
| 29 | Support and success | help/care/response/loyalty | `help` `care` `assist` `rescue` `smile` `kind` `nice` `calm` `soothe` `triage` `assign` `refer` `loyal` `greet` `colon` `colt` `comb` `thread` `video` `glad` `cheer` `sorry` `dragon` `comic` `comma` `conch` `cone` `manual` `howto` `please` `otter` `inform` `advise` `portal` `center` `heart` `hope` `confer` `hand` `conga` |
| 30 | Sales and marketing | transaction/promotion/channel/incentive | `sell` `sale` `duck` `lead` `promo` `social` `viral` `hype` `news` `press` `asset` `media` `free` `resell` `distro` `reach` `coupon` `upsell` `cart` `basket` `shop` `retail` `bazaar` `mall` `booth` `stand` `engage` `tend` `site` `maker` `champ` `bounty` `bonus` `gift` `prize` `award` `medal` `points` `outlet` `kiosk` |
| 31 | Content and social | media/community/interaction/creation | `vlog` `reel` `short` `live` `like` `follow` `handle` `emoji` `upvote` `fawn` `club` `guild` `team` `crew` `squad` `cook` `cool` `scene` `beat` `tempo` `chord` `melody` `song` `audio` `zine` `onair` `meet` `meetup` `camp` `gather` `cope` `game` `arcade` `puzzle` `trivia` `kudos` `tile` `flair` `about` `mosaic` |
| 32 | Finance and billing | currency/accounting/compensation/investment | `copper` `cord` `cork` `corn` `cornet` `fish` `corpus` `corral` `corset` `entry` `annual` `month` `week` `paid` `gross` `cortex` `cosmic` `cosmos` `cotton` `couch` `county` `couple` `cousin` `cove` `flea` `covet` `cozy` `crab` `panda` `cradle` `cram` `crank` `crater` `crave` `crayon` `craze` `cream` `create` `creek` `creep` |
| 33 | HR and recruiting | talent/career/team/mobility | `talent` `hire` `staff` `career` `ladder` `frog` `review` `rubric` `folio` `buddy` `morale` `perk` `values` `office` `seat` `room` `apply` `intern` `junior` `senior` `crib` `parrot` `ally` `croak` `crock` `crocus` `pigeon` `leave` `break` `repose` `roster` `swing` `flex` `temp` `perm` `cross` `crouch` `nest` `roost` `burrow` |
| 34 | Project management | progress/kanban/cadence/delivery | `scrum` `wrap` `gantt` `todo` `gecko` `doing` `crow` `time` `date` `work` `urgent` `major` `minor` `point` `size` `agenda` `item` `lane` `swim` `slack` `float` `fast` `slow` `speed` `pace` `weekly` `daily` `clock` `timer` `bell` `remind` `next` `last` `kick` `begin` `pike` `ready` `park` `hold` `hare` |
| 35 | Procurement and supply chain | logistics/warehousing/transportation/trade | `supply` `tender` `cargo` `depot` `yard` `quay` `berth` `crane` `fork` `hoist` `chute` `belt` `roller` `seller` `crude` `trader` `cruise` `haggle` `bulk` `sack` `tote` `skid` `truck` `rail` `crumb` `safety` `pick` `haul` `unload` `crunch` `robot` `convey` `lading` `tanker` `barge` `vessel` `pony` `drum` `pier` `wharf` |
| 36 | Ecosystem and partnership | connection/symbiosis/alliance/sharing | `place` `crust` `addon` `biome` `mutual` `coop` `cuddle` `cuff` `invest` `spoke` `axle` `door` `give` `trade` `barter` `lend` `borrow` `cumin` `cupola` `grove` `forest` `reef` `coral` `kelp` `moss` `fern` `vine` `shoal` `curd` `knot` `weave` `braid` `strand` `curfew` `shared` `common` `cohost` `clone` `curate` `merit` |
| 37 | Strategic analysis | framework/decision/competition/landscape | `swot` `pest` `porter` `five` `curl` `chain` `life` `choice` `thesis` `assume` `lean` `wedge` `ocean` `weak` `assess` `turn` `puma` `stake` `return` `yield` `bull` `bear` `lion` `tiger` `shark` `curry` `beach` `stance` `codex` `firm` `curt` `land` `cute` `wolf` `orca` `arena` `turf` `sector` `domain` `basis` |
| 38 | Creativity and inspiration | imagination/novelty/playfulness/spark | `idea` `dream` `cymbal` `whim` `fancy` `novel` `unique` `rare` `weird` `wild` `dare` `draw` `doodle` `mash` `blend` `remix` `twist` `flip` `bend` `puppy` `quail` `rabbit` `rhino` `charm` `joke` `quip` `jest` `jolly` `merry` `zest` `bang` `boom` `fizz` `zing` `neon` `improv` `adlib` `riff` `solo` `encore` |
| 39 | Ethics and safety | harm/virtue/honesty/guardianship | `cynic` `acorn` `alder` `misuse` `aloe` `harden` `virtue` `aster` `good` `bamboo` `truth` `honest` `candor` `opaque` `curb` `brake` `right` `wisdom` `aware` `attune` `heed` `just` `equal` `same` `candid` `frank` `cred` `brier` `dahlia` `gentle` `still` `meek` `humble` `modest` `daisy` `blame` `shame` `regard` `esteem` `ebony` |
| 40 | Domain experts | medicine/science/engineering/art | `medic` `vital` `juris` `earth` `chem` `astro` `math` `clinic` `pharma` `elder` `flora` `neuro` `cardio` `derma` `onco` `renal` `immune` `garden` `hazel` `heath` `holly` `laurel` `nurse` `hippo` `econ` `devops` `lilac` `mecha` `aero` `auto` `civil` `struct` `mechan` `elect` `optic` `editor` `music` `visual` `film` `dance` |

## 17. Replacement mapping
<details><summary>round-1 (historical, do not rebuild)</summary>

| Original | New |
|---|---|
| `alpha` | `alba` |
| `omega` | `alto` |
| `crown` | `amber` |
| `archon` | `amble` |
| `tenet` | `arbor` |
| `creed` | `ardor` |
| `avatar` | `aria` |
| `user` | `armor` |
| `buyer` | `aroma` |
| `client` | `aspen` |
| `ritual` | `aura` |
| `tribe` | `avian` |
| `crowd` | `azure` |
| `bias` | `babel` |
| `blind` | `bail` |
| `flaw` | `bale` |
| `error` | `bark` |
| `wrong` | `barn` |
| `person` | `baron` |
| `people` | `basil` |
| `human` | `basin` |
| `bound` | `bayou` |
| `record` | `bean` |
| `expose` | `beard` |
| `wash` | `beast` |
| `lazy` | `beech` |
| `worker` | `beetle` |
| `daemon` | `beige` |
| `union` | `berry` |
| `abort` | `bevel` |
| `native` | `birch` |
| `phone` | `bison` |
| `skin` | `blade` |
| `drill` | `blaze` |
| `hammer` | `bleak` |
| `fire` | `bless` |
| `mean` | `blimp` |
| `odds` | `blitz` |
| `chance` | `bluff` |
| `monte` | `blurb` |
| `carlo` | `blush` |
| `loss` | `boat` |
| `adam` | `bobbin` |
| `fuzz` | `bough` |
| `mock` | `bourn` |
| `smoke` | `bower` |
| `gray` | `brace` |
| `black` | `brass` |
| `white` | `brave` |
| `fault` | `brawn` |
| `dump` | `bread` |
| `crash` | `breeze` |
| `panic` | `brew` |
| `trap` | `briar` |
| `leak` | `brim` |
| `race` | `brine` |
| `stall` | `brisk` |
| `hang` | `brook` |
| `flake` | `broom` |
| `razor` | `broth` |
| `critic` | `bruise` |
| `jury` | `bubble` |
| `fail` | `buckle` |
| `secret` | `buff` |
| `token` | `bulb` |
| `risk` | `bumper` |
| `worm` | `bunch` |
| `phish` | `burl` |
| `spoof` | `bush` |
| `sniff` | `bustle` |
| `inject` | `butte` |
| `csrf` | `button` |
| `sqli` | `cabin` |
| `gdpr` | `cactus` |
| `ccpa` | `cadet` |
| `mask` | `cage` |
| `redact` | `cairn` |
| `anon` | `cake` |
| `bare` | `calf` |
| `block` | `callus` |
| `rocket` | `cameo` |
| `fleet` | `canal` |
| `alert` | `candle` |
| `alarm` | `canoe` |
| `budget` | `canopy` |
| `spend` | `canyon` |
| `cost` | `cape` |
| `price` | `caper` |
| `bill` | `carol` |
| `charge` | `cask` |
| `ledger` | `castle` |
| `siren` | `cater` |
| `profit` | `cavern` |
| `income` | `ceil` |
| `toll` | `cellar` |
| `rent` | `cement` |
| `hoard` | `censer` |
| `waste` | `chafe` |
| `burn` | `chaff` |
| `duty` | `chair` |
| `fiscal` | `chalk` |
| `tariff` | `chant` |
| `rebate` | `chapel` |
| `acid` | `chase` |
| `leader` | `chasm` |
| `rope` | `chaste` |
| `cuckoo` | `cheek` |
| `oracle` | `cheese` |
| `prowl` | `chef` |
| `loon` | `cherry` |
| `accent` | `chess` |
| `arabic` | `choir` |
| `hebrew` | `chorus` |
| `cyril` | `chrome` |
| `pidgin` | `chuck` |
| `creole` | `chum` |
| `thai` | `cider` |
| `hindi` | `cigar` |
| `urdu` | `cinder` |
| `farsi` | `cinema` |
| `tamil` | `circus` |
| `telugu` | `citrus` |
| `zulu` | `city` |
| `maori` | `clam` |
| `judge` | `clang` |
| `oath` | `clap` |
| `court` | `clash` |
| `decree` | `clasp` |
| `edict` | `claw` |
| `vote` | `cleat` |
| `ballot` | `cleft` |
| `census` | `clever` |
| `senate` | `cliff` |
| `caucus` | `cling` |
| `party` | `cloak` |
| `bloc` | `clod` |
| `league` | `clog` |
| `pledge` | `cloth` |
| `faith` | `clover` |
| `legal` | `clown` |
| `suit` | `clump` |
| `fraud` | `clutch` |
| `scam` | `coast` |
| `bribe` | `coat` |
| `cull` | `cobalt` |
| `guilt` | `cobble` |
| `fine` | `cobra` |
| `levy` | `cocoa` |
| `penal` | `coil` |
| `child` | `cola` |
| `master` | `collar` |
| `email` | `colon` |
| `mail` | `colt` |
| `inbox` | `comb` |
| `pardon` | `combat` |
| `grace` | `comic` |
| `mercy` | `comma` |
| `guest` | `conch` |
| `caller` | `cone` |
| `spirit` | `confer` |
| `friend` | `conga` |
| `herd` | `cook` |
| `flock` | `cool` |
| `rally` | `cope` |
| `money` | `copper` |
| `cash` | `cord` |
| `fund` | `cork` |
| `bank` | `corn` |
| `loan` | `cornet` |
| `debt` | `corona` |
| `stock` | `corpus` |
| `credit` | `corral` |
| `debit` | `corset` |
| `markup` | `cortex` |
| `wallet` | `cosmic` |
| `purse` | `cosmos` |
| `coffer` | `cotton` |
| `till` | `couch` |
| `coin` | `county` |
| `change` | `couple` |
| `fare` | `cousin` |
| `salary` | `cove` |
| `wage` | `coven` |
| `option` | `covet` |
| `vest` | `cozy` |
| `angel` | `crab` |
| `round` | `crack` |
| `raise` | `cradle` |
| `cents` | `cram` |
| `penny` | `crank` |
| `dime` | `crater` |
| `buck` | `crave` |
| `quid` | `crayon` |
| `yuan` | `craze` |
| `euro` | `cream` |
| `pound` | `create` |
| `franc` | `creek` |
| `rupee` | `creep` |
| `chief` | `crib` |
| `poach` | `cringe` |
| `exit` | `croak` |
| `resign` | `crock` |
| `retire` | `crocus` |
| `sever` | `crook` |
| `clan` | `cross` |
| `folk` | `crouch` |
| `owner` | `crow` |
| `hawker` | `crude` |
| `dealer` | `cruise` |
| `excise` | `crumb` |
| `drone` | `crunch` |
| `convoy` | `crush` |
| `public` | `crust` |
| `cartel` | `cuddle` |
| `treaty` | `cuff` |
| `unite` | `cumin` |
| `unify` | `cupola` |
| `colony` | `curd` |
| `joint` | `curfew` |
| `force` | `curl` |
| `whale` | `curry` |
| `labor` | `curt` |
| `dove` | `cute` |
| `storm` | `cymbal` |
| `harm` | `cynic` |
| `hurt` | `acorn` |
| `abuse` | `alder` |
| `attack` | `aloe` |
| `vice` | `aster` |
| `evil` | `bamboo` |
| `wall` | `brier` |
| `lamb` | `dahlia` |
| `pride` | `daisy` |
| `revere` | `ebony` |
| `genome` | `elder` |
| `gene` | `flora` |
| `virus` | `garden` |
| `bacter` | `hazel` |
| `toxin` | `heath` |
| `serum` | `holly` |
| `dose` | `laurel` |
| `crypto` | `lilac` |

</details>

<details><summary>round-2 (40)</summary>

| Original | New |
|---|---|
| `scope` | `lily` |
| `focus` | `lotus` |
| `task` | `maple` |
| `read` | `meadow` |
| `list` | `myrtle` |
| `clear` | `nettle` |
| `status` | `orchid` |
| `pane` | `palm` |
| `send` | `petal` |
| `split` | `pine` |
| `bless` | `poplar` |
| `label` | `poppy` |
| `prompt` | `reed` |
| `agent` | `rose` |
| `test` | `shrub` |
| `bruise` | `sprig` |
| `idle` | `spruce` |
| `censer` | `thorn` |
| `chapel` | `twig` |
| `kanji` | `violet` |
| `hanzi` | `willow` |
| `pinyin` | `yarrow` |
| `latin` | `badger` |
| `greek` | `beagle` |
| `roman` | `beaver` |
| `hangul` | `boar` |
| `kana` | `bobcat` |
| `hira` | `camel` |
| `diet` | `cattle` |
| `export` | `cougar` |
| `import` | `coyote` |
| `combat` | `dragon` |
| `close` | `duck` |
| `karma` | `fawn` |
| `corona` | `fish` |
| `coven` | `flea` |
| `role` | `frog` |
| `done` | `gecko` |
| `wait` | `hare` |
| `doctor` | `hippo` |

</details>

<details><summary>round-3 (25)</summary>

| Original | New |
|---|---|
| `layout` | `hornet` |
| `beard` | `horse` |
| `input` | `jackal` |
| `server` | `kitten` |
| `view` | `koala` |
| `start` | `lemur` |
| `report` | `lizard` |
| `brawn` | `llama` |
| `attach` | `marten` |
| `resize` | `mole` |
| `config` | `monkey` |
| `swap` | `moth` |
| `clash` | `mouse` |
| `claw` | `newt` |
| `update` | `otter` |
| `crack` | `panda` |
| `cringe` | `parrot` |
| `crook` | `pigeon` |
| `open` | `pike` |
| `crush` | `pony` |
| `move` | `puma` |
| `fairy` | `puppy` |
| `genie` | `quail` |
| `magic` | `rabbit` |
| `spell` | `rhino` |

</details>

<details><summary>round-4 (1)</summary>

| Original | New |
|---|---|
| `watch` | `rook` |

</details>

## 18. Measured record
r1 14m52s sentinel echo false hit; r2 9m29s ^HAO_DONE TUI indent false-negative→--match; r3 7m4s --match hit+Bash tool stdout not in snapshot→canonical final message; r4 5m17s vocabulary/matcher all pass remaining 9→v5; r5 4m0s remaining 7→v6; r6 3m55s remaining 7→v7; r7 2m47s remaining 7→v8; r8 4m6s remaining 6→v9; r9 3m9s remaining 4→v10; r10 remaining 5→v11 unified terminal-state model; r11 3m8s remaining 5→v12; r12 1m27s remaining 2→v13; r13 1m37s remaining 1→v14; r14 1m20s remaining 2→v15; r15 2m8s remaining 2→v16; r16 1m42s remaining 2→v17; r17 1m25s pending_done introduced 3→v18 simplified removed; r18 1m29s remaining 2→v19; r19 1m44s remaining 2→v20; r20 1m24s remaining 2→v21; r21 1m15s remaining 1→v22; r22 forge **passes "no questions or problems"**; user adds "sentinel is only an implementation; long wait must use herdr agent wait backstop"→v23 integrated; r23 4→v24; r24 remaining 3→v25; r25 1m16s remaining 2→v26; r26 1m32s remaining→v27; r27 46s remaining 2→v28; r28 1m4s remaining 2→v29; r29 48s remaining 2→v30; r30 54s remaining 3→v31; r31 36s remaining 2→v32; r32 39s still 2 residuals (§8.2 old sentence counted as this-task completion, §8 intro eliminate false wakeup, §15 #11 claimed completion no false exit9)→v33 precisely removed (§8.2 changed to activity gate only, eliminate changed to best-effort, §15 #11 changed to activity evidence only).
forge verified herdr 0.9.5 command surface/label persistence/vocabulary completeness/agent name rules/wait-output ^ per-line matching/pane read no offset.
