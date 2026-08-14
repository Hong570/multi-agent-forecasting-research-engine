# US$300 Commercial Pilot — Example Deliverable Structure

This document shows what a fixed-scope pilot is intended to produce for one clearly defined forecasting, market-intelligence, risk, or strategic-research question.

## 1. Decision question

A precise question with explicit resolution criteria, time horizon, and the decision it is intended to support.

## 2. Initial independent forecasts

Multiple role-specialized agents provide independent first-pass probabilities or judgments before seeing peer answers.

Example format:

| Forecaster role | Initial probability | Main rationale |
|---|---:|---|
| Base-rate analyst | 28% | Historical frequency and comparable cases |
| Domain analyst | 42% | Current domain-specific evidence |
| Skeptic / red-team | 18% | Failure paths and missing assumptions |
| Trend analyst | 35% | Recent directional evidence |

## 3. Disagreement and assumption map

The system identifies the factual and causal assumptions responsible for the largest forecast differences.

Typical output:

- disputed base rate;
- uncertain causal mechanism;
- missing market / operational data;
- source conflict;
- timing uncertainty;
- hidden dependency between apparently separate pieces of evidence.

## 4. Deterministic checks

Where applicable, Python or another reproducible data layer is used for calculations that should not rely on model memory or arithmetic.

Examples:

- historical event frequency;
- price / volume change calculations;
- scenario arithmetic;
- threshold checks;
- simple statistical summaries.

## 5. Evidence trail and source audit

Relevant external evidence is gathered and separated into:

- confirmed facts;
- weak / indirect evidence;
- assumptions;
- model inference;
- unresolved questions.

Sources are recorded so the client can inspect the evidence independently.

## 6. Red-team challenge

A dedicated adversarial pass asks:

- What would make the current conclusion wrong?
- Which assumptions are doing too much work?
- Is the apparent consensus caused by shared evidence or shared bias?
- What important alternative scenario has been underweighted?
- What evidence would most strongly change the forecast?

## 7. Second-round update

Forecasters receive an anonymized summary of the evidence and disagreement, then update independently.

Example format:

| Forecaster role | Round 1 | Round 2 | Change driver |
|---|---:|---:|---|
| Base-rate analyst | 28% | 19% | Deterministic historical frequency check |
| Domain analyst | 42% | 31% | New primary-source evidence |
| Skeptic / red-team | 18% | 16% | No major change |
| Trend analyst | 35% | 24% | Recent trend weaker than initially assumed |

## 8. Aggregate conclusion

The final output includes:

- aggregate probability or decision-oriented conclusion;
- central case;
- strongest upside / downside scenario;
- major remaining uncertainty;
- evidence that would justify a future update.

## 9. Executive summary

A concise client-facing summary answering:

1. What is the current best estimate?
2. Why?
3. What could make it wrong?
4. What should be monitored next?

## Fixed-scope pilot terms

- **Price:** US$300 fixed.
- **Scope:** one bounded real-world question.
- **Target turnaround:** within 3 days after scope and required context/data are agreed.
- **Included:** research workflow, evidence audit, red-team analysis, probability update, and concise final report.
- **Not included:** production integration, large proprietary datasets, ongoing monitoring, custom front-end development, or regulated professional advice.

For a pilot inquiry, open a GitHub issue describing the question and the decision it is intended to support.
