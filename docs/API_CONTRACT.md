# API contract

Version 1. The server is [`meridian/web/server.py`](../meridian/web/server.py). It listens on `127.0.0.1` only, and all data is synthetic. Other projects
read the [export files](../exports/stage-30/), not this API. Money is in whole US cents, in fields that end in `_minor`. Rates are in basis points, in fields that end in `_bp`.

## Identity

Send `X-Meridian-User: <user id>`. Pages use a `persona` cookie instead. The IDs are in
[`config/identities.json`](../config/identities.json). They are simulated personas, **not authentication**.

## Stage 30, executive office

Addresses begin with `/api/v1/stage30`. Only people of the group get in. Amounts are whole cents.
[`test_s30_pipeline.py`](../tests/integration/test_s30_pipeline.py) checks this part over HTTP.

| Route | Who | Body |
|---|---|---|
| `GET /board`, `/board?scenario=`, `/drill/{headline}`, `/roles/{role}`, `/packs/{version}`, `/challenges`, `/strategy`, `/audit`, `/export` | the group's executives, audit lead, committee and directors | none |
| `POST /scenarios/combined-shock` | Chief AI Officer, CFO, board | `changes`: `portfolio_ceiling_minor`, `vendor_price_change_bp`. 409 if Stage 21 has not worked out that case |
| `POST /recommendations` | Chief AI Officer | `action_key`, `reason`. 409 if a figure is missing or a challenge is open |
| `POST /decisions/{version}/approve`, `/decline` | board, not the person who recommended | `action_key`, `reason`. 409 if the version is old or a record behind it changed |
| `POST /challenges` | board, audit lead | `action_key`, `entry_id`, `reason` |
| `POST /challenges/{id}` | CFO | `action_key`, `outcome` (`withdrawn`, `stands`), `message`. 409 for `stands` if the invoice is for another year |
| `POST /crisis`, `/crisis/messages`, `/crisis/close` | payments operations manager | `action_key` and `what`, or `audience`, `known`, `unknown`, `next_at`, or `reason`. Nothing is sent |
| `POST /integration/answers` | CFO | `action_key`, `question` (`rights`, `price`, `people`), `result` (`yes`, `no`), `answer`. A no is kept, and the question stays open |
| `POST /integration/start` | transformation director | `action_key`, `reason`. 409 while the crisis or a question is open |
| `POST /retirements` | Chief AI Officer | `action_key`, `asset_id`, `owner`, `until`, `reason`, `moves_to` (may be left out). 409 if another system still needs it |

Export: `exports/stage-30/`. No other stage reads it.

## Answers and errors

Errors look like `{"error": {"code": "...", "message": "..."}}`.

| Status | Code | Meaning | What the caller should do |
|---|---|---|---|
| 200 | | read, or a repeat of a finished action | nothing |
| 201 | | a new action was recorded | keep the receipt |
| 400 | `invalid_request`, `invalid_scenario` | bad field, value or JSON | fix it, then send a new action key |
| 401 | `unknown_identity` | no known identity | send one |
| 403 | `not_allowed` | wrong role, tenant or customer, or not independent | another person must act |
| 403 | `not_local` | wrong host name or origin | use `localhost` |
| 404 | `not_found` | no such case, report or address | check the ID |
| 409 | `action_key_conflict` | the key was used for a different request | send a new key |
| 409 | `invalid_state` | the case is not in a state that allows this | read the case again |
| 500 | `server_error` | our fault. Nothing was saved | send the same key again |

`GET /api/v1/health` answers anyone on this computer with `status`, `version` and the number of cases. `POST /session` switches persona.
