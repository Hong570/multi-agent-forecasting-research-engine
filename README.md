# Multi-Agent Forecasting & Evidence-Audited Research Engine

A working prototype for structured probabilistic forecasting with multiple independent AI forecasters, deterministic data checks, web evidence retrieval, red-team critique, and second-round probability updates.

## What it does

The system treats forecasting as a staged research workflow rather than a single LLM answer:

1. **Independent first-round forecasts** from eight role-specialized agents.
2. **Problem decomposition and base-rate reasoning** to expose assumptions and comparable historical frequencies.
3. **Red-team challenge** to identify hidden assumptions, failure paths, anchoring, and false consensus.
4. **Deterministic Python data layer** for reproducible calculations instead of relying on model arithmetic or memory.
5. **Web research and source collection** for external evidence.
6. **Evidence audit** to distinguish facts, assumptions, inferences, weak sources, and unresolved questions.
7. **Anonymous disagreement summary** so agents can update without simply copying named peers.
8. **Second-round probability update and aggregation** with explicit tracking of how evidence changes the distribution.

## Why this is useful

The output is designed to be an **auditable decision artifact**, not just generated prose. A run can expose individual probability estimates, disagreement, the factual questions driving disagreement, deterministic calculations, evidence, red-team objections, probability revisions, and remaining uncertainties.

Potential applications include market intelligence, strategic research, geopolitical/event forecasting, technology monitoring, risk analysis, and internal decision-support workflows.

## Example run

The included `sample_forecast_output.txt` asks whether Binance BTCUSDT would experience at least one complete UTC day with a close-to-close decline greater than 5% during a specified seven-day window.

In the first round, eight forecasters produced a wide probability distribution. The system then identified that much of the disagreement came from a **testable empirical question: the historical frequency of >5% daily declines**. It used deterministic market-data calculations and external evidence to challenge unsupported base-rate assumptions before the second update round.

This illustrates the intended workflow: disagreement is converted into research questions, evidence is gathered, and probabilities are revised rather than merely averaged.

## Files

- `team_config_sanitized.json` — sanitized multi-agent team configuration.
- `V2.1_scheduler_safe.py` — orchestration and research pipeline; API credentials are loaded from environment variables.
- `sample_forecast_output.txt` — example end-to-end run.

## Security

No API keys are included in this package. Configure credentials through environment variables such as `DEEPSEEK_API_KEY`. Never commit production secrets to a public repository.

## Current limitations

This is a prototype, not a validated forecasting product.

- It does **not yet claim superior predictive accuracy**.
- Historical backtesting and calibration metrics (for example Brier score) still need to be added.
- The example run is relatively token-intensive, so production use would require routing, caching, model selection, and other cost controls.
- Web evidence quality remains dependent on source availability and retrieval quality.

## Next engineering steps

1. Build an automated historical question-resolution and backtesting harness.
2. Track Brier score / log score by agent role and aggregation method.
3. Add model-cost and latency telemetry.
4. Cache deterministic data and retrieved evidence across agents.
5. Compare multi-agent performance against a single-agent baseline.
6. Add configurable domain templates for market intelligence and strategic research.

## Commercial pilot — US$300 fixed

I am offering a limited fixed-scope pilot for teams that have a concrete forecasting, market-intelligence, risk, or strategic-research question.

**Scope:** one clearly defined real-world question.

**Target turnaround:** within 3 days after the question and required context/data are agreed.

**Deliverables:**

- structured probabilistic forecast or decision-oriented research conclusion;
- independent multi-agent first-pass judgments;
- disagreement and assumption map;
- base-rate and deterministic data checks where applicable;
- web evidence trail and source-quality audit;
- red-team challenge and failure-mode analysis;
- second-round probability updates and aggregate result;
- concise uncertainty and unresolved-evidence summary.

**Pilot price:** **US$300 fixed** for the scoped evaluation above. Larger data-integration, automation, or production-engineering work is quoted separately.

This is an experimental research workflow, not financial, legal, medical, or other regulated professional advice, and the pilot does not claim guaranteed predictive accuracy.

For a pilot inquiry, open a GitHub issue with a short description of the question and the decision it is intended to support.
