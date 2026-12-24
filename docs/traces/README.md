# Reasoning traces

One real run for each incident, made with the final code. The JSON holds every step. The Markdown is the same, readable.

| Incident | Verdict | Steps | Tool calls | Replay runs | LLM calls | Files |
| --- | --- | --- | --- | --- | --- | --- |
| `cleanup_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-cleanup_only.md), [JSON](mini_fedex-cleanup_only.json) |
| `earlier_promise` | PROVEN | 75 | 34 | 2 | 2 | [Markdown](mini_fedex-earlier_promise.md), [JSON](mini_fedex-earlier_promise.json) |
| `fast_clock` | NOT_CAUSED_BY_KNOWN_CHANGE | 92 | 33 | 1 | 2 | [Markdown](mini_fedex-fast_clock.md), [JSON](mini_fedex-fast_clock.json) |
| `hub_storm` | NOT_CAUSED_BY_KNOWN_CHANGE | 92 | 33 | 1 | 2 | [Markdown](mini_fedex-hub_storm.md), [JSON](mini_fedex-hub_storm.json) |
| `merge_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-merge_only.md), [JSON](mini_fedex-merge_only.json) |
| `new_scan_code` | PROVEN | 75 | 34 | 2 | 2 | [Markdown](mini_fedex-new_scan_code.md), [JSON](mini_fedex-new_scan_code.json) |
| `newest_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-newest_only.md), [JSON](mini_fedex-newest_only.json) |
| `renamed_column` | PROVEN | 76 | 34 | 2 | 2 | [Markdown](mini_fedex-renamed_column.md), [JSON](mini_fedex-renamed_column.json) |
| `resend_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-resend_only.md), [JSON](mini_fedex-resend_only.json) |
| `resent_batch` | PROVEN | 80 | 37 | 4 | 2 | [Markdown](mini_fedex-resent_batch.md), [JSON](mini_fedex-resent_batch.json) |
| `revoked_permission` | SUPPORTED | 84 | 26 | 0 | 2 | [Markdown](mini_fedex-revoked_permission.md), [JSON](mini_fedex-revoked_permission.json) |
| `same_sum` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-same_sum.md), [JSON](mini_fedex-same_sum.json) |
| `station_merge` | PROVEN | 80 | 37 | 4 | 2 | [Markdown](mini_fedex-station_merge.md), [JSON](mini_fedex-station_merge.json) |
| `wrong_timezone` | PROVEN | 75 | 34 | 2 | 2 | [Markdown](mini_fedex-wrong_timezone.md), [JSON](mini_fedex-wrong_timezone.json) |
