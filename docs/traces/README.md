# Reasoning traces

One real run for each incident, made with the final code. The JSON holds every step. The Markdown is the same, readable.

| Platform | Incident | Verdict | Steps | Tool calls | Replay runs | LLM calls | Files |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ferry | `two_changes` | PROVEN | 91 | 43 | 5 | 3 | [Markdown](ferry-two_changes.md), [JSON](ferry-two_changes.json) |
| ferry | `merge_alone` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](ferry-merge_alone.md), [JSON](ferry-merge_alone.json) |
| ferry | `sql_alone` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](ferry-sql_alone.md), [JSON](ferry-sql_alone.json) |
| ferry | `sleeping_sql` | PROVEN | 93 | 45 | 8 | 5 | [Markdown](ferry-sleeping_sql.md), [JSON](ferry-sleeping_sql.json) |
| ferry | `sleeping_unlogged` | PROVEN | 114 | 42 | 4 | 9 | [Markdown](ferry-sleeping_unlogged.md), [JSON](ferry-sleeping_unlogged.json) |
| ferry | `forgotten_sql` | PROVEN | 85 | 39 | 3 | 4 | [Markdown](ferry-forgotten_sql.md), [JSON](ferry-forgotten_sql.json) |
| ferry | `storm` | NOT_CAUSED_BY_KNOWN_CHANGE | 97 | 34 | 2 | 5 | [Markdown](ferry-storm.md), [JSON](ferry-storm.json) |
| ferry | `fast_clock` | NOT_CAUSED_BY_KNOWN_CHANGE | 98 | 34 | 2 | 6 | [Markdown](ferry-fast_clock.md), [JSON](ferry-fast_clock.json) |
| ferry | `wrong_clock_setting` | PROVEN | 85 | 39 | 3 | 4 | [Markdown](ferry-wrong_clock_setting.md), [JSON](ferry-wrong_clock_setting.json) |
| ferry | `limit_too_small` | PROVEN | 86 | 39 | 3 | 5 | [Markdown](ferry-limit_too_small.md), [JSON](ferry-limit_too_small.json) |
| ferry | `renamed_column` | PROVEN | 87 | 39 | 3 | 5 | [Markdown](ferry-renamed_column.md), [JSON](ferry-renamed_column.json) |
| ferry | `sent_twice` | PROVEN | 93 | 43 | 5 | 5 | [Markdown](ferry-sent_twice.md), [JSON](ferry-sent_twice.json) |
| ferry | `twice_alone` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](ferry-twice_alone.md), [JSON](ferry-twice_alone.json) |
| ferry | `newest_alone` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](ferry-newest_alone.md), [JSON](ferry-newest_alone.json) |
| ferry | `new_kind` | PROVEN | 83 | 38 | 3 | 4 | [Markdown](ferry-new_kind.md), [JSON](ferry-new_kind.json) |
| ferry | `every_day` | PROVEN | 86 | 39 | 3 | 5 | [Markdown](ferry-every_day.md), [JSON](ferry-every_day.json) |
| ferry | `same_sum` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](ferry-same_sum.md), [JSON](ferry-same_sum.json) |
| ferry | `no_right` | SUPPORTED | 83 | 28 | 0 | 2 | [Markdown](ferry-no_right.md), [JSON](ferry-no_right.json) |
| ferry | `service_down` | SUPPORTED | 84 | 28 | 0 | 3 | [Markdown](ferry-service_down.md), [JSON](ferry-service_down.json) |
| ferry | `service_down_unlogged` | INSUFFICIENT_EVIDENCE | 92 | 31 | 0 | 8 | [Markdown](ferry-service_down_unlogged.md), [JSON](ferry-service_down_unlogged.json) |
| ferry | `quota` | SUPPORTED | 84 | 28 | 0 | 3 | [Markdown](ferry-quota.md), [JSON](ferry-quota.json) |
| ferry | `quota_unlogged` | INSUFFICIENT_EVIDENCE | 89 | 30 | 0 | 7 | [Markdown](ferry-quota_unlogged.md), [JSON](ferry-quota_unlogged.json) |
| tadam | `merge_alone` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](tadam-merge_alone.md), [JSON](tadam-merge_alone.json) |
| tadam | `sql_alone` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](tadam-sql_alone.md), [JSON](tadam-sql_alone.json) |
| tadam | `other_settings` | normal, no incident | 11 | 5 | 0 | 0 | [Markdown](tadam-other_settings.md), [JSON](tadam-other_settings.json) |
| tadam | `merge_and_sql` | PROVEN | 85 | 43 | 8 | 2 | [Markdown](tadam-merge_and_sql.md), [JSON](tadam-merge_and_sql.json) |
| tadam | `merge_not_logged` | PROVEN | 75 | 37 | 4 | 2 | [Markdown](tadam-merge_not_logged.md), [JSON](tadam-merge_not_logged.json) |
| tadam | `wrong_promised_time` | PROVEN | 75 | 37 | 4 | 2 | [Markdown](tadam-wrong_promised_time.md), [JSON](tadam-wrong_promised_time.json) |
| tadam | `corrected_then_wrong` | PROVEN | 103 | 49 | 7 | 2 | [Markdown](tadam-corrected_then_wrong.md), [JSON](tadam-corrected_then_wrong.json) |
| tadam | `vans_late` | INSUFFICIENT_EVIDENCE | 84 | 35 | 2 | 3 | [Markdown](tadam-vans_late.md), [JSON](tadam-vans_late.json) |
