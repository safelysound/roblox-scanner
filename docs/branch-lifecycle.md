# Branch lifecycle and safe cleanup

This repository uses branches for two different purposes: development and live
runtime storage. A branch with no open PR is not necessarily unused.

## Preserve runtime storage

| Branch family | Purpose | Deleting it risks |
| --- | --- | --- |
| `main` | Production source and configuration | Loss of the production source reference |
| `notifier-state-<tracker>-<shard>` | Per-shard presence/session baseline, pending deliveries, routing and retry metadata | Silent reseeding, loss of pending recovery and session continuity |
| `follow-routes-<tracker>` | Successful follows mapped to viewer accounts | Delayed visibility until follow-list discovery refreshes |
| `tracker-display-<tracker>` | Standing-embed first-detection timestamps | Reset detection timestamps on the next update |
| `personal-watchlist` | Separate `watchlist.json` data | Loss of independently maintained watchlist data |

The first three runtime branch families are read/written by the tracker workflow.
Keep them during an event. Do not consolidate them merely to reduce branch count:
separate shard state avoids write contention. A runtime-storage migration should
be planned, tested, and deployed independently of branch housekeeping.

Preserve `personal-watchlist` unless its owner explicitly approves its removal;
its absence from the production workflow is not evidence that its data is unused.

## Development branches

Old `arena/*` branches may be removed after verifying:

1. They are not the active Arena session branch.
2. No open PR uses them as its head.
3. Their commits are fully contained in `main`, not merely associated with a
   previously merged PR. For the comparison `<candidate>...main`, `behind_by`
   must be zero and status must be `ahead` or `identical`.
4. No active workflow run or other known process depends on the branch.

Do not enable repository-wide automatic deletion without reviewing all branch
consumers. Never bulk-delete every branch whose PR list is empty. Branch deletion
keeps merged commits and PR history but removes the named branch reference.

## Cleanup performed in this maintenance pass

Four old development branches were verified fully contained in `main`, with
merged PRs and no open PRs, and their remote references were deleted:

| Branch | Last tip | Merged PRs |
| --- | --- | --- |
| `arena/b44045cc-roblox-scanner` | `a1067a884ff931df4a69b3e3eaebd5b2701972cb` | #1–#8 |
| `arena/48d8233e-roblox-scanner` | `a64a002e9a52ab6cb2d81122018080beccefb5a4` | #9 |
| `arena/d4dbfb06-roblox-scanner` | `bf2c44ac49d519a0c50e5862ee55ac7fedcdff81` | #10 |
| `arena/958bd2f3-roblox-scanner` | `daf88a8b351959e0857f97801ecd8b1d4feefa1f` | #11 |

The active session branch and all runtime/watchlist branches were preserved.
Production code, configuration, polling, pacing, and state contents were not
changed. This document does not guarantee a future branch is safe to delete;
repeat the checks at cleanup time.

### Subsequent maintenance pass

Removed the following remote development references after verifying each tip was
fully contained in main, all associated PRs were merged, and no active runs were
listed in the branch's latest 100 workflow runs. The active session branch
`arena/902878fa-roblox-scanner` and all runtime/watchlist branches were preserved.

| Branch | Last tip | PR |
| --- | --- | --- |
| `arena/8e0b4e16-roblox-scanner` | `ab1f1ed54b7a4c5210f9620d7e52140c2b6044e3` | #12 |
| `arena/ffe292ce-roblox-scanner` | `ace6e81c2768606cf7505c3793f10ff0b99030e3` | #13 |
| `arena/5b133f85-roblox-scanner` | `85e3dd13420546058b5cf293623d43c7e7ec4936` | #14 |
| `arena/c1a5922f-roblox-scanner` | `f2cc3543bae4dbecd3eccf05362871d776c8afe9` | #15 |
| `arena/00e1c06f-roblox-scanner` | `ed53ac4eef37889949d6d83750999cf77c319023` | #16 |

Merged code and PR history remain available. No automatic deletion policy was
enabled, and no runtime state contents were changed.
