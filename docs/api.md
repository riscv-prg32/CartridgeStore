# Unified Service API

PRG32 Cartridge Store combines cartridge catalog, score, metrics, multiplayer,
authentication, and statistics contracts on one host.

## Discovery

```http
GET /.well-known/prg32-store.json
```

The `services` object includes `cartridges`, `bundle_publish`, `submissions`,
`scores`, `metrics`, `multiplayer`, and `multiplayer_status` URLs. When mDNS
advertisement is enabled, the service is announced as `_prg32store._tcp.local.`
with TXT record `abi=prg32-store-discovery-1.0`.

## Authentication

The server requires `SECRET_KEY` and uses Flask signed-cookie sessions for
browser login. A default administrator account is created with username
`admin` and password `password`; change that password before using the service
outside a throwaway classroom demo. New users start at `/auth/register` by
entering only an email address. The server sends a verification link; following
that link lets the user set a password. The account username is the verified
email address.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET/POST` | `/auth/register` | Request an email verification link |
| `GET/POST` | `/auth/register/complete` | Complete registration from the emailed link |
| `GET/POST` | `/auth/login` | Authenticate and set the session cookie |
| `POST` | `/auth/logout` | Clear the session |
| `GET` | `/privacy` | Versioned public privacy notice |
| `GET` | `/account/privacy` | Signed-in user's privacy dashboard |
| `GET` | `/api/me/export` | Machine-readable personal-data export |
| `POST` | `/account/delete` | Erase the signed-in account after `confirmation=DELETE` |
| `POST` | `/admin/privacy/cleanup` | Run configured retention cleanup (administrator) |

Browser forms include a per-session CSRF token. JSON requests and authenticated
Bearer-token clients retain the existing API contract; cookie-authenticated
HTML/form clients must submit the web interface's `csrf_token`. Personal-data
export requires recent authentication. Local account erasure submits
`confirmation=DELETE` and the current `password`.

Account email and login username are private. Public response fields such as
`submitted_by`, `published_by`, and profile route names contain the separate
safe public handle. Existing email-based profile URLs remain available only to
that account and administrators during migration; anonymous requests receive a
not-found response.

`GET /api/me` is the signed-in user's own view. Its `username` is the private
account username, the one shared with a linked PRG32-Construction-Kit over
single sign-on; `public_handle` (also in `name`) is the public display name.
Other people only ever see `public_handle`. While the user still has to
acknowledge the current privacy notice, `/api/me` answers with
`"privacy_notice_pending": true` and other `/api/` routes answer `403` with
`"code": "privacy_notice_required"` instead of redirecting. A `POST` to an
`/api/` route without a signed-in session or a Bearer token answers `401`.
| `GET` | `/auth/me` | Current user JSON |
| `GET` | `/auth/tokens` | List your Bearer tokens or open the token manager |
| `POST` | `/auth/tokens` | Create a Bearer token |
| `PATCH` | `/auth/tokens/<id>` | Rename one of your tokens |
| `DELETE` | `/auth/tokens/<id>` | Revoke one of your tokens |
| `GET` | `/auth/oidc/login` | Start OIDC login when configured |
| `GET` | `/auth/oidc/callback` | OIDC callback when configured |
| `GET` | `/auth/saml/login` | Start SAML2 login when configured |
| `POST` | `/auth/saml/acs` | SAML2 assertion consumer when configured |
| `GET` | `/auth/saml/metadata` | SAML2 service-provider metadata |

Create a token:

```bash
curl -X POST http://host:5080/auth/tokens \
  -b cookies.txt -c cookies.txt \
  -H 'Content-Type: application/json' \
  -d '{"label":"board","expires_in_days":90}'
```

A token expires: `expires_in_days` is a whole number from 1 to 365 (default 180),
and the answer and `GET /auth/tokens` give its `expires_at` (UTC). A request with
an expired token is refused like one with a revoked token: `401`, with
`"code": "token_expired"` and the error `API token has expired`. Make a new token
and revoke the old one. Tokens made before tokens expired get 180 days from the
day the Store is upgraded.

Use it:

```bash
curl -H "Authorization: Bearer prg32_..." http://host:5080/auth/me
```

Routes requiring auth:

| Route | Requirement |
| --- | --- |
| `POST /api/publish` | logged in or Bearer token |
| `POST /api/publish/bundle` | logged in or Bearer token |
| `GET /api/submissions*` | `editors` group |
| `POST /api/submissions/<id>/verify` | `editors` group |
| `POST /api/submissions/<id>/reject` | `editors` group |
| `POST /api/scores` | logged in or Bearer token |
| `/setup`, `/setup/logo`, `/setup/favicon` | admin |
| `/admin/users*`, `/admin/groups*`, `/admin/roles`, `/admin/backup*` | admin |
| `/admin/cartridges*` | admin or `editors` group |
| `/users/<username>/runs*` | owner or admin |

Metrics ingestion remains compatible with existing clients. If a run is posted
with a session or Bearer token, the run is linked to that user.

Legacy `PRG32_USERS` tokens are still accepted for API and multiplayer clients,
but database users must belong to the `editors` group to verify submissions.

Registration email delivery uses SMTP when `PRG32_SMTP_HOST` is configured. In
development without SMTP, the verification link is logged.

OIDC and SAML2 can be enabled from `/setup` or environment variables. On a
successful federated login, the service creates or updates a local user with
the external provider id and email address.

## Single sign-on with PRG32-Construction-Kit

Only when `PRG32_SSO_SECRET` and `PRG32_SSO_PEER_URL` are set; see
[accounts_and_sso.md](accounts_and_sso.md).

| Method | Path | Purpose |
| --- | --- | --- |
| `GET/POST` | `/api/sso/users` | Signed requests from the linked kit: list / apply user records |
| `POST` | `/admin/sso/sync` | Admin: send waiting changes, then merge all users both ways |
| `GET` | `/auth/sso/peer?next=/path` | Open the linked kit already signed in |
| `POST` | `/auth/sso/accept` | Receives a one-time login ticket from the kit |

`POST /api/publish` and `POST /api/publish/bundle` also accept a one-time
API ticket from the linked kit as the Bearer token (`Bearer sso1....`); the
cartridge is published as the user named in the ticket. `/api/me` and
`/.well-known/prg32-store.json` gain an optional `sso` field:
`{"enabled": true, "abi": "prg32-sso-1.0"}`.

## Administration

| Method | Path | Purpose |
| --- | --- | --- |
| `GET/POST` | `/setup` | Edit store, auth, publish, mDNS, SMTP, OIDC, and SAML2 settings |
| `GET/POST` | `/admin/users` | List and create users |
| `POST` | `/admin/users/<id>` | Update username, email, role, password, and groups |
| `DELETE` | `/admin/users/<id>` | Delete a user |
| `POST` | `/admin/users/<id>/delete` | Browser delete fallback |
| `GET/POST` | `/admin/groups` | List and create groups |
| `POST` | `/admin/groups/<id>` | Rename a group |
| `DELETE/POST` | `/admin/groups/<id>/delete` | Delete a group |
| `GET` | `/admin/roles` | List fixed roles and user counts |
| `GET` | `/admin/cartridges` | List cartridges for administration |
| `POST` | `/admin/cartridges/<id>/<version>` | Edit title, summary, and tags |
| `DELETE/POST` | `/admin/cartridges/<id>/<version>/delete` | Delete a variant or version |
| `GET` | `/admin/backup` | Backup/restore page |
| `GET` | `/admin/backup/download` | Download a full backup ZIP |
| `POST` | `/admin/backup/restore` | Restore a full backup ZIP |
| `GET` | `/admin/logs` | Event log with level, category, text and date filters |
| `GET` | `/admin/logs.csv` | Export the filtered event log as CSV |
| `GET` | `/api/admin/logs` | Event log and in-memory process log as JSON (`limit`, `offset`) |
| `GET` | `/admin/stats` | Administrator statistics dashboard |
| `GET` | `/api/admin/stats` | Catalog, download, account, play and health figures as JSON |

## Cartridge Catalog

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api` | List unified service metadata |
| `GET` | `/api/me` | Show the current principal |
| `GET` | `/api/games` | List games |
| `GET` | `/api/games/<id>` | Fetch one game record |
| `GET` | `/api/games/<id>/icon` | Fetch icon bytes |
| `GET` | `/api/games/<id>/screenshot` | Fetch screenshot bytes |
| `GET` | `/api/games/<id>/preview` | Stream the version's `preview.mp4` (answers HTTP Range requests) |
| `GET` | `/api/games/<id>/colophon` | Fetch colophon JSON |
| `GET` | `/api/games/<id>/download` | Download `.prg32` artifact |
| `POST` | `/api/publish` | Upload a zip bundle package for review |
| `POST` | `/api/publish/bundle` | Upload a zip bundle package for review |
| `GET` | `/api/submissions` | List pending submissions for editors |
| `POST` | `/api/submissions/<id>/verify` | Verify and publish a pending submission |
| `POST` | `/api/submissions/<id>/reject` | Reject a pending submission |

Download requests accept `version` and `architecture` query parameters.

`GET /api/games` also returns `featured`: the most recently published or
updated cartridges, newest first, each with `featured_reason` (`new` or
`updated`). Game records carry the optional fields `created_at`,
`has_preview` and `preview` (`size`, `sha256`, `mime`, `updated_at`).

`GET /api/games` accepts optional browsing parameters:

| Parameter | Purpose |
| --- | --- |
| `q` or `search` | Filter by title, summary, author, or tag |
| `page` | Page number, starting at `1` |
| `per_page` or `limit` | Maximum games returned per page, capped at `100` |

The response keeps the legacy top-level `games` list and adds a `pagination`
object with `page`, `per_page`, `total`, `pages`, `has_next`, `has_prev`,
`next_page`, and `prev_page`.

## Firmware Releases

PRG32 firmware releases, fetched from GitHub and served from the Store for the
Firmware page; see [Update the firmware over USB](firmware_flashing.md#api).

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/firmware/releases` | List firmware releases with a valid `prg32-firmware-release-1.1` or `-1.0` manifest, with each profile's chip |
| `GET` | `/api/firmware/releases/<tag>/prg32-firmware-1.1.json` | Fetch a release's format 1.1 manifest (every chip; since PRG32 `v1.9.0`) |
| `GET` | `/api/firmware/releases/<tag>/prg32-firmware.json` | Fetch a release's format 1.0 manifest (ESP32-C6 only) |
| `GET` | `/api/firmware/releases/<tag>/<file>.bin` | Fetch one flash part named in the manifest |

## Bundle Publish

```http
POST /api/publish/bundle
Content-Type: multipart/form-data
```

Form field:

```text
bundle=@game.zip
```

Zip layout:

```text
manifest.json
icon.png
splash.png          optional
preview.mp4         optional gameplay video shown on the cartridge page
*.prg32             one or more
```

`manifest.json` must be a `prg32-metadata-1.0` object with an `assets.icon`
filename and a non-empty `architectures` list:

```json
{
  "abi": "prg32-metadata-1.0",
  "id": "org.example.game",
  "title": "My Game",
  "version": "1.0.0",
  "summary": "One-line description",
  "assets": {"icon": "icon.png", "splash": "splash.png"},
  "architectures": [
    {"id": "qemu", "file": "game-qemu.prg32"},
    {"id": "esp32c6", "file": "game-esp32c6.prg32"}
  ]
}
```

The preview video is found either at `preview.mp4` in the ZIP root or at the
path named by `assets.preview`. It must be an MP4 file (an ISO `ftyp` box) and
fits within the bundle size limit. Editors can watch it before verifying the
submission; it is published with the version and removed with it. The upload
answer reports `"preview": true` when one was found.

Both `/api/publish/bundle` and the compatibility alias `/api/publish` accept
only zip packages. The old per-field `.prg32` upload shape is rejected.

Upload success creates a pending submission. It does not add the cartridge to
the public catalog until an editor verifies it:

```json
{
  "status": "pending",
  "review_required": true,
  "duplicate": false,
  "submission_id": 7,
  "id": "org.example.game",
  "version": "1.0.0",
  "submitted": [
    {"architecture": "qemu", "file": "game-qemu.prg32"}
  ]
}
```

Errors return status `400` with an `error` string.

**One set of files per id and version.** A cartridge id and version that is
already published, or waiting for review, accepts only the same files again:

- The same files (the same cartridges, metadata, icon and preview; how they are
  zipped does not matter) answer `200` with `"duplicate": true` and the earlier
  `submission_id`. Its `status` is `pending`, or `published` once an editor
  verified it. Nothing new is stored.
- Other files answer `409` with `"code": "duplicate_version"`: give the
  cartridge a new version. Approving them would have replaced the published
  files.
- A rejected submission does not count. A version published without a
  submission (no record of its files) takes no upload at all.
- An editor cannot verify a pending submission for a version that is already
  published (`409`, `duplicate_version`); such a submission can only come from
  a Store older than this rule.

Minimal curl:

```bash
curl -X POST http://host:5080/api/publish/bundle \
  -H "Authorization: Bearer prg32_..." \
  -F bundle=@game.zip
```

## Editor Verification

Editors review pending uploads in `/editor/submissions` or through the
submissions API. Editors may change descriptive metadata fields only:

- `title`
- `summary`
- `description`
- `tags`
- `license`
- `homepage`
- `repository`

The server preserves `id`, `version`, and `authors` from the submitted package.
Attempts to change those fields through the API are rejected.

Verify with metadata edits:

```bash
curl -X POST http://host:5080/api/submissions/7/verify \
  -H "Authorization: Bearer prg32_..." \
  -H 'Content-Type: application/json' \
  -d '{"metadata":{"title":"Reviewed Title","tags":["class","demo"]}}'
```

Reject:

```bash
curl -X POST http://host:5080/api/submissions/7/reject \
  -H "Authorization: Bearer prg32_..."
```

## Scores

The score API is compatible with the standalone PRG32 ScoreServer.

```http
GET /scores?game=pong&player=Ada&limit=20
GET /api/scores?game=pong&limit=20
GET /api/scores?game=pong&player=Ada&limit=20
POST /api/scores
```

Submit JSON with a session or Bearer token:

```json
{"game":"pong","player":"Ada","score":42}
```

Scores are ordered by highest score first, then oldest timestamp first.
The browser scoreboard is available at `/scores` and accepts the same `game`,
`player`, and `limit` filters.

## Metrics

The metrics API is compatible with the standalone PRG32 MetricsServer.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/metrics` | List metrics endpoints |
| `POST` | `/api/runs` | Register or update a run |
| `POST` | `/api/metrics/batch` | Submit frame samples |
| `POST` | `/api/runs/<run_id>/finish` | Mark a run finished |
| `GET` | `/api/runs` | List runs |
| `GET` | `/api/runs/<run_id>` | Fetch run summary |
| `GET` | `/api/runs/<run_id>?format=json` | Download full run JSON |
| `GET` | `/api/runs/<run_id>/samples.csv` | Export samples |
| `GET` | `/api/runs/<run_id>/report.md` | Generate Markdown report |

## Statistics API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/stats/downloads` | Download time series and top games |
| `GET` | `/api/stats/downloads/<game_id>` | Per-game download breakdown |
| `GET` | `/api/stats/scores` | Top scores across games |
| `GET` | `/api/stats/runs` | Metrics run counts |

`/api/stats/downloads` accepts `since`, `until`, `granularity=day|week|month`,
and `limit`.

```bash
curl 'http://host:5080/api/stats/downloads?since=2026-05-01&granularity=day'
```

Response:

```json
{
  "series": [{"date": "2026-05-01", "downloads": 42}],
  "total": 1234,
  "top_games": [
    {"id": "org.example.game", "title": "My Game", "downloads": 300}
  ]
}
```

## Multiplayer

The relay speaks `prg32-multiplayer-1.0`, the wire protocol specified by
[PRG32-Multiplayer-Server](https://github.com/riscv-prg32/PRG32-Multiplayer-Server)
(`docs/protocol.md`). A console can use either server without changes.

```text
ws://host:5080/api/multiplayer
```

Each WebSocket text message is one JSON object of at most 1,024 bytes. Clients
send:

```json
{"type":"join","signature":"poing-wall:v1","flags":1,"player_id":2718281828,
 "protocol":"prg32-multiplayer-1.0","platform":"qemu","device_id":"<installation UUID>"}
{"type":"state","x":148,"y":91,"sprite":3,"flags":1,"input":16,"frame":9402}
{"type":"leave"}
{"type":"ping"}
```

The relay answers:

```json
{"type":"welcome","protocol":"prg32-multiplayer-1.0","player_id":2718281828,
 "connection_id":"<uuid>","device_id":"<22 base64url chars>","platform":"qemu",
 "persistent_device_id":true}
{"type":"peer","player_id":2718281828,"device_id":"...","platform":"qemu",
 "x":148,"y":91,"sprite":3,"flags":1,"input":16,"frame":9402}
{"type":"leave","player_id":2718281828}
{"type":"pong","time":1793456789012}
{"type":"error","code":"invalid_input","error":"invalid input"}
```

Rules, as in the reference server:

- `signature`: 1–47 characters from letters, digits, `_`, `-`, `.`, `:`.
  Rooms are isolated by exact signature.
- `platform` is one of `esp32c6`, `esp32p4`, `qemu`, `prg32-qt`, `prg-ios`; any other
  value becomes `unknown`. `device_id` (1–128 characters) is source material
  only: the relay returns `base64url(HMAC-SHA-256(secret, platform NUL
  device_id))[0:22]` and never stores, logs or relays the raw value. A join
  without `device_id` (legacy firmware) gets a connection-only pseudonym and
  `persistent_device_id: false`.
- The `player_id` in `welcome` is authoritative. A requested ID is kept when it
  is free in the room; otherwise the relay picks a random nonzero 32-bit ID.
  The sender of a `state` is its connection: a `player_id` inside `state` is
  ignored.
- `state` fields are exact integers: `x`, `y` in −32768…32767, `sprite` and
  `flags` in 0…65535, `input` in 0…127, `frame` in 0…4294967295. Invalid
  fields are answered with `invalid_<field>` and the message is dropped.
- `state` before `join` gets `join_required`; `leave` before `join` is a no-op.
  Snapshots are relayed to the other room members only, never echoed and never
  stored or replayed.
- Error codes: `invalid_json`, `invalid_message`, `unknown_type`,
  `message_too_large`, `invalid_signature`, `invalid_player_id`,
  `invalid_flags`, `invalid_device_id`, `invalid_x`, `invalid_y`,
  `invalid_sprite`, `invalid_input`, `invalid_frame`, `join_required`,
  `room_full`, `rate_limited`, `binary_not_supported`. The `error` member
  repeats the code in words for older Cartridge Store clients.
- More than 40 messages per second closes the socket with code 1008 after a
  `rate_limited` error. A connection silent for 15 seconds is closed.

Store extension: when `PRG32_USERS` tokens are configured, `join` needs a token
with the `player` role (in the `token` member, the `Authorization` header, or
the `token` query parameter); otherwise the answer is the error code
`unauthorized`.

`GET /api/multiplayer` describes the protocol and limits;
`GET /api/multiplayer/status` reports rooms, players and connections. Limits
are set with `PRG32_MP_MAX_PEERS` (room size, default 8, the firmware peer
table size), `PRG32_MP_MAX_MESSAGE_BYTES`, `PRG32_MP_MAX_RATE` and
`PRG32_MP_IDLE_TIMEOUT`. `PRG32_MP_DEVICE_ID_SECRET` sets the pseudonym key;
without it the key is derived from `SECRET_KEY`.
