# Ridgeline Quote Approvals

## Repository

https://github.com/juanpajedrez/fullstack-fde-sl-practice

## How to Run

You need [uv](https://docs.astral.sh/uv/). Run everything from the repository root.

**1. Install, and create a signing secret**

```bash
uv sync
cp .env.example .env
uv run python -c "import secrets; print(secrets.token_hex(32))"   # paste into AUTH_SECRET in .env
```

**2. Start the mock stock API** in its own terminal (port 8080)

```bash
uv run python data/mock_stock_api.py
```

**3. Process the sample drafts.** This writes `outputs/routing_results.json` and saves the quotes in `var/quotes.db`.

```bash
uv run fullstack-fde-sl-practice process
```

**4. Start the service.** Interactive docs are at http://localhost:8000/docs.

```bash
uv run fullstack-fde-sl-practice serve
```

**5. Make a decision** (bash)

```bash
curl localhost:8000/quotes
TOKEN=$(uv run fullstack-fde-sl-practice token S01)
curl -X POST localhost:8000/quotes/DQ-24101/approve -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"comment": "Checked"}'
```

In PowerShell:

```powershell
$token = uv run fullstack-fde-sl-practice token S01
Invoke-RestMethod -Method Post localhost:8000/quotes/DQ-24101/approve -Headers @{Authorization = "Bearer $token"}
```

**6. Run the tests.** They don't need the mock API.

```bash
uv run pytest
```

Drafts that were already processed keep their stored result and decisions. To start over, delete `var/quotes.db`.

**Notebooks:** `uv run jupyter lab notebooks` opens a walkthrough of each step. They use a temporary database and don't need the mock API.

| Endpoint | Access | Result |
|---|---|---|
| `GET /quotes` | open | every quote, its state, and who it is waiting for |
| `GET /quotes/{id}` | open | prices, stock, flags, routing reason, audit log |
| `POST /quotes/{id}/approve` | the assigned person | moves to the approver, or to approved |
| `POST /quotes/{id}/reject` | the assigned person | rejected, which is final |

## Approach

Each step is its own module in `src/fullstack_fde_sl_practice/services/`. `processing.py` runs the automatic steps in order: validate, look for a duplicate, price, check stock, flag, route. `decisions.py` handles the human ones.

- **Pricing:** the contract price if it is valid today, otherwise the list price. An expired contract also flags the line. The proposed discount comes off that price. Amounts use decimal arithmetic, and the effective discount is compared unrounded.
- **Stock checks:** one request per draft. The specialist gets a flag for parts that are out of stock everywhere, unknown to the API, or read more than 24 hours ago. Flags never change the price or the approver.
- **Routing:** over 25% effective discount goes to the VP. Over 15%, or a net total of $25,000 or more, goes to the regional manager. Anything else needs only the specialist. If the approver is out, the service follows backups until it finds someone who is in.
- **Order of sign-off:** the specialist in the draft's `prepared_by` always goes first, then the approver if one is needed.
- **Where the rules live:** `config/approval_policy.yaml` holds the thresholds, people, backups and time limits. It is checked at startup, so an unknown ID or a region without a manager stops the service. Backups in this file win over `approvers.csv`; out-of-office dates always come from `approvers.csv`.
- **Stubbed:**
  - The stock API is the supplied mock.
  - Signed tokens from the `token` command stand in for single sign-on.
  - SQLite stands in for a production database.
  - The clock is fixed at October 12, 2026, 09:30 Central, as the policy asks. Set `clock.fixed_now` to `null` for real time. Audit entries always use real time.
  - Nobody is notified when a quote is waiting for them, and quotes can't be edited.

**The decision that matters most:** approval depends on the effective discount against list price, not on the discount in the draft. DQ-24103 proposes 22%, but with its contract prices the customer gets 26.22% off list, so it goes to the VP instead of the regional manager. DQ-24107 proposes 12% and still needs a manager, at 15.38%.

## Reliability

- **Stock API retries:** up to 4 attempts on 5xx responses, timeouts and malformed answers. Waits grow between attempts and respect `retry_after_seconds`. A 4xx response is not retried. Once all attempts fail, each draft gets a single attempt for the next 60 seconds or until the API answers, so an outage doesn't stall a batch.
- **Unavailable data:** if the retries run out, the quote is still priced and routed, with the flag "stock unavailable after retries". It is not checked again later, so the specialist has to confirm stock.
- **Stale data:** stock readings older than 24 hours flag the line. A reporting export older than 36 hours flags the whole quote. The sample export is 31.5 hours old, so it passes.
- **Duplicates:** the same RFQ with the same parts, quantities and units within 24 hours is linked to the original and gets no approval request. Line order doesn't matter. Sending the same `draft_id` again returns the stored result; the same ID with different content is refused.
- **Bad drafts:** an invalid draft is refused and logged, and the rest of the batch continues. Refused drafts are left out of the results file, and the command exits with code 1.
- **Roles:** the token says who the caller is, and only the person the quote is waiting for can decide. A missing or bad token gets 401, the wrong person 403, and a quote that is already decided 409.
- **Audit:** each state change and its log entry are saved in one transaction, so two simultaneous decisions can't both succeed. The database blocks updates and deletes on the audit table.
- **No write-back:** the service only reads the reporting export and never contacts SAP.

## Production

```mermaid
flowchart TD
    EX[AI extraction team] -->|draft quotes| Q[Queue]
    Q --> W[Quote processing workers]
    Q -.->|repeated failures| DLQ[Dead-letter queue]
    SAP[(SAP)] -->|nightly export, read-only| RDB[(Reporting database)]
    RDB --> W
    ST[Stock API, read-only] -->|retries, then flag| W
    CFG[Approval policy YAML, reviewed in Git] --> W
    W --> DB[(PostgreSQL: quotes and audit log)]
    DB --> API[FastAPI service]
    SSO[Company single sign-on] --> API
    DB --> N[Email or Teams notifications]
    N --> SP
    SP[Quote specialist: every quote] --> API
    AP[Regional manager, VP or backup: when required] --> API
    API -->|approved quotes| OUT[Quote delivery, no SAP writes]
    W --> MON[Logs, metrics, alerts]
    API --> MON
```

**Deployment and scale**
- Run the API and the workers as separate containers, so a slow stock API never slows approvals.
- Move from SQLite to PostgreSQL, with a uniqueness rule that stops two workers from accepting the same duplicate.
- Send drafts through a queue. Reprocessing is safe because results are stored per `draft_id`.

**Security and roles**
- Replace the signed tokens with company single sign-on, and map each account to an approver ID.
- Require sign-in on the `GET` endpoints too. They show customer prices and are open today.
- Keep secrets in a managed vault, and give the service read-only access to the reporting database.

**Monitoring**
- Alert on stock API failures, export age, refused drafts, and quotes waiting too long.
- Track how often each tier is used and how often specialists reject, to tune the thresholds.

**Operations**
- Notify the next person when a quote reaches them, and reassign it if they go out of office while it waits.
- Recheck stock and prices if a quote waits longer than the data stays valid.
- Review policy changes as pull requests, and store the policy version with each quote.

**Rollout**
- Start in shadow mode next to the current process and compare the routing.
- Then go live with one region, and add the others once the results match.
