#!/usr/bin/env python3
"""Build the Postman collection from the OpenAPI schema.

    .venv/bin/python scripts/build_postman_collection.py

Reads schema/schema.yaml (regenerate it first with `task schema`) and writes
docs/postman/the-dozens-api.postman_collection.json. Every REST request,
query parameter, example body and saved example response comes from the
schema, so the collection can't drift from the API as long as this is re-run
after the schema changes. GraphQL isn't in the OpenAPI schema, so its
requests are written out below.

The collection is the "Yo' Momma - The Joke API" collection in the
"Yo' Momma - Joke API" Postman workspace. The build carries that collection's
ID, so importing it offers to replace that collection instead of adding a
second one, and the Postman API's PUT /collections/{id} accepts it as is.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schema" / "schema.yaml"
OUTPUT = ROOT / "docs" / "postman" / "the-dozens-api.postman_collection.json"

BASE_URL = "https://api.yo-momma.io"
# The collection in Postman this file replaces.
POSTMAN_COLLECTION_ID = "b17a1369-a31b-4700-9d64-f85dac52c6ff"
POSTMAN_SCHEMA = "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
METHODS = ("get", "post", "put", "patch", "delete")

# Folders in display order, named after the schema's tags.
FOLDERS = [
    "Authentication",
    "Users",
    "Insults",
    "Insult Categories",
    "Joke Reporting",
    "GraphQL",
    "Health & Status Check",
    "Documentation",
]

# Path parameters and the collection variable each one reads.
PATH_VARIABLES = {
    "reference_id": "reference_id",
    "category_name": "category_name",
    "id": "user_id",
}

# Bodies the schema can't carry: drf-spectacular documents request bodies for
# POST, PUT and PATCH only, but djoser's account deletion needs the caller's
# current password.
EXTRA_BODIES = {
    ("delete", "/auth/users/me/"): {"current_password": "{{password}}"},
    ("delete", "/auth/users/{id}/"): {"current_password": "{{password}}"},
}

# Values for request-body fields that have no example in the schema.
FIELD_VALUES = {
    "username": "{{username}}",
    "password": "{{password}}",
    "current_password": "{{password}}",
    "new_password": "{{new_password}}",
    "email": "{{email}}",
    "uid": "{{uid}}",
    "token": "{{reset_token}}",
}

VARIABLES = [
    (
        "baseUrl",
        BASE_URL,
        "API host. Change it to run the collection against a local server.",
    ),
    ("token", "", "Set by **Log in and get a token**, cleared by **Log out**."),
    (
        "authorization",
        "",
        "Built from `token` before each request; leave it alone.",
    ),
    ("username", "", "Your account's username. Set it as a current value."),
    ("password", "", "Your account's password. Set it as a current value."),
    (
        "new_password",
        "",
        "Used by **Change my password** and **Set a new password from a reset email**.",
    ),
    (
        "email",
        "",
        "Used by **Register an account** and **Request a password reset email**.",
    ),
    (
        "reference_id",
        "SNORT_OTMy",
        "An insult's reference ID, e.g. from **List active insult reference IDs**.",
    ),
    (
        "category_name",
        "poor",
        "A category key or name, e.g. `p` or `poor`, from **List categories by theme**.",
    ),
    ("user_id", "", "A user's numeric ID, from **Get my account**."),
    ("uid", "", "The `uid` from a password reset email link."),
    ("reset_token", "", "The `token` from a password reset email link."),
]

DESCRIPTION = """\
![Yo' Momma](https://yo-momma.io/assets/yo_momma_brand.png)

Yo' momma jokes over REST and GraphQL.

- **Base URL:** `{{baseUrl}}`, set to https://api.yo-momma.io
- **Reference:** [ReDoc](https://api.yo-momma.io/api/redoc/) and \
[Swagger UI](https://api.yo-momma.io/api/swagger/)

## Signing in

1. In the collection's **Variables** tab, put your `username` and `password` \
in the **Current value** column. Current values stay on your machine; initial \
values are visible to anyone who can see the collection.
2. Send **Authentication → Log in and get a token**. Its script saves the token \
to the `token` variable.
3. Requests that need a token, and the ones that show you more with one \
(your own pending insults), inherit the collection's auth. Once you're signed \
in it sends `Authorization: Token {{token}}`; before that it sends an empty \
header, which the API treats as anonymous (`Token ` with nothing after it \
would be rejected). Logging in and the other public requests never send a \
token, so a stale one can't stop you logging in again.
4. **Log out** deletes the token on the server and clears the variable.

## Rate limits

| Requests | Limit |
|----------|-------|
| Anonymous (counted by IP address) | 60 per minute |
| Signed in (counted per user) | 120 per minute |
| Log in, sign-up, password reset and change (shared) | 5 per minute |
| Joke reports | 10 per hour |

Random insults, reference IDs, health checks and the docs aren't limited, and \
cached GET responses don't count. Over a limit, the API answers \
`429 Too Many Requests` with a `Retry-After` header.

## Submitting insults

New insults wait for a moderator's review. While an insult is pending, its \
owner can delete it but not edit it (`409 Conflict`), and an approved insult \
goes back into review when it's edited.

## Careful with

- **Report a joke for review** opens a real GitHub issue for the moderators. \
Only send real reports.
- **Register an account** and **Request a password reset email** send email.

_Built from the OpenAPI schema by `scripts/build_postman_collection.py`; edit \
that script, not this collection._
"""

LOGIN_SCRIPT = [
    'pm.test("Logged in", () => pm.response.to.have.status(200));',
    "// A failed login clears the token too, so later requests don't run as",
    "// whoever was signed in before.",
    'let token = "";',
    "if (pm.response.code === 200) {",
    '    token = pm.response.json().auth_token || "";',
    "}",
    'pm.collectionVariables.set("token", token);',
]
LOGOUT_SCRIPT = [
    'pm.test("Logged out", () => pm.response.to.have.status(204));',
    "if (pm.response.code === 204) {",
    '    pm.collectionVariables.set("token", "");',
    "}",
]
# Runs before every request. The collection's auth sends {{authorization}}.
AUTH_SCRIPT = [
    'const token = pm.collectionVariables.get("token");',
    'pm.collectionVariables.set("authorization", token ? `Token ${token}` : "");',
]
SCRIPTS = {
    ("post", "/auth/token/login/"): LOGIN_SCRIPT,
    ("post", "/auth/token/logout/"): LOGOUT_SCRIPT,
}

PAGE_ITEMS = """
    totalCount
    items {
      referenceId
      content
      nsfw
      status
      addedOn
    }"""
INSULT_FIELDS = """
    referenceId
    content
    nsfw
    status
    addedOn"""
GRAPHQL_REQUESTS = [
    (
        "Random insult",
        "A random active insult, optionally from one category (key or name).",
        "query RandomInsult($category: String) {\n"
        "  randomInsult(category: $category) {" + INSULT_FIELDS + "\n  }\n}",
        {"category": "P"},
    ),
    (
        "Insult by reference ID",
        "One insult by its reference ID.",
        "query InsultById($referenceId: ID!) {\n"
        "  insultById(referenceId: $referenceId) {" + INSULT_FIELDS + "\n  }\n}",
        {"referenceId": "{{reference_id}}"},
    ),
    (
        "Insults by category",
        "A page of insults in one category. `totalCount` is the number of matches.",
        "query InsultsByCategory($category: String!, $offset: Int, $limit: Int) {\n"
        "  insultsByCategory(category: $category, offset: $offset, limit: $limit) {"
        + PAGE_ITEMS
        + "\n  }\n}",
        {"category": "P", "offset": 0, "limit": 10},
    ),
    (
        "Insults by status",
        "A page of insults with one moderation status, e.g. `A` (active).",
        "query InsultsByStatus($status: String!, $offset: Int, $limit: Int) {\n"
        "  insultsByStatus(status: $status, offset: $offset, limit: $limit) {"
        + PAGE_ITEMS
        + "\n  }\n}",
        {"status": "A", "offset": 0, "limit": 10},
    ),
    (
        "Insults by classification",
        "A page of insults that are, or aren't, NSFW.",
        "query InsultsByClassification($nsfw: Boolean!, $offset: Int, $limit: Int) {\n"
        "  insultsByClassification(nsfw: $nsfw, offset: $offset, limit: $limit) {"
        + PAGE_ITEMS
        + "\n  }\n}",
        {"nsfw": False, "offset": 0, "limit": 10},
    ),
]


def resolve(schema: dict, node: dict) -> dict:
    """
    Resolve a schema node to its underlying definition. Returns the node after unwrapping single-item compositions and schema references.
    Args:
        schema: The complete schema containing referenced definitions.
        node: The schema node to resolve.

    Returns:
        The resolved schema node.
    """
    if "allOf" in node and len(node["allOf"]) == 1:
        node = node["allOf"][0]
    while "$ref" in node:
        node = schema["components"]["schemas"][node["$ref"].rsplit("/", 1)[-1]]
    return node


def accepts_token(operation: dict) -> bool:
    """Determine whether an API operation can use token authentication. Returns whether the operation's security requirements include token authentication.
    Args:
    operation: The API operation whose authentication requirements are checked.

    Returns:
        True if the operation accepts token authentication; otherwise, False.
    """
    return any("TokenAuth" in option for option in operation.get("security", []))


def requires_token(operation: dict) -> bool:
    """Determine whether an API operation requires token authentication. Returns whether the operation can only be accessed with a token.

    Args:
        operation: The API operation whose authentication requirements are checked.

    Returns:
        True if the operation requires token authentication; otherwise, False.
    """
    # The schema lists {} among the options when a token is optional.
    return accepts_token(operation) and {} not in operation.get("security", [])


def build_url(path: str, operation: dict) -> dict:
    """Build a Postman-compatible URL for an API operation. Returns the URL structure with path variables and query parameters populated from the operation definition.

    Args:
        path: The API path used by the operation.
        operation: The operation whose parameters are added to the URL.

    Returns:
        A Postman-compatible URL definition.
    """
    segments = [
        f":{segment[1:-1]}" if segment.startswith("{") else segment
        for segment in path.strip("/").split("/")
    ]
    if path.endswith("/"):
        segments.append("")
    url = {
        "raw": "{{baseUrl}}/" + "/".join(segments),
        "host": ["{{baseUrl}}"],
        "path": segments,
    }
    query, variables = [], []
    for param in operation.get("parameters", []):
        description = param.get("description", "")
        if param["in"] == "query":
            example = param.get("example", param.get("schema", {}).get("example", ""))
            query.append(
                {
                    "key": param["name"],
                    "value": (
                        str(example).lower()
                        if isinstance(example, bool)
                        else str(example)
                    ),
                    "description": description,
                    "disabled": not param.get("required", False),
                }
            )
        elif param["in"] == "path":
            variables.append(
                {
                    "key": param["name"],
                    "value": "{{" + PATH_VARIABLES[param["name"]] + "}}",
                    "description": description,
                }
            )
    if query:
        url["query"] = query
        if enabled := [
            f"{q['key']}={q['value']}" for q in query if not q["disabled"]
        ]:
            url["raw"] += "?" + "&".join(enabled)
    if variables:
        url["variable"] = variables
    return url


def example_body(schema: dict, operation: dict) -> object | None:
    """Build an example request body for an API operation. Returns a documented example or a representative body based on the operation's schema.

    Args:
        schema: The complete API schema used to resolve referenced definitions.
        operation: The API operation whose request body is used.

    Returns:
        An example request body, or None if the operation does not accept JSON.
    """
    content = (
        operation.get("requestBody", {}).get("content", {}).get("application/json")
    )
    if not content:
        return None
    if content.get("examples"):
        return next(iter(content["examples"].values()))["value"]
    if "example" in content:
        return content["example"]
    body = {}
    for name, prop in resolve(schema, content["schema"]).get("properties", {}).items():
        prop = resolve(schema, prop)
        if prop.get("readOnly"):
            continue
        if name in FIELD_VALUES:
            body[name] = FIELD_VALUES[name]
        elif "example" in prop:
            body[name] = prop["example"]
        else:
            body[name] = {"boolean": False, "integer": 0, "number": 0}.get(
                prop.get("type"), ""
            )
    return body


def build_request(schema: dict, path: str, method: str, operation: dict) -> dict:
    """Build a Postman request from an API operation. Returns the request with its URL, headers, body, authentication, and description configured for the operation.

    Args:
        schema: The complete API schema used to generate the request body.
        path: The API path used by the operation.
        method: The HTTP method used by the operation.
        operation: The API operation used to configure the request.

    Returns:
        A Postman-compatible request definition.
    """
    body = example_body(schema, operation)
    if body is None:
        body = EXTRA_BODIES.get((method, path))
    headers = (
        []
        if path == "/api/schema/"
        else [{"key": "Accept", "value": "application/json"}]
    )
    request = {
        "method": method.upper(),
        "header": headers,
        "url": build_url(path, operation),
    }
    if body is not None:
        headers.append({"key": "Content-Type", "value": "application/json"})
        request["body"] = {
            "mode": "raw",
            "raw": json.dumps(body, indent=2, ensure_ascii=False),
            "options": {"raw": {"language": "json"}},
        }
    if not accepts_token(operation):
        request["auth"] = {"type": "noauth"}
    description = operation.get("description", "").strip()
    if requires_token(operation):
        description = "**Needs a token.** Log in first.\n\n" + description
    elif accepts_token(operation):
        description = "**Token optional.**\n\n" + description
    if description:
        request["description"] = description
    return request


def saved_responses(operation: dict, request: dict) -> list[dict]:
    """Create saved response examples for an API operation. Returns Postman-compatible responses for the documented JSON examples.

    Args:
        operation: The API operation whose responses are converted.
        request: The request associated with the saved responses.

    Returns:
        A list of Postman-compatible response definitions.
    """
    responses = []
    for code, response in operation.get("responses", {}).items():
        content = response.get("content", {}).get("application/json", {})
        examples = content.get("examples") or (
            {"Example": {"value": content["example"]}} if "example" in content else {}
        )
        responses.extend(
            {
                "name": example.get("summary")
                or re.sub(r"(?<!^)(?=[A-Z])", " ", key),
                "originalRequest": request,
                "status": response.get("description", ""),
                "code": int(code),
                "_postman_previewlanguage": "json",
                "header": [
                    {"key": "Content-Type", "value": "application/json"}
                ],
                "body": json.dumps(
                    example["value"], indent=2, ensure_ascii=False
                ),
            }
            for key, example in examples.items()
            if "value" in example
        )
    return responses


def build_item(schema: dict, path: str, method: str, operation: dict) -> dict:
    """Build a Postman collection item for an API operation. Returns the request, saved responses, and any operation-specific scripts as one collection item.

    Args:
        schema: The complete API schema used to generate the request.
        path: The API path used by the operation.
        method: The HTTP method used by the operation.
        operation: The API operation used to configure the item.

    Returns:
        A Postman-compatible collection item.
    """
    request = build_request(schema, path, method, operation)
    item = {
        "name": operation.get("summary") or f"{method.upper()} {path}",
        "request": request,
        "response": saved_responses(operation, request),
    }
    if script := SCRIPTS.get((method, path)):
        item["event"] = [
            {"listen": "test", "script": {"type": "text/javascript", "exec": script}}
        ]
    return item


def graphql_items() -> list[dict]:
    """Create Postman items for the available GraphQL requests. Returns each request with its query, variables, description, and collection settings configured.

    Returns:
        A list of Postman-compatible GraphQL request items.
    """
    items = []
    items.extend(
        {
            "name": name,
            "request": {
                "method": "POST",
                "header": [
                    {"key": "Content-Type", "value": "application/json"}
                ],
                "url": {
                    "raw": "{{baseUrl}}/graphql/",
                    "host": ["{{baseUrl}}"],
                    "path": ["graphql", ""],
                },
                "body": {
                    "mode": "graphql",
                    "graphql": {
                        "query": query,
                        "variables": json.dumps(variables, indent=2),
                    },
                },
                "auth": {"type": "noauth"},
                "description": description,
            },
            "response": [],
        }
        for name, description, query, variables in GRAPHQL_REQUESTS
    )
    return items


def build_collection(schema: dict) -> dict:
    """Build a complete Postman collection from the API schema. Returns a collection organized into API folders with requests, authentication, variables, and GraphQL items configured.

    Args:
        schema: The API schema used to generate the collection.

    Returns:
        A Postman-compatible collection definition.
    """
    tag_descriptions = {
        tag["name"]: tag.get("description", "") for tag in schema.get("tags", [])
    }
    folders = {name: [] for name in FOLDERS}
    missing_bodies = set(EXTRA_BODIES)
    for path, operations in schema["paths"].items():
        for method in METHODS:
            operation = operations.get(method)
            if not operation or operation.get("deprecated"):
                continue
            missing_bodies.discard((method, path))
            tag = (operation.get("tags") or ["Other"])[0]
            if tag not in folders:
                raise SystemExit(
                    f"Add the {tag!r} tag to FOLDERS ({method.upper()} {path})."
                )
            folders[tag].append(build_item(schema, path, method, operation))
    if missing_bodies:
        raise SystemExit(
            f"EXTRA_BODIES names operations not in the schema: {missing_bodies}"
        )
    folders["GraphQL"] = graphql_items()
    tag_descriptions["GraphQL"] = (
        "Read-only GraphQL queries at `{{baseUrl}}/graphql/`. "
        "Open `/graphql/` in a browser for the GraphiQL playground."
    )
    return {
        "info": {
            "_postman_id": POSTMAN_COLLECTION_ID,
            "name": schema["info"]["title"],
            "description": DESCRIPTION,
            "schema": POSTMAN_SCHEMA,
        },
        "item": [
            {"name": name, "description": tag_descriptions.get(name, ""), "item": items}
            for name, items in folders.items()
            if items
        ],
        "auth": {
            "type": "apikey",
            "apikey": [
                {"key": "key", "value": "Authorization", "type": "string"},
                {"key": "value", "value": "{{authorization}}", "type": "string"},
                {"key": "in", "value": "header", "type": "string"},
            ],
        },
        "event": [
            {
                "listen": "prerequest",
                "script": {"type": "text/javascript", "exec": AUTH_SCRIPT},
            }
        ],
        "variable": [
            {"key": key, "value": value, "type": "string", "description": description}
            for key, value, description in VARIABLES
        ],
    }


def main() -> None:
    """Build the Postman collection file from the API schema. Reports the number of generated requests after writing the collection.

    Args:
        None.

    Returns:
        None.
    """
    schema = yaml.safe_load(SCHEMA.read_text())
    collection = build_collection(schema)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(collection, indent=2, ensure_ascii=False) + "\n")
    count = sum(len(folder["item"]) for folder in collection["item"])
    print(f"Wrote {count} requests to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
