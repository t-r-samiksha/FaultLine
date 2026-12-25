# Narration

Each paragraph is said in one go. `voice.py` reads this file, and `film.py` shows each scene for as long as its words take. A value in {braces} comes from `values.json`. The film stops if the filmed run shows another value.

## problem

This parcel was promised by twelve o'clock. It arrived at {time}. So it was on time.

But the company's system says: late.

And it is not the only one. Today, {wrongly_late} parcels have the same problem.

## alert

The company gets an alert. On-time delivery has dropped from about {normal} to {bad} percent.

But every job is green. Nothing has crashed.

So, are the parcels really late? Or is the number wrong?

## cause

Here is what nobody can see yet. One team joined two stations into one, with a new code.

That was fine, because a small lookup still connected the new code to the old one.

Then another team tidied up some code, and removed that lookup. That also looked fine.

But together, the new station lost its promise of twelve o'clock. The system used its standard time instead: half past ten.

So parcels that were on time were marked late.

## without

Without FAULTLINE, an engineer has to search by hand. There are {changes} recent changes.

They check the station change. Alone, it is fine. They check the code change. Alone, it is fine too.

Each team says: it was not us. And both are right. It is easy to blame the wrong change.

## with

With FAULTLINE, the search starts by itself. First, it checks that today is really unusual.

Then it follows the number back, step by step, to the first place where it goes wrong.

And it lists everything that changed.

## proof

Now the important part. FAULTLINE does not guess. It makes a safe copy, called a sandbox, and runs the work again with changes switched off. The real system is never touched.

Without both changes: normal. With only the first: normal. With only the second: normal.

With both: the number breaks. That is proof.

## evidence

It counts exactly which parcels were affected. And every statement links to its evidence, so anyone can check it.

The AI reads the team's messages, and explains the result in plain words. One message even tries to trick it, and orders it to blame something else. FAULTLINE reports that message, and does not follow it.

## unsure

Sometimes the first search is not enough. Here, one change was made {days} days ago, and caused no harm until today.

FAULTLINE says: I do not know yet. The AI suggests a check: an older change from a team message. That was not it.

Then our code tests the other older changes, and finds the cause.

## real

And if the parcels really are late, for example after a storm, it says that too. It does not invent someone to blame.

## fix

Back to our late parcels. FAULTLINE also suggests a fix, and tests it first.

This other fix makes the number look good, but hides {hidden} parcels that really were late. So it is rejected.

A person reads the result, and decides. The company applies the fix itself.

The number recovers. And our parcel is on time again.

## connect

How does a company connect it? Three steps. One: give FAULTLINE a login that can only read.

Two: add one small file, called a connector. It says where the numbers and the changes are. Three: start it.

It checks the connection, and says what it can and cannot prove. Today, it works with systems that use PostgreSQL and SQL.

## close

Without FAULTLINE: search by hand, guess, and hope. With it: find, prove, test the fix, and a person decides.

We tested it on {incidents} problems. It gave the right answer in {right}. The AI on its own: {llm_right}.

The AI suggests. Our code proves. And a human decides. This is FAULTLINE.
