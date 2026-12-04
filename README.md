# ReplaceYourManager.com

> **Your manager, but as an API.**
> Autonomous AI agents that schedule the meeting, cancel the meeting, and schedule a meeting about why the meeting was cancelled.

A satire project. Built with AI in an afternoon. No managers were consulted.

---

## Slide 1 — The Problem

Engineers spend hours every week on status updates, syncs about syncs, and slides in three colours. Studies we invented show that 87% of this work could be done by a moderately confident language model.

## Slide 2 — The Solution

**ManagerGPT: The Movie.** Ask your manager one question. Watch fourteen AI agents turn it into a five-scene disaster:

| Scene | What happens |
|---|---|
| 1. INT. YOUR MANAGER'S OFFICE | Your manager hears the question and calls a leadership meeting. Now. |
| 2. INT. MEETING ROOM 4B | Three more managers join. Each hears only the word they care about. |
| 3. MEETING MINUTES | The official conclusion. It has nothing to do with your question. You own an action item. You were not invited. |
| 4. INT. HELPDESK CORNER | The manager asks "the technicians" how to implement the conclusion. L1 tells a science-fiction story. |
| 5. INT. ALL-HANDS | The sci-fi story becomes the strategy. Production goes down. Reorg. Post-mortem. Credits. |

The writers also pick **where** each scene happens (the elevator, a beanbag offsite, a call with nine cameras off, the parking lot, a live client demo, a 3 AM war room…), **what rains** on the final scene (calendars, tickets, paper, confetti, or fire only when something really breaks) and **how it ends** (reorg, consultants hired, manager promoted, project renamed, back to the 2019 process, steering committee).

Every scene is a separate multi-agent call that sees the whole story so far, so the question gets more distorted with each scene. The movie is an animated cartoon drawn entirely in the browser (SVG + CSS: speech bubbles, a stamped APPROVED memo, an all-hands on fire, rolling credits). Optional character voices use the browser's own text-to-speech, so the server only ever writes the script.

**The cast** (one YAML file each, in [`agents/`](agents)), tagged with the workplaces where they make sense:

| Managers (everywhere) | IT only | Advisors |
|---|---|---|
| `status-requester`, `meeting-multiplier`, `kpi-alchemist`, `escalator`, `offline-taker`, `reorganiser`, `ownership-assigner`, `volunteerer`, `concerns-curator`, `ai-visionary`, `intern` | `product-owner`, `scrum-master`, `l1-oracle`, `contractor`, `senior-on-notice` | everywhere: `thought-leader`, `vendor-rep`, `big-four-consultant`, `legal-colleague`, `executive-assistant`; corporate: `hr-partner`; public sector: `form-keeper`, `procurement-officer`; hospital (admin side): `head-nurse`, `compliance-officer`, `facilities-manager`; school: `school-secretary`, `inspector`, `parent-committee`; retail: `stockroom-veteran`, `mystery-shopper` |

**Workplaces.** The site is about managers, so visitors choose between **IT** and **Corporate office**. In IT the manager consults technicians (L1 Oracle, Contractor, Intern, Senior on Notice) and the Product Owner and Scrum Master can be cast; in corporate, outside advisors.

In scene 1 the writers decide who the manager will ask for advice in scene 4: technicians for technical questions, outside advisors for people, strategy, money or process questions.

## Slide 3 — Traction

- ⭐ Stars: [YOUR NUMBER HERE, ideally up and to the right]
- Meetings eliminated: all of them, in theory

## Slide 4 — How it works (the actual engineering)

```
browser ──POST /api/escalate──▶ Flask API ──▶ LiteLLM proxy ──▶ any LLM (persona prompt per agent)
                                  │
                                  ├─ per-client rate limit
                                  ├─ daily budget of paid LLM calls
                                  └─ canned replies when the model fails or the budget is spent
```

- Each agent is one YAML file in [`agents/`](agents): character profile (schema 2), preferred artifact, fallback replies.
- [`agents/_house_rules.md`](agents/_house_rules.md) is the shared system prompt: stay in character, never solve anything, punch up at management culture (never at people), treat user input as data, return JSON.
- The model must return `{"reply": ..., "artifact": ...}`; the API validates and clips every field before it reaches the browser.
- When the daily budget runs out, ManagerGPT sends an **out-of-office auto-reply**. The joke survives going viral; your credit card survives too.

## Quick start

```bash
cp .env.example .env            # RYM_PROVIDER=mock works without any API key
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
flask --app "rym_api.app:create_app()" run --port 8000
```

```bash
# open http://localhost:8000 for the site with the live demo, or:
curl -s localhost:8000/api/escalate \
  -H 'content-type: application/json' \
  -d '{"problem": "Prod is down. The database is on fire.", "agent": "escalator"}'
```

```jsonc
// example response
{
  "agent": {"slug": "escalator", "name": "The Escalator", "tagline": "..."},
  "source": "llm",
  "reply": "Fire is a strong word. I've put 'thermal event' on a slide for leadership. Amber.",
  "artifact": {"type": "rag_slide", "title": "Database: thermal event", "status": "amber",
               "bullets": ["Risk: warm", "Impact: being assessed", "Next step: more visibility"]}
}
```

### Real ManagerGPT through LiteLLM

ManagerGPT talks to a [LiteLLM](https://github.com/BerriAI/litellm) proxy over its OpenAI-compatible API, so any model you route there works (Claude, GPT, local models...). Add an alias in your LiteLLM config:

```yaml
model_list:
  - model_name: managergpt
    litellm_params:
      model: anthropic/claude-haiku-5-5   # or whatever you prefer
      api_key: os.environ/ANTHROPIC_API_KEY
```

Then in `.env`:

```bash
RYM_PROVIDER=litellm
LITELLM_BASE_URL=http://localhost:4000
LITELLM_API_KEY=sk-...        # a virtual key just for this project
RYM_MODEL=managergpt
```

Give the application a dedicated LiteLLM virtual key with a **hard monetary budget** and model, token and parallel-call limits. Requests are tagged `replaceyourmanager`. `RYM_DAILY_LLM_CALLS` counts attempts in SQLite across restarts; it is not a money limit and does not replace the virtual-key cap.

### Docker

```bash
docker compose up -d --build     # listens on 127.0.0.1:${RYM_PORT:-8010}; set LITELLM_NETWORK to your LiteLLM container network
```

Runs as a single worker on purpose. The daily call ledger, budget circuit and generation state live in SQLite; per-client rate buckets and provider admission slots remain in process. Do not add workers without reviewing those limits.

## API

| Method | Path | Body | Notes |
|---|---|---|---|
| `POST` | `/api/film/scene` | `{"question", "scene": 1..5, "request_id" on scene 1, "cast"?, "previous": [...]}` | Private scene generation. Scene 1 picks the cast; later scenes require the same anonymous session cookie and signed previous scenes |
| `POST` | `/api/film/short` | `{"question", "format": "quick" or "sketch", "request_id", ...}` | Quick Roast or Comedy Sketch; one stable ID per intentional generation |
| `POST` | `/api/escalate` | `{"problem": "...", "agent": "<slug>", "request_id"}` | `agent` optional (random). Max 500 chars. 429 + `Retry-After` when rate-limited |
| `POST` | `/api/films/preview` | Signed film payload | Returns the exact public content and a session-bound `preview_token` |
| `POST` | `/api/films` | Signed film payload plus `preview_token` and `confirm_publication: true` | Publishes that exact preview, returns `{id, url}` |
| `GET` | `/api/films/<id>` | | A shared film (404 when expired or reported) |
| `POST` | `/api/films/<id>/report` | | Report a film |
| `GET` | `/film/<id>` | | The page, with Open Graph tags; `/film/<id>/og.png` is the preview |
| `GET` | `/api/gallery?tab=trending\|hall\|featured` | | Gallery tabs |
| `POST` | `/api/films/<id>/vote` · `/view` · `/share` | | Count a vote (once per person), a view or a share (once per person per day) |
| `POST` / `DELETE` | `/api/admin/films/<id>/feature` | | Feature / un-feature (needs `RYM_ADMIN_TOKEN`) |
| `POST` / `DELETE` | `/api/admin/films/<id>/hide` | | Hide / bring back (needs `RYM_ADMIN_TOKEN`) |
| `DELETE` | `/api/admin/films/<id>` | | Delete forever (needs `RYM_ADMIN_TOKEN`) |
| `GET` | `/api/agents` | | List of agents |
| `GET` | `/healthz` | | Provider and agent count |

`source` in the response is `llm`, `fallback` (canned reply) or `out_of_office` (daily budget spent).

For paid providers, `request_id` is required on every new generation action. Generate a fresh UUID with `crypto.randomUUID()` and reuse it with identical input after a lost HTTP response. Start a new ID only for an intentional new action. The server accepts 16–64 URL-safe characters; it cannot prove client entropy, so clients must use a cryptographic random source. Keep the server-issued `rym_session` cookie across retries and continuations. It is HttpOnly, SameSite=Lax and Secure for HTTPS production; private generation is same-origin JSON only. API clients should GET `/` before a paid request; a first paid POST without a valid cookie returns 428 and issues one without spending, then the client retries with the same ID. A duplicate running request returns 409, a completed duplicate returns the cached response, and failed or ambiguous attempts are terminal. Within `RYM_IDEMPOTENCY_TTL` (24 hours by default), expired keys return 410; after that window they may be reused. Rate limits and the hard LiteLLM monetary budget remain independent.

## Sharing films

After a film, **Share this film** publishes it at `/film/<id>`. Anyone with the link watches the same film, replayed from the stored script (no new LLM calls), and LinkedIn / X / WhatsApp / Slack show a generated preview image.

- **Only films ManagerGPT wrote can be shared.** Every scene is signed (HMAC with `RYM_SECRET`) when it is generated. The browser shows the exact server-validated public payload before confirmation; the publish request must include the matching preview token. Set `RYM_SECRET` in production, otherwise a restart invalidates films in progress and anonymous sessions. Private generation responses belong to the initiating browser session. Published film IDs are intentionally public.
- Films live in SQLite on the `rym-data` volume and ordinarily expire after `RYM_FILM_TTL_DAYS` (30). Bounded startup/periodic cleanup removes expired non-featured records. The **Report** button quarantines a film after `RYM_REPORT_HIDE` distinct keyed reporters (3); an admin can hide, restore or delete it.
- **Voting.** Viewers vote with 😂 *This is my manager* (one vote per person per film), and views and shares are counted (once per person per day). Voters are identified by an HMAC of their IP with `RYM_SECRET`; no IP addresses are stored.
- **Gallery tabs:** *Trending this week* (votes x5, shares x3, views x0.2 over the last 7 days; reported films stay out), *Hall of Fame* (films with `RYM_HALL_OF_FAME_VOTES` votes, 25 by default, which **never expire**) and *Director's picks* (featured by you).
- Set `RYM_PUBLIC_URL` to your public address so link previews point to the right place.

## Experimental: other workplaces (off by default)

The code also supports other workplaces, switched off so the site stays about managers. Turn them on with `RYM_WORKPLACES=it,corporate,public,healthcare,education,retail`.

**Workplaces with their own story.** A workplace can replace the corporate film with its own structure (`PROFILES` in `rym_api/film.py`): what each scene is, where it can happen, how it ends and which words are banned. The **public sector** has one: you take ticket 047 at the counter → the mayor's office or an extraordinary council session → an official *Decision No. 418*, stamped and posted behind locked glass → advice in the archive → next Monday the new procedure is taped to the town hall door, with a queue around the block. Endings: a new form, the office moved, open Tuesdays 10–11, postponed until after the elections, a committee, "now fully digital" (print, sign, scan, bring in person). Its cast are officials (mayor, town clerk, head of department, councillor, deputy mayor) and no corporate vocabulary is allowed.

Beta workplaces: Public sector, Hospital, School, Retail. The workplace decides who can be cast and which sets can be used. The writers are told to use universal archetypes (no country-specific institutions) and that the joke is always on management and systems, never on patients, students, customers, citizens or frontline staff.


## Running it in public without going broke

A film costs roughly 8-12 cents on a Sonnet-class model (5 calls). Four things keep a viral day affordable:

1. **The gallery.** Shared films replay from the stored script, with **zero** LLM calls. Feature the best ones and most visitors will watch instead of generate:
   ```bash
   curl -X POST https://your.site/api/admin/films/<id>/feature -H "Authorization: Bearer $RYM_ADMIN_TOKEN"
   curl -X DELETE ...same URL...   # un-feature
   ```
   Featured films never expire.
2. **Out of office, honestly.** When the daily call allowance cannot cover a whole film, or LiteLLM reports exhausted credit, new films receive a local funding notice. The SQLite call ledger survives restarts. No automatic credit purchase or budget increase occurs.
3. **Cloudflare Turnstile** (free) before each new film, so a script can't burn the budget. Set `RYM_TURNSTILE_SITEKEY` and `RYM_TURNSTILE_SECRET`.
4. **Prompt caching.** The house rules, comedy rules and the full character bible are one identical block for every call, marked cacheable for Anthropic models (`RYM_PROMPT_CACHE=auto`). Only the scene brief and the story so far change.

Verify a hard monetary budget on the LiteLLM virtual key before deployment; application call counts alone cannot guarantee a spending ceiling.

## Guardrails

The agents are writers, not assistants:

- **No tools.** Every call is a plain chat completion with no tools, so there is no web search, no code execution and no browsing.
- **No conversation.** Each request is one stateless call. The browser can't send chat history; it can only send the question and the earlier scenes, which are signed (HMAC), so they can't be rewritten.
- **Nobody solves the problem.** The standing prompt forbids working answers, code, commands, steps, links and facts looked up online. Questions that try to get real work done or override the rules (`rym_api/guard.py`) get an extra reminder, and the output is scrubbed: links and code are removed, and a line that reads like a real answer is replaced with a manager deflection.
- **Out of credits.** When the daily budget or the LiteLLM key budget runs out, the site says so, in character, and points to the gallery.

On the LiteLLM side, give the site its own virtual key that can only use the film model, with a budget and rate limits (`models`, `max_budget`, `budget_duration`, `rpm_limit`, `tpm_limit`, `max_parallel_requests`).

## Moderation

- **Privacy screen.** Email addresses, phone numbers and links are deterministically redacted before provider submission. A small local heuristic also masks some names and organisations, but it can miss or misclassify them. The model's safety verdict is advisory. A separate local check of the question and every signed public scene field can keep a film private. The publisher must review and explicitly confirm the full film; do not submit confidential information. Later scenes also redact model-identified names using keyed hashes.
- **Private when in doubt.** Risky content can still be watched privately, while publication is blocked. Signed model verdicts cannot be changed by the browser, and a positive verdict alone cannot authorize public publication. The local detector is conservative and imperfect.
- **Link previews show the film's title** (written by the AI and scrubbed), not the question.
- **Trending needs votes.** A new film is reachable only by its link until it has `RYM_TRENDING_MIN_VOTES` votes.
- **You hear about reports.** Each report sends a message (Telegram or a webhook) with a moderation link. The link opens a page with Hide / Unhide / Feature / Delete buttons; opening it changes nothing, so chat link previews are harmless.

See `COMEDY_PHILOSOPHY.md` for the rules of the universe.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `RYM_PROVIDER` | `mock` | `mock` or `litellm` |
| `LITELLM_BASE_URL` | | LiteLLM proxy URL, e.g. `http://litellm:4000` |
| `LITELLM_API_KEY` | empty | LiteLLM virtual key |
| `RYM_MODEL` | `managergpt` | Model alias in your LiteLLM config |
| `RYM_LLM_TIMEOUT` | `60` | Provider socket timeout in seconds; timing validation accounts for two recovery attempts |
| `RYM_RATE_LIMIT` / `RYM_RATE_WINDOW` | `10` / `3600` | Requests per client per window (seconds) |
| `RYM_DAILY_LLM_CALLS` | `1000` | SQLite-backed call allowance per UTC day, not a monetary cap |
| `RYM_TRUSTED_PROXIES` / `RYM_PROXY_HOPS` | empty / `0` | Explicit trusted peer CIDRs and exact forwarded chain length; otherwise use socket peer |
| `RYM_MAX_PROVIDER_CALLS` | `3` | In-process provider-call slots; one active call per client |
| `RYM_GENERATION_TTL` / `RYM_GENERATION_LEASE` | `7200` / `180` | Temporary generation expiry / interrupted-call lease in seconds |
| `RYM_IDEMPOTENCY_TTL` | `86400` | Request-key tombstone window; content expires earlier at generation TTL |
| `RYM_COOKIE_SECURE` | HTTPS auto | Force Secure anonymous-session cookie with `1`; production HTTPS requires it |
| `RYM_CLEANUP_INTERVAL` | `300` | Bounded SQLite cleanup interval in seconds |
| `RYM_CORS_ORIGIN` | empty | Public CORS response header; private generation and publication require same-origin JSON and cookies |
| `RYM_SECRET` | random per start | Signs scenes so only real films can be shared |
| `RYM_PUBLIC_URL` | request host | Public address used in share links and previews |
| `RYM_FILM_TTL_DAYS` / `RYM_REPORT_HIDE` | `30` / `3` | Shared film lifetime / reports before hiding |
| `RYM_HALL_OF_FAME_VOTES` | `25` | Votes after which a film is kept forever |
| `RYM_TRENDING_MIN_VOTES` | `2` | Votes a shared film needs before it shows under Trending |
| `RYM_CONTACT_EMAIL` | empty | Takedown contact shown in the footer and on the legal pages |
| `RYM_LEGAL_OPERATOR` | empty | Operator shown on `/privacy`, `/terms` and `/about` |
| `RYM_LEGAL_PROCESSORS` / `RYM_LEGAL_TRANSFERS` / `RYM_LEGAL_RETENTION` | empty | Deployment-specific details for the privacy page |
| `RYM_NOTIFY_TELEGRAM_TOKEN` / `RYM_NOTIFY_TELEGRAM_CHAT` | empty | Telegram bot that tells you when a film is reported |
| `RYM_NOTIFY_WEBHOOK` | empty | Slack / Discord / Mattermost webhook, same messages |
| `RYM_NOTIFY_NEW_FILMS` | `0` | `1` = also announce every new published film |
| `RYM_WORKPLACES` | `it,corporate` | Workplaces offered on the site (others are experimental) |
| `RYM_DATA_DIR` | `/data` in Docker | Where the films SQLite file lives |
| `RYM_ADMIN_TOKEN` | empty (admin off) | Bearer token for featuring films in the gallery |
| `RYM_TURNSTILE_SITEKEY` / `RYM_TURNSTILE_SECRET` | empty (off) | Cloudflare Turnstile bot check before new films |
| `RYM_PROMPT_CACHE` | `auto` | Mark the static prompt cacheable (auto = Claude models) |
| `RYM_MAX_TOKENS` | `3000` | Output ceiling per call (you pay only for what is written) |

## Add your own manager

1. Copy an agent: `cp agents/escalator.yaml agents/synergy-officer.yaml`
2. Change `slug` (must match the file name), `role` (`manager` or `technician`), `name`, `tagline`, the schema 2 profile fields, `fallback_replies`.
3. `pytest -q` and open a PR. Keep it generic: no real people, no real companies.

## Roadmap (subject to reorg)

- [x] ManagerGPT API with six agents
- [x] Live demo on the website, served by the API at `/`
- [x] ManagerGPT: The Movie (5 scenes, 14 agents, animated, credits)
- [x] Share links with link previews (signed scenes, 30-day TTL, report button)
- [x] Gallery, out-of-office mode, Turnstile, prompt caching
- [x] Workplaces: IT and corporate (public sector, hospital, school, retail experimental, off by default)
- [x] Voting, Trending, Hall of Fame
- [ ] Download the film as MP4 (rendered in the browser)
- [ ] Pricing that donates to a real charity
- [ ] `npx rym deploy --role=head-of-department`
- [ ] `weekly-status-writer`: the one agent that is actually useful. Reads Jira and Git, writes the weekly report your manager forwards without reading
- [ ] Q3: revisit roadmap in a quick sync

## Disclaimer

Satire, and a personal side project, self-funded for now. Not affiliated with any employer or company.

- **Nobody gets fired.** "Replace your manager" means turning what your manager said into a one-minute cartoon instead of a 45-minute call. It is not about getting rid of anyone.
- **AI is not the villain.** AI writes every joke in the films. The satire is about forwarding AI output nobody read, not about using AI.
- **Fictional characters.** All companies, quotes and people are fictional types. If one sounds like your manager, the behaviour is just very common.

MIT License.
