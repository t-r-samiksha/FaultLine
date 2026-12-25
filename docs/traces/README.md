# Reasoning traces

One real run for each incident, made with the final code. The JSON holds every step. The Markdown is the same, readable.

| Platform | Incident | Verdict | Steps | Tool calls | Replay runs | LLM calls | Files |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mini_fedex | `cleanup_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-cleanup_only.md), [JSON](mini_fedex-cleanup_only.json) |
| mini_fedex | `earlier_promise` | PROVEN | 80 | 36 | 3 | 2 | [Markdown](mini_fedex-earlier_promise.md), [JSON](mini_fedex-earlier_promise.json) |
| mini_fedex | `fast_clock` | NOT_CAUSED_BY_KNOWN_CHANGE | 98 | 35 | 2 | 2 | [Markdown](mini_fedex-fast_clock.md), [JSON](mini_fedex-fast_clock.json) |
| mini_fedex | `hub_storm` | NOT_CAUSED_BY_KNOWN_CHANGE | 98 | 35 | 2 | 2 | [Markdown](mini_fedex-hub_storm.md), [JSON](mini_fedex-hub_storm.json) |
| mini_fedex | `merge_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-merge_only.md), [JSON](mini_fedex-merge_only.json) |
| mini_fedex | `new_scan_code` | PROVEN | 80 | 36 | 3 | 2 | [Markdown](mini_fedex-new_scan_code.md), [JSON](mini_fedex-new_scan_code.json) |
| mini_fedex | `newest_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-newest_only.md), [JSON](mini_fedex-newest_only.json) |
| mini_fedex | `renamed_column` | PROVEN | 81 | 36 | 3 | 2 | [Markdown](mini_fedex-renamed_column.md), [JSON](mini_fedex-renamed_column.json) |
| mini_fedex | `resend_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-resend_only.md), [JSON](mini_fedex-resend_only.json) |
| mini_fedex | `resent_batch` | PROVEN | 85 | 39 | 5 | 2 | [Markdown](mini_fedex-resent_batch.md), [JSON](mini_fedex-resent_batch.json) |
| mini_fedex | `revoked_permission` | SUPPORTED | 87 | 27 | 0 | 2 | [Markdown](mini_fedex-revoked_permission.md), [JSON](mini_fedex-revoked_permission.json) |
| mini_fedex | `same_sum` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](mini_fedex-same_sum.md), [JSON](mini_fedex-same_sum.json) |
| mini_fedex | `sleeping_cleanup` | PROVEN | 86 | 41 | 7 | 2 | [Markdown](mini_fedex-sleeping_cleanup.md), [JSON](mini_fedex-sleeping_cleanup.json) |
| mini_fedex | `sleeping_unlogged` | PROVEN | 110 | 39 | 4 | 5 | [Markdown](mini_fedex-sleeping_unlogged.md), [JSON](mini_fedex-sleeping_unlogged.json) |
| mini_fedex | `station_merge` | PROVEN | 85 | 39 | 5 | 2 | [Markdown](mini_fedex-station_merge.md), [JSON](mini_fedex-station_merge.json) |
| mini_fedex | `wrong_timezone` | PROVEN | 80 | 36 | 3 | 2 | [Markdown](mini_fedex-wrong_timezone.md), [JSON](mini_fedex-wrong_timezone.json) |
| demo_courier | `double_tap` | PROVEN | 70 | 32 | 4 | 1 | [Markdown](demo_courier-double_tap.md), [JSON](demo_courier-double_tap.json) |
| demo_courier | `locker_rule` | PROVEN | 65 | 29 | 2 | 1 | [Markdown](demo_courier-locker_rule.md), [JSON](demo_courier-locker_rule.json) |
| demo_courier | `neighbour_sql` | PROVEN | 65 | 29 | 2 | 1 | [Markdown](demo_courier-neighbour_sql.md), [JSON](demo_courier-neighbour_sql.json) |
| demo_courier | `taps_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](demo_courier-taps_only.md), [JSON](demo_courier-taps_only.json) |
| demo_courier | `window_only` | normal, no incident | 10 | 4 | 0 | 0 | [Markdown](demo_courier-window_only.md), [JSON](demo_courier-window_only.json) |
