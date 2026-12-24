# Testing model-dependent behavior

No real model is approved yet. Until one is, follow these rules wherever behavior depends on model, speech or embedding output.

- **Tests use a fake.** The code calls the model through its adapter, and the tests swap in a deterministic fake that returns scripted responses. Include failure responses: errors, timeouts, malformed output and empty output. Tests never call a real provider.
- **Build the real evaluation dataset at the same time.** Each feature adds versioned, synthetic cases in the dataset format defined by V0-03. The format is provider-neutral, so the same cases run unchanged against a real model once one is approved (V1-07 and later baselines). Each case records its input, the expected behaviors or evidence, and its mode.
- **Keep the fake and the dataset separate.** The fake's scripted replies are test scaffolding. Do not count them as dataset ground truth, and do not tune them so the dataset passes.
- **Claim only what was tested.** Passing with the fake proves wiring, control flow and error handling. It says nothing about model quality, so state that in reviews. When the dataset has not yet been run against a real model, record that as skipped or blocked, not passed.
- **Synthetic data only.** No real candidate, employee, client or resume content goes in fakes or dataset cases.
