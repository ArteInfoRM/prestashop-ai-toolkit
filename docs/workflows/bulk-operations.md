# Bulk operations across PrestaShop resources

Apply this policy whenever a task can produce sustained shop traffic. A paged
read, repeated single-item commands, a scheduled sync and parallel sessions
can all constitute one bulk workload. Apply the policy equally to Codex,
Claude and automation. It adds no permissions or support for new API methods.

## Plan and separate work from shop traffic

Define the site, shop scope, authorized resources and fields, unit of work,
completion condition, operating window and timezone. Inventory the HTTP calls
made per unit, including discovery, verification and retries. Choose a bounded
pilot representative of real cost (large images, expensive lists or writes
with hooks may warrant a single pilot item). Retrieve only necessary fields.
Process snapshots and prepare changes offline. Skip unchanged items and keep
private plans and checkpoints under ignored local/ directories.

## Checkpoint and recover by operation

| Operation | Completion and restart rule |
| --- | --- |
| Reads, exports and audits | Use bounded pages with stable ordering. Save the cursor after the page output is durable. Deduplicate by resource ID and scope on replay. For changing datasets use a cutoff or a reconciliation pass where supported. |
| Updates and associations | Persist the intended change, reread current state, detect conflicts and verify authorized fields and preserved associations. Skip verified no-ops. On timeout, reconcile before considering a retry. |
| Creations and uploads | Save an operation identity before submission. After a lost response look up a reliable business identifier or inspect the destination and associations. If the result is ambiguous, park the item for review to avoid duplicates. |
| Relative changes such as stock additions | Journal the intended delta before sending. A current quantity alone cannot prove whether a delta applied if sales or other writers intervened. Keep ambiguous items pending until there is independent evidence. |
| Repeated or scheduled jobs | Keep a shared installation lease and durable progress so overlapping runs cannot process the same work twice. Recover expired ownership and reconcile in-flight items before resuming. |

For translation, for example, prepare target languages from the same source
snapshot, preserve human edits and record completion per product and language.
For an order export, completion instead means that each in-scope record has
been durably exported. Use the resource workflow for exact verification rules.

## Traffic budget and overload response

These are conservative pilot settings, not a capacity rating. Apply any lower
operator limits. Coordinate a single budget for the installation across site
aliases, credentials, shops, cron jobs, machines and assistant sessions. If
multiple installations share PHP workers or a database, coordinate an aggregate
budget for that host. If shared coordination is unavailable, run one job only.

- Start with up to 50 work items (fewer for expensive operations), one HTTP request in flight and at most
  10 requests per minute, evenly spaced (one start every six seconds). Count
  every HTTP attempt, including capability checks, reads, writes and retries.
  No bursts, accumulated credits after a pause or extra workers to catch up.
- Observe at least 15 minutes and 30 completed requests before increasing the
  budget. Compare storefront response time, API read and write latency, errors,
  free worker capacity and available memory with a healthy baseline. Increase
  by at most 10% per healthy observation window, up to a site-specific tested
  ceiling. Without server telemetry or a tested ceiling, hold the pilot rate.
- If API or storefront p95 latency exceeds twice its healthy baseline for a
  window, halve the rate. Pause sooner on a PHP worker queue that keeps growing,
  critical memory alerts, swapping under pressure, database distress or a shop
  availability alert. Never interpret low CPU alone as spare capacity.
- On HTTP 429 or 503, pause the whole installation queue. Respect Retry-After
  when present. Otherwise use increasing delays with jitter starting at 60
  seconds. On repeated 5xx or timeouts (e.g. three within five minutes), stop
  dispatching and persist the checkpoint. Resume with one read probe after the
  cooldown and at half the previous rate only if shop health has recovered.
  Limit transient read retries to three per item. Validate permanent 4xx or
  authorization errors before continuing. Reconcile any uncertain write before
  another attempt, even after a successful probe.
- End dispatch at the agreed window boundary, drain and verify in-flight work,
  and resume on the next window. Keep the local work queue bounded so
  work cannot accumulate without limit. Budget page size, response bytes and upload bytes as well as HTTP attempts.
  Measure relevant downstream costs such as image processing, indexing, hooks
  and cache purges. Test the actual operation mix before raising the ceiling.

## Runtime support and throughput

The bundled CLI currently provides single operations without a shared limiter
or bulk scheduler. Sleeping between commands leaves the HTTP requests within
each command unpaced. For unattended production runs, enforce the common
budget at HTTP dispatch and persist job state. This applies to all clients
participating in the job. Cache discovery only within the same installation,
credential, resource and scope, and refresh on capability changes or errors.

Estimate duration from verified units per pilot hour and the available
operating window. Use units appropriate to the task, such as orders exported,
images attached or stock changes reconciled. Report HTTP attempts by method,
completed and skipped items, conflicts, failures and unresolved outcomes.
Revise the estimate after each window as workload and shop health change.
