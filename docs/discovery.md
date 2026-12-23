# Discovery notes

**This is a synthetic scenario.** Corvanet is an invented broadband provider. There was no real customer, no interviews and no real call data. Everything below is an assumption I wrote down to scope the build. In a real engagement, each line would be checked with the support team in the first week.

## Who calls (assumed)

- Home broadband customers whose internet just stopped. They want to know two things: is it a known outage, and when will it be back.
- Customers with a bill question. Often a price change they did not expect.
- Customers who need a technician because the fault is in their home, not in the network.
- Callers speak English, Spanish or Hindi. Hindi speakers often mix in English words. A recognizer may return Hindi in Devanagari or in Latin letters.
- A share of callers is upset before the call starts. Some will ask for a person at once.

## What the support team does today during an outage (assumed)

1. A network fault starts. Calls rise within minutes.
2. Agents answer the same question many times: "Is there an outage in my area?"
3. The queue grows. Callers with other problems (billing, a booked visit) wait behind outage callers.
4. Spanish and Hindi callers wait longer, because fewer agents speak those languages.
5. A supervisor may record a notice on the phone menu. It is usually in one language and goes stale.
6. After the outage, agents handle a second wave: bill credits and technician visits.

## What the agent should take off their plate

- Outage status by area or account, in the caller's language.
- Bill explanation after a PIN check.
- Technician booking with a confirmation step.
- A clean handoff with a summary, so the human does not ask the caller to repeat everything.

## What it should not do

- Promise credits or refunds.
- Cancel or change plans.
- Keep an upset caller away from a person.

## Success metrics (to be measured, no values exist yet)

| Metric | How to measure | Status |
|---|---|---|
| Share of outage calls answered without a human | Call outcome field per call | Not yet run on real calls |
| Turn latency, p95, against the 1500 ms budget | Per-stage timings from the pipeline | Measured with synthetic voices on one Mac: docs/benchmarks.md |
| Wait time for Spanish and Hindi callers versus English | Queue data from telephony | Not yet run |
| Handoff quality | Human agents rate the summary as usable or not | Not yet run |
| Wrong actions (bill read to an unverified caller, unconfirmed booking) | Tool log audit. Target is zero. | Enforced in code and tests. Not yet audited on real calls. |
| Cost per call | Cost tracker with the owner's real unit prices | Placeholder prices only |

## Assumptions to confirm

- The provider has an outage status source the agent can query by area.
- A PIN is an acceptable identity check for reading a bill. This may need legal review.
- Technician slots can be booked through an API with a uniqueness guarantee.
- Call recordings or transcripts exist and can be used to build a real eval set.
- The telephony platform can stream audio to a service and transfer a call with attached notes.

## Questions for the first meeting

1. Which three call reasons make up most of the outage-day volume?
2. What does an agent need on screen to take over a call without asking again?
3. Which languages are in demand, and at what hours?
4. Who can turn the agent off, and how fast must that work?
