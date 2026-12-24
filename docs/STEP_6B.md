# Step 6b: connecting the LLM layer

Notes from Step 6a, checked against the code on 2026-12-25. Step 6a built `faultline/llm/` and `tests/test_llm.py`. Nothing outside those files uses the module yet, and no real Claude call has been made.

**The rule that must survive 6b:** changes extracted by the LLM are leads only. They never become suspects or feed any check until our own code confirms them.

## 1. What 6a provides

| Function | Input | Output when it works |
| --- | --- | --- |
| `extract_changes(client, texts)` | `list[SourceText]` | `ExtractedChanges` |
| `suggest_next_check(client, situation, checks)` | `list[SourceText]`, `list[AllowedCheck]` | `NextCheck` |
| `write_report(client, verdict, facts)` | our `Verdict`, `list[Claim]` | `Report` |

- Each returns an `LLMResult`: `status` (`ok` or `unavailable`), `message`, `reason`, `output`, `instructions_found` and `calls`.
- When `status` is `unavailable`, `output` is `None` and the engine carries on without it.
- `calls` holds one `CallRecord` per attempt, including failed ones.
- `instructions_found` is filled by our own scan even when the LLM is off.
- `Report` takes its verdict, finding and missing evidence from our `Verdict`. The LLM writes only the sentences.

Create the client with `LLMClient.from_env()`, **once per investigation**, because it holds the call and time limits.

## 2. Connection points

1. **Text to read.** The connector has no function that returns raw logs or notes. `job_runs` keeps only the error from each job log. Section 6.4 of the design describes `logs`, but it is not built. Save each text as evidence first, then pass its evidence ID. Limit how much is fetched: input over 200,000 characters is refused, but only after it has been masked.
2. **Allowed checks.** Nothing lists them yet. Build a fixed table from each `check_id` to a read-only function of ours. The LLM returns only an ID, never a parameter.
3. **Leads.** Decide how our code confirms an extracted change. A lead can affect the verdict indirectly:
   - `could_alter` in `engine/suspects.py` treats an unknown target as able to alter the data, which can block `NOT_CAUSED_BY_KNOWN_CHANGE`.
   - The timing check uses `effective_at`, which for a lead comes from the LLM and can be null.
4. **Trace.** `Tracer.add` takes no tokens and does not add to `llm_calls`, `tokens_in` or `tokens_out`. Add one `llm_call` step per `CallRecord`. Its tokens can be `None`, but `TraceStep` needs a number.
5. **Report format.** `Investigation` has no place for the LLM output. Add one, and make sure `reject_unknown_ids` covers its evidence IDs.
6. **Fallback report.** Write a fixed template for when the LLM is unavailable. Section 12.1 of the design promises one.
7. **API.** `/health` always returns `"llm": "off"` (`faultline/api/app.py`, line 79). It should also say `unavailable`. `/usage` (section 14.20) is not built. It needs the model and the prompt version.
8. **Shared files.** `requirements.txt`, `security/masking.py` and `docs/DOCUMENTATION.md`. Details are in the next section.

## 3. Also to do

- **Library.** Add `anthropic>=2,<3` to `requirements.txt`. 6a was checked against 2.25.0 with simulated replies. Without the library, the LLM is off.
- **Slow email pattern.** In `security/masking.py`, the email pattern takes about 4 times longer each time an unbroken run of characters doubles. 8,000 characters took about 1 second, so 100,000 would take minutes. `EvidenceLog.record` uses the same function, so **this can stall an investigation today**, with or without the LLM.
- **Missing secret patterns.** The shared `mask()` does not catch the four formats below. `faultline/llm/safety.py` does. Move `AUTHORIZATION`, `BEARER` and `NAMED_SECRET` into `masking.py`, so that saved evidence is protected too. Until then, a quote can differ from the saved evidence, because the LLM saw more text hidden.
  - `"password": "x"`
  - `DB_PASSWORD=x`
  - `aws_secret_access_key=x`
  - `Authorization: Bearer x`
- **Design updates.**
  - Section 12.2: `suggest_causes` is now `suggest_next_check`.
  - Section 12.4: add the `quote` field, and show that `suspicious_instructions` holds a quote and evidence IDs.
  - Section 16.3: names and addresses are not masked, although the table says they are.
  - Section 17.4: remove `LLM_TEMPERATURE`. Add `LLM_PROVIDER`, `LLM_EFFORT` and `LLM_TIMEOUT_SECONDS`. Use `claude-haiku-5-5` as the example for `LLM_MODEL`.
- **Choose the model.** Run `claude-haiku-5-5` and `claude-sonnet-5-6` on the same incidents and pick one from the results. Compare correct changes, invented changes, rejected answers, "LLM unavailable" results, tokens, time and cost. Include planted instructions: a fake model cannot show whether a real one resists them.

## 4. Exact settings

### Environment variables

| Variable | Needed | Value |
| --- | --- | --- |
| `LLM_ENABLED` | Yes | `true`, `1`, `yes` or `on`. Anything else, or nothing, means off |
| `LLM_PROVIDER` | Yes | `anthropic`, the only one supported |
| `LLM_MODEL` | Yes, no default | Example: `claude-haiku-5-5` |
| `LLM_API_KEY` | Yes | Secret. Never recorded |
| `LLM_EFFORT` | No | `low`, `medium` (default), `high`, `xhigh` or `max` |
| `LLM_TIMEOUT_SECONDS` | No | 30 by default. From 1 to 120 |

A missing or wrong setting turns the LLM off and gives the reason. It never stops FAULTLINE.

### Fixed in the code

| Setting | Value | Where |
| --- | --- | --- |
| Calls per investigation, retries included | 20 | `client.py` |
| LLM time per investigation, retries and pauses included | 120 seconds | `client.py` |
| Output tokens per call, thinking included | 16,000 | `client.py` |
| Longest input | 200,000 characters | `client.py` |
| Attempts per task | 2 | `client.py` |
| Pause before trying a busy provider again | 2 seconds | `client.py` |
| Retries inside the Claude library | 0, so every attempt is recorded | `client.py` |
| Most ideas in one answer | 5 | `tasks.py` |
| Unbroken text replaced with `[LONG DATA REMOVED]` | 500 characters or more | `safety.py` |
| Prompt version | `p1`. Change it whenever a prompt changes | `prompts.py` |

The API version is `2026-10-21`, set by the library. It accepts no temperature, and we found no seed setting, so both are recorded as "not supported".

### Models to compare

Prices and features are from the provider's documentation, read on 2026-12-25.

| | `claude-haiku-5-5` | `claude-sonnet-5-6` |
| --- | --- | --- |
| Price per 1M tokens, in / out | From $0.10 / $0.50, more for prompts over 100,000 tokens | $2 / $10 |
| JSON output format and effort | Yes | Yes |
| Reports `schema_enforcement_failed` | No. Our own format check covers it | Yes |
| Capitals in fixed values | Can change, so we lower-case `layer` | No difference documented |

### What is retried

| Retried once | Not retried |
| --- | --- |
| Wrong format, unknown evidence or check ID, false quote, or another failed check | Refusal |
| Cut-off answer (`max_tokens`) | Input too long for the model |
| `schema_enforcement_failed` | Any other stop reason |
| Timeout, or no connection | Bad key, bad request and other 4xx errors |
| Errors 408, 409, 429 and 5xx | An unexpected error in our own code |

## 5. Known limits

- **People's names and addresses are not masked.** They are sent to the provider as they are.
- **Some passwords are not caught:** one with no label, or with only a space after the label, such as `PASSWORD hunter2`.
- **A real evidence ID can support a wrong sentence.** We check that the ID, the quote and the numbers exist, not that the sentence means the same. Two real numbers can be swapped.
- **The instruction scan misses unusual wording.** It looks for known phrases only.
- **Harmless wording can be rejected,** such as "confidence level" in a change summary. The result is a retry, then "LLM unavailable".
- **The 30 seconds applies to each network step,** so one call can run slightly over. The next call then gets less time.
- **Answers can differ between runs,** because there is no seed or temperature. This cannot change the verdict while leads stay out of the suspects and checks.

## 6. Done when

- [ ] The verdict is the same with the LLM on and off, for the same incident
- [ ] An investigation finishes with the LLM off, unavailable and timing out
- [ ] No lead reaches the suspects or a check before our code confirms it
- [ ] Every LLM call appears in the trace with its tokens
- [ ] A planted instruction in a real call is reported and not followed
- [ ] The model is chosen from measured results, and they are written down
- [ ] `python -m pytest tests/test_llm.py` still passes (86 tests at the end of 6a)
