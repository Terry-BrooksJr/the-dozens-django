# Postman collection

[`the-dozens-api.postman_collection.json`](the-dozens-api.postman_collection.json)
holds every REST endpoint in [`schema/schema.yaml`](../../schema/schema.yaml),
with example bodies and saved example responses, plus the GraphQL queries.

## Where it lives

In Postman it's the **Yo' Momma - The Joke API** collection in the
**Yo' Momma - Joke API** workspace. The file carries that collection's ID, so
importing it (**Import**, then drop in the file or paste its raw GitHub URL
under **Link**) offers to replace that collection instead of adding a second
one. To publish a new build without the app, replace the collection's contents
with the Postman API: `PUT https://api.getpostman.com/collections/{id}` with an
`X-Api-Key` header and `{"collection": <this file>}` as the body.

## Sign in

1. Open the collection's **Variables** tab and put your `username` and
   `password` in the **Current value** column. Current values stay on your
   machine; initial values are shared with anyone who can see the collection.
2. Send **Authentication → Log in and get a token**. Its script saves the token
   to `token` (a failed login clears it). Requests that need a token, and the
   ones that show you more with one, send `Authorization: Token {{token}}`;
   public requests never send it.
3. **Log out** deletes the token and clears the variable.

To use a local server, set `baseUrl` to e.g. `http://127.0.0.1:8000`.

Two requests have side effects: **Report a joke for review** opens a real GitHub
issue, and **Register an account** sends a confirmation email.

## Keep it up to date

Don't edit the JSON by hand. It's generated:

```bash
task schema    # regenerate schema/schema.yaml
task postman   # rebuild this collection from it
```

`applications/API/tests/test_postman_collection.py` fails when the collection
doesn't match a fresh build, so a schema change can't merge without it.

- Endpoint names, descriptions, parameters and examples come from the API's
  schema annotations, so change them there.
- Folder order, variables, the login and logout scripts and the GraphQL
  queries are in
  [`scripts/build_postman_collection.py`](../../scripts/build_postman_collection.py).
