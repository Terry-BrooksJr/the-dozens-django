# Yo' Momma — The Dozens Joke API

> Programmatic access to a curated, community-contributed library of "Yo' Momma" style
> insults and jokes. Fetch random burns, browse by category, filter by NSFW status, and
> contribute your own content — all through a clean REST or GraphQL interface.

---

## Overview

The Dozens is a moderated joke API built around the classic "Yo' Momma" insult format.
Every joke in the library is categorized by **theme** (e.g., *Appearance*, *Intelligence*)
and **category** (e.g., *Fat*, *Stupid*, *Poor*, *Old*) and tagged with an explicit
content (`nsfw`) flag so you decide exactly what your audience sees.

Whether you're building a Discord bot, a mobile party game, a Slack integration, or
just want a comedic data source, The Dozens gives you a structured, filterable,
paginated API to work with.

---

## Base URL

```
https://api.yo-momma.io/api/v2.0.0/
```

Resource endpoints are versioned under `/api/v2.0.0/`. Health checks and docs
(`/api/health/`, `/api/swagger/`, `/api/redoc/`, `/api/schema/`) stay unversioned.

---

## Authentication

Public **read** endpoints require no credentials. **Write** operations (create, update,
delete) use Token authentication.

Include your token in every authenticated request:

```
Authorization: Token YOUR_API_TOKEN_HERE
```

To get a token, register once with `POST /auth/users/` (`username`, `email`,
`password`), then log in with `POST /auth/token/login/` (`username`, `password`).
The response is `{"auth_token": "..."}`. `POST /auth/token/logout/` deletes the
token. A bare `Authorization: <token>` header (without `Token `) is also accepted.

---

## Endpoints at a Glance

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` | `/api/v2.0.0/insults/` | No | List insults (filter with `?category=`, `?nsfw=`) |
| `POST` | `/api/v2.0.0/insults/` | **Yes** | Submit a new insult |
| `GET` | `/api/v2.0.0/insults/random/` | No | Fetch one random insult |
| `GET` | `/api/v2.0.0/insults/me/` | **Yes** | List your own submissions, whatever their status |
| `GET` | `/api/v2.0.0/insults/reference-ids/` | No | List active reference IDs, 10 per page (`?search=` filters them) |
| `GET` | `/api/v2.0.0/insults/{reference_id}/` | No | Look up a specific insult |
| `PUT` | `/api/v2.0.0/insults/{reference_id}/` | **Yes** (owner) | Replace an insult |
| `PATCH` | `/api/v2.0.0/insults/{reference_id}/` | **Yes** (owner) | Partially update an insult |
| `DELETE` | `/api/v2.0.0/insults/{reference_id}/` | **Yes** (owner) | Delete an insult |
| `GET` | `/api/v2.0.0/categories/` | No | List all categories and themes |
| `GET` | `/api/v2.0.0/categories/{category}/insults/` | No | Browse insults in one category |
| `POST` | `/api/v2.0.0/reports/` | No | Flag a joke for review |
| `POST` | `/auth/users/` | No | Register an account |
| `POST` | `/auth/token/login/` | No | Exchange username and password for a token |
| `POST` | `/auth/token/logout/` | **Yes** | Delete your token |
| `GET` | `/api/health/` | No | Service health check |

> A read-only **GraphQL** API is also available: send queries to `POST /graphql/`, or
> explore it in the browser at `/graphql/playground/`.

---

## Migrating from the Unversioned Routes

The original routes still work, but they are **deprecated**. Every response
from them carries two headers so clients can detect this automatically:

```
Deprecation: true
Link: </api/v2.0.0/insults/random/>; rel="successor-version"
```

| Deprecated | Use instead |
|------------|-------------|
| `GET /api/insults/random/` | `GET /api/v2.0.0/insults/random/` |
| `GET /api/insults/category/{category}/` | `GET /api/v2.0.0/insults/?category={category}` or `GET /api/v2.0.0/categories/{category}/insults/` |
| `GET\|PUT\|PATCH\|DELETE /api/insults/{reference_id}/` | same methods on `/api/v2.0.0/insults/{reference_id}/` |
| `POST /api/insults/new` | `POST /api/v2.0.0/insults/` |
| `GET /api/categories/` | `GET /api/v2.0.0/categories/` |
| `POST /report/` | `POST /api/v2.0.0/reports/` |
| `GET /insults/reference-ids/` | `GET /api/v2.0.0/insults/reference-ids/` (paginated `{"count", "results"}` shape) |

Request and response bodies are unchanged except where noted.

---

## Query Parameters

### `GET /api/v2.0.0/insults/random/`

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `nsfw` | boolean | No | `true` = explicit only · `false` = clean only · omit = both |
| `category` | string | No | Filter by category key (e.g., `F`) or name (e.g., `fat`), case-insensitive; unknown → `400` |

### `GET /api/v2.0.0/insults/` and `GET /api/v2.0.0/categories/{category}/insults/`

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `category` | string | No | `/api/v2.0.0/insults/` only: category key or name, case-insensitive |
| `nsfw` | boolean | No | Same as above |
| `page` | integer | No | Page number (default: 1). Pages hold 10 insults; `page_size` is not supported |

---

## Reference IDs

Every insult carries a stable **reference ID**: a prefix (`GIGGLE`, `CHUCKLE`, `SNORT`,
`SNICKER` or `CACKLE`), an underscore and an encoded number. For example:

```
GIGGLE_Mg==
CHUCKLE_Nzkw
SNORT_OTMx
```

`GET /api/v2.0.0/insults/reference-ids/` lists them, 10 per page. Add `?search=` to keep
only IDs containing some text (case-insensitive), e.g. for an autocomplete field.

Use reference IDs to bookmark specific jokes, build shareable permalinks, or implement
recommendation flows without exposing internal database keys.

---

## Response Format

### Single insult

```json
{
  "content": "Yo momma is so fat she rolled over 4 quarters and made a dollar.",
  "reference_id": "GIGGLE_Mg==",
  "category": "fat",
  "nsfw": false,
  "status": "A",
  "added": "2 years ago",
  "by": "Mike R."
}
```

`status` is the status code (`A` = Active), `added` is relative to now, and `by` is the
submitter. Creating an insult returns a different shape: `added_by`, `added_on` and a
status label such as `Pending - New`.

### Paginated list

```json
{
  "count": 34,
  "next": "https://api.yo-momma.io/api/v2.0.0/insults/?category=fat&page=2",
  "previous": null,
  "results": [ ... ],
  "total_count": 34,
  "timestamp": "2026-10-16T10:04:39.652156+00:00"
}
```

Pages hold 10 insults. The insult lists also return `total_count` and `timestamp`.

### Error response

All errors follow a consistent shape:

```json
{
  "detail": "Yo momma so lost, she tried to route to this page with Apple Maps.",
  "code": "not_found",
  "status_code": 404
}
```

---

## HTTP Status Codes

| Code | Meaning |
|------|---------|
| `200` | Success (including `PUT` / `PATCH` updates, which return the insult) |
| `201` | Resource created |
| `204` | Success, no content (`DELETE`, logout) |
| `400` | Bad request — invalid input, or an unknown category |
| `401` | Authentication required |
| `403` | Forbidden — you don't own this resource |
| `404` | Resource not found, or not visible to you (only active insults and your own are) |
| `409` | Conflict — the insult is pending review, rejected or removed, so it can't be edited (you can still delete it) |
| `422` | Report was valid, but the review ticket couldn't be opened; retry later |
| `429` | Rate limit exceeded |
| `500` | Internal server error |

---

## Code Examples

### Fetch a random clean insult

**cURL**
```bash
curl -X GET "https://api.yo-momma.io/api/v2.0.0/insults/random/?nsfw=false"
```

**Python**
```python
import requests

response = requests.get(
    "https://api.yo-momma.io/api/v2.0.0/insults/random/",
    params={"nsfw": "false"}
)
joke = response.json()
print(joke["content"])
```

**JavaScript (fetch)**
```javascript
const response = await fetch(
  "https://api.yo-momma.io/api/v2.0.0/insults/random/?nsfw=false"
);
const joke = await response.json();
console.log(joke.content);
```

---

### Browse insults by category

**cURL**
```bash
curl -X GET "https://api.yo-momma.io/api/v2.0.0/insults/?category=poor&nsfw=false&page=1"
```

**Python**
```python
import requests

response = requests.get(
    "https://api.yo-momma.io/api/v2.0.0/insults/",
    params={"category": "poor", "nsfw": "false", "page": 1}
)
data = response.json()
for joke in data["results"]:
    print(joke["reference_id"], "—", joke["content"])
```

**JavaScript (fetch)**
```javascript
const res = await fetch(
  "https://api.yo-momma.io/api/v2.0.0/insults/?category=poor&nsfw=false&page=1"
);
const { results } = await res.json();
results.forEach(j => console.log(j.reference_id, "—", j.content));
```

---

### Look up a specific insult by reference ID

**cURL**
```bash
curl -X GET "https://api.yo-momma.io/api/v2.0.0/insults/CHUCKLE_Nzkw/"
```

**Python**
```python
import requests

response = requests.get("https://api.yo-momma.io/api/v2.0.0/insults/CHUCKLE_Nzkw/")
print(response.json())
```

---

### Submit a new insult (authenticated)

**cURL**
```bash
# Set DOZENS_API_TOKEN in your environment first; never paste the token inline.
curl -X POST "https://api.yo-momma.io/api/v2.0.0/insults/" \
  -H "Authorization: Token ${DOZENS_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "content": "Yo momma is so old her birth certificate says expired.",
    "category": "old",
    "nsfw": false
  }'
```

**Python**
```python
import requests

headers = {"Authorization": "Token YOUR_API_TOKEN_HERE"}
payload = {
    "content": "Yo momma is so old her birth certificate says expired.",
    "category": "old",
    "nsfw": False,
}
response = requests.post(
    "https://api.yo-momma.io/api/v2.0.0/insults/",
    json=payload,
    headers=headers
)
print(response.status_code, response.json())
```

**JavaScript (fetch)**
```javascript
const response = await fetch("https://api.yo-momma.io/api/v2.0.0/insults/", {
  method: "POST",
  headers: {
    "Authorization": "Token YOUR_API_TOKEN_HERE",
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    content: "Yo momma is so old her birth certificate says expired.",
    category: "old",
    nsfw: false,
  }),
});
const data = await response.json();
console.log(data);
```

---

### Query via GraphQL

```graphql
query {
  insultsByCategory(category: "F", offset: 0, limit: 5) {
    totalCount
    items {
      referenceId
      content
      nsfw
    }
  }
}
```

Send queries as `POST https://api.yo-momma.io/graphql/` with a JSON body `{"query": "..."}`.
The available queries are `randomInsult(category)`, `insultById(referenceId)`,
`insultsByCategory(category, offset, limit)`, `insultsByStatus(status, offset, limit)` and
`insultsByClassification(nsfw, offset, limit)`. GraphQL takes the category **key** (`F`),
not the name. The API is read-only (no mutations).

Playground available at: `https://api.yo-momma.io/graphql/playground/`

---

## Categories & Themes

Jokes are organized into **categories** grouped under broader **themes**. Fetch the
full taxonomy at any time:

```bash
curl -X GET "https://api.yo-momma.io/api/v2.0.0/categories/"
```

Use either the category **key** (e.g., `F`) or the **name** (e.g., `fat`) in any REST
endpoint. Both are accepted, case-insensitive. (GraphQL takes the key only.)

---

## Content & Moderation

All submitted insults enter a **moderation queue** before becoming publicly visible.
Editing an active insult sends it back to the queue. The moderation pipeline uses the
following statuses (code and label):

| Code | Label | Meaning |
|------|-------|---------|
| `A` | `Active` | Visible to all users |
| `P` | `Pending - New` | Awaiting moderator review |
| `R` | `Rejected` | Declined — does not meet guidelines |
| `F` | `Flagged for Review` | Reported by community, under review |
| `X` | `Inactive/Removed` | Removed, no longer visible |

`GET /api/v2.0.0/insults/me/` lists your own submissions with their status, whatever it is.

Community members can flag any joke through the `POST /api/v2.0.0/reports/` endpoint without
requiring an account.

---

## Rate Limiting

| Requests | Limit | Counted by |
|----------|-------|------------|
| Anonymous | **60 per minute** | IP address |
| Signed in (`Authorization: Token <token>`) | **120 per minute** | User |
| Log in, register, password reset and change | **5 per minute**, shared | IP address, or user if signed in |
| Joke reports (`POST /api/v2.0.0/reports/`) | **10 per hour** | IP address, or user if signed in |

Account and report requests count toward both their own limit and the general one.
Fetching a random insult, listing reference IDs, the health checks and the docs are
not limited. GET responses are cached for up to 10 minutes, and a response served from
the cache doesn't count toward your limit. If you call the API through RapidAPI, your
plan's per-key limits apply as well. When a limit is exceeded the API returns
`429 Too Many Requests`:

```json
{
  "detail": "Request was throttled. Expected available in 60 seconds.",
  "code": "throttled",
  "status_code": 429
}
```

Retry after the interval specified in the `Retry-After` response header.

---

## Additional Documentation

| Resource | URL |
|----------|-----|
| Interactive Swagger UI | `https://api.yo-momma.io/api/swagger/` |
| ReDoc Reference | `https://api.yo-momma.io/api/redoc/` |
| GraphQL Playground | `https://api.yo-momma.io/graphql/playground/` |
| OpenAPI Schema (YAML; add `?format=json` for JSON) | `https://api.yo-momma.io/api/schema/` |
| GitHub Repository | `https://github.com/Terry-BrooksJr/the-dozens-django` |

---

## Support

Found a bug or have a question?
Open an issue on [GitHub](https://github.com/Terry-BrooksJr/the-dozens-django/issues)
or reach out at [terry@brooksjr.com](mailto:terry@brooksjr.com).
