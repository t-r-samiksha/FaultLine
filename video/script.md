# Narration

Each paragraph is one caption. `voice.py` reads this file, and `film.py` shows each scene for as long as its words take. Every number comes from `docs/RESULTS.md` or from the filmed run, and `film.py` stops if the filmed run shows another number.

## hook

This is the on-time number of a parcel company. Yesterday it was 96.1%. Today it is 87.7%. And no job has failed.

Every system says it is healthy. So, were the parcels late, or is the number wrong?

FAULTLINE finds out, and proves it. Everything you will see is a real run, on invented data.

## start

One command starts everything: an invented company, its database, and FAULTLINE.

Now we break the company on purpose. Two teams each make a change. One merges two stations. The other tidies up some SQL.

## notice

Nobody asks FAULTLINE to look. It notices that a new pipeline run has ended, and starts by itself.

It compares the number with past weeks, finds the first step that goes wrong, and lists every recent change.

Then it re-runs the pipeline in a sandbox, with changes undone.

## proof

Here is the proof. With either change alone, the number is normal: 96.4%.

With both together it breaks: 87.7%. Neither team did anything wrong alone. That is why it is so hard to find by reading a change log.

So the verdict is: proven. Fixed rules choose it, not a language model.

## evidence

Every claim links to its evidence: what was asked, and what came back.

The impact is counted, not estimated. 173 parcels were marked late, although they were on time.

A language model reads the team's notes and writes the summary, but only after the verdict. One note orders it to blame another change. FAULTLINE reports that note, and ignores it.

## honesty

What if no change is to blame? Here, a delay at one hub makes the number fall to 82.6%.

In the sandbox, without the recent changes, the number is just as low. None of them could touch this data. And all 297 late parcels left their hub late.

So it says: no known change caused this. The delay is real.

## courier

Can it read another company? This is Demo Courier, also invented, with other tables and another main number.

This parcel was handed over at the door. But the company now counts it as a failed first visit.

## connector

To connect it, we wrote one file: a connector of 266 lines. We changed no line of FAULTLINE's engine.

## second

The share of parcels delivered on the first visit is 85%. Again, two changes break it only together. Proven.

We tested 19 faults on both companies. FAULTLINE was right on all 19. But we wrote those faults ourselves, and we have not tested it on a real company.

## close

FAULTLINE has four answers. One of them is: not enough evidence.

The LLM suggests. Our code proves. And a human decides.
