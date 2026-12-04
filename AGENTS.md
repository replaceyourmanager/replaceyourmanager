# ReplaceYourManager — Agent Instructions

## Project identity

ReplaceYourManager is an independent, self-funded AI workplace comedy application operated by one anonymous individual.

- Workforce: 1 FTE.
- Funding: personal.
- Availability: best effort.
- Corporate affiliation: none.
- Security and infrastructure decisions must remain proportionate to the project's size and budget.

## Engineering principles

- Prefer simple, maintainable solutions.
- Avoid unnecessary enterprise architecture.
- Preserve existing functionality and comedy quality.
- Maintain backward compatibility where practical.
- Do not introduce dependencies without justification.
- Never modify production infrastructure without explicit approval.
- Never commit or push changes without explicit approval.

## Security boundaries

- Treat user input and LLM output as untrusted data.
- Never disclose credentials, API keys or signing secrets.
- Never transmit production credentials to external services.
- Protect the creator's personal identity.
- Do not inspect unrelated repositories or personal files.
- Use synthetic credentials and temporary databases for security tests.

## Financial security

The application uses a personally funded AI budget.

Denial of Wallet and unrestricted resource consumption are primary business risks.

- Never invoke production LiteLLM during automated testing.
- Use mocked AI providers by default.
- Never increase AI budgets automatically.
- Never purchase credits.
- Never perform uncontrolled load testing.
- Evaluate the financial impact of architectural changes.

## Security audit mode

When performing an audit:

- Use evidence-based findings.
- Distinguish confirmed vulnerabilities from hypotheses.
- Include affected files and line numbers.
- Use isolated local test environments.
- Document business impact and practical remediation.
- Do not modify application source code until remediation is explicitly approved.
- Keep tests under `tests/`, with fake providers and temporary databases.

## Documentation

Write code, comments, technical documentation and security reports in English.

Document assumptions, limitations, unexecuted tests and unresolved risks.

## Product philosophy

Comedy first. Security by design. Privacy by design.

The fictional organisation may be dysfunctional. The application must not be.

One human. Limited budget. Zero meetings.
