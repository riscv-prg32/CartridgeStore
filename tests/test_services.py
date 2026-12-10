from __future__ import annotations

import io
import json
import sqlite3
import sys
import types
from pathlib import Path
from unittest.mock import patch

from cartridge_store import create_app
from cartridge_store.export_run import export_run
from cartridge_store.multiplayer import MultiplayerHub
from tests.test_api import bundle_bytes, login_default_admin, upload_bundle, verify_submission
from tests.test_prg32_format import PNG_1X1, colophon, fake_cart, metadata


def make_client(tmp_path):
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})
    client = app.test_client()
    login_default_admin(client)
    return client


def register(client, email: str, password: str = "longpassword") -> None:
    response = client.post(
        "/auth/register",
        data={"email": email},
    )
    assert response.status_code == 200
    token = client.application.extensions["prg32_last_registration"]["token"]
    complete = client.post(
        "/auth/register/complete",
        data={"token": token, "password": password, "password_confirm": password},
    )
    assert complete.status_code in (200, 302)


def test_mdns_registers_prg32_service(tmp_path, monkeypatch) -> None:
    registered = {}

    class FakeInfo:
        def __init__(self, service_type, name, addresses, port, properties, server):
            registered["service_type"] = service_type
            registered["name"] = name
            registered["addresses"] = addresses
            registered["port"] = port
            registered["properties"] = properties
            registered["server"] = server

    class FakeZeroconf:
        def register_service(self, info, **kwargs):
            registered["info"] = info
            registered["register_kwargs"] = kwargs

        def unregister_service(self, info):
            registered["unregistered"] = info

        def close(self):
            registered["closed"] = True

    fake_module = types.SimpleNamespace(ServiceInfo=FakeInfo, Zeroconf=FakeZeroconf)
    monkeypatch.setitem(sys.modules, "zeroconf", fake_module)
    monkeypatch.setattr("cartridge_store.mdns._local_addresses", lambda: [b"\x7f\x00\x00\x01"])
    monkeypatch.setattr("cartridge_store.mdns._local_hostname", lambda: "host.local.")
    app = create_app({"TESTING": False, "SECRET_KEY": "mdns-test", "DATA_DIR": str(tmp_path / "data")})

    assert registered["service_type"] == "_prg32store._tcp.local."
    assert registered["name"] == "PRG32 Cartridge Store._prg32store._tcp.local."
    assert registered["port"] == 5080
    assert registered["properties"] == {"abi": "prg32-store-discovery-1.0"}
    pair = app.extensions["prg32_mdns"]
    pair["zeroconf"].unregister_service(pair["info"])
    pair["zeroconf"].close()
    assert registered["unregistered"] is pair["info"]
    assert registered["closed"] is True


def test_discovery_uses_store_port_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PRG32_STORE_PORT", "5099")
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})
    client = app.test_client()

    response = client.get("/.well-known/prg32-store.json", headers={"Host": "store.local:5080"})

    assert response.status_code == 200
    body = response.get_json()
    assert body["api"] == "http://store.local:5099/api"
    assert body["services"]["multiplayer"] == "ws://store.local:5099/api/multiplayer"


def publish_payload(architecture: str = "esp32c6") -> dict:
    return {
        "architecture": architecture,
        "metadata": json.dumps(metadata()),
        "colophon": json.dumps(colophon()),
        "cartridge": (io.BytesIO(fake_cart()), "game.prg32"),
        "icon": (io.BytesIO(PNG_1X1), "icon.png"),
    }


def post_metrics_run(client, run_id: str = "test-run"):
    return client.post(
        "/api/runs",
        json={
            "run_id": run_id,
            "board_id": "board-1",
            "target": "esp32c6",
            "display_backend": "ili9341",
            "firmware_version": "test",
            "firmware_git_sha": "abc123",
            "game_name": "pong",
            "sample_period_frames": 1,
            "started_ms": 1000,
        },
    )


def sample_payload() -> dict:
    return {
        "frame": 1,
        "timestamp_ms": 1033,
        "update_us": 500,
        "draw_us": 6000,
        "present_us": 17000,
        "frame_us": 23500,
        "heap_free": 123456,
        "heap_min_free": 120000,
        "input_mask": 0,
        "fps_x100": 4255,
        "upload_queue_depth": 1,
        "deadline_missed": False,
    }


def test_score_api_round_trip(tmp_path) -> None:
    client = make_client(tmp_path)

    posted = client.post(
        "/api/scores",
        json={"game": "pong", "player": "Ada", "score": 42},
    )
    assert posted.status_code == 200
    assert posted.get_json() == {"ok": True}

    listed = client.get("/api/scores?game=pong&limit=5")
    assert listed.status_code == 200
    scores = listed.get_json()
    assert scores[0]["game"] == "pong"
    assert scores[0]["player"] == "Ada"
    assert scores[0]["score"] == 42
    assert scores[0]["submitted_by"] == "admin"

    page = client.get("/scores?game=pong&player=Ada")
    assert page.status_code == 200
    assert "Scoreboard" in page.text
    assert "Ada" in page.text
    assert "42" in page.text


def test_score_api_rejects_invalid_inputs_without_server_errors(tmp_path) -> None:
    client = make_client(tmp_path)

    assert client.get("/api/scores?limit=lots").status_code == 400
    assert client.post("/api/scores", json=[]).status_code == 400
    too_large = client.post(
        "/api/scores",
        json={"game": "pong", "player": "Ada", "score": 2**63},
    )
    assert too_large.status_code == 400
    infinite = client.post(
        "/api/scores",
        json={"game": "pong", "player": "Ada", "score": float("inf")},
    )
    assert infinite.status_code == 400


def test_metrics_api_round_trip_and_export(tmp_path) -> None:
    client = make_client(tmp_path)

    run = post_metrics_run(client)
    assert run.status_code == 200, run.get_json()

    batch = client.post(
        "/api/metrics/batch",
        json={"run_id": "test-run", "dropped_samples": 1, "samples": [sample_payload()]},
    )
    assert batch.status_code == 200, batch.get_json()
    assert batch.get_json()["inserted"] == 1

    duplicate = client.post(
        "/api/metrics/batch",
        json={"run_id": "test-run", "samples": [{"frame": 1}]},
    )
    assert duplicate.status_code == 200, duplicate.get_json()
    assert duplicate.get_json()["inserted"] == 0

    detail = client.get("/api/runs/test-run")
    assert detail.status_code == 200, detail.get_json()
    assert detail.get_json()["summary"]["sample_count"] == 1

    csv_response = client.get("/api/runs/test-run/samples.csv")
    assert csv_response.status_code == 200
    assert "frame_us" in csv_response.text
    assert "23500" in csv_response.text

    finish = client.post(
        "/api/runs/test-run/finish",
        json={"finished_ms": 2000, "dropped_samples": 2},
    )
    assert finish.status_code == 200, finish.get_json()

    report = client.get("/api/runs/test-run/report.md")
    assert report.status_code == 200
    assert "# PRG32 Metrics Report" in report.text
    assert "Dropped samples: 2" in report.text

    db_path = Path(client.application.config["DATABASE"])
    out_dir = tmp_path / "export"
    with patch.dict("os.environ", {"PRG32_METRICS_SKIP_PLOTS": "1"}):
        export_run(db_path, "test-run", out_dir)
    assert (out_dir / "metadata.json").exists()
    assert (out_dir / "samples.csv").exists()
    assert (out_dir / "summary.csv").exists()
    assert (out_dir / "table_summary.tex").exists()
    assert "PRG32 Metrics Report" in (out_dir / "report.md").read_text()


def test_metrics_missing_run_is_rejected(tmp_path) -> None:
    client = make_client(tmp_path)

    response = client.post(
        "/api/metrics/batch",
        json={"run_id": "missing", "samples": []},
    )
    assert response.status_code == 404


def test_metrics_api_rejects_non_object_json_and_bounds_integers(tmp_path) -> None:
    client = make_client(tmp_path)

    assert client.post("/api/runs", json=[]).status_code == 400
    assert client.post("/api/metrics/batch", json=[]).status_code == 400

    run = client.post(
        "/api/runs",
        json={
            "run_id": "bounded-run",
            "board_id": "board-1",
            "target": "esp32c6",
            "started_ms": 2**80,
        },
    )
    assert run.status_code == 200
    detail = client.get("/api/runs/bounded-run").get_json()
    assert detail["run"]["started_at"] == 2**63 - 1


def test_multiplayer_hub_relays_same_signature() -> None:
    hub = MultiplayerHub(max_peers=4)
    first_messages = []
    second_messages = []
    first = hub.connect(first_messages.append)
    second = hub.connect(second_messages.append)

    hub.receive(first, {"type": "join", "signature": "pong-v1", "player_id": 11})
    hub.receive(second, {"type": "join", "signature": "pong-v1", "player_id": 22})
    hub.receive(
        first,
        {
            "type": "state",
            "x": 120,
            "y": 80,
            "sprite": 1,
            "flags": 2,
            "input": 3,
            "frame": 42,
        },
    )

    assert first_messages[0]["type"] == "welcome"
    assert first_messages[0]["player_id"] == 11
    assert first_messages[0]["protocol"] == "prg32-multiplayer-1.0"
    assert second_messages[0]["player_id"] == 22
    assert second_messages[-1] == {
        "type": "peer",
        "player_id": 11,
        "device_id": first.device_id,
        "platform": "unknown",
        "x": 120,
        "y": 80,
        "sprite": 1,
        "flags": 2,
        "input": 3,
        "frame": 42,
    }


def test_multiplayer_hub_treats_none_as_disconnect() -> None:
    hub = MultiplayerHub(max_peers=4)
    messages = []
    peer = hub.connect(messages.append)

    assert hub.receive(peer, None) is False
    assert messages == []


def test_multiplayer_hub_cleans_stale_peer_on_broadcast() -> None:
    hub = MultiplayerHub(max_peers=4)
    first_messages = []
    stale_messages = []
    first = hub.connect(first_messages.append)

    def stale_send(message):
        stale_messages.append(message)
        if len(stale_messages) > 1:
            raise RuntimeError("closed")

    stale = hub.connect(stale_send)

    hub.receive(first, {"type": "join", "signature": "pong-v1", "player_id": 11})
    hub.receive(stale, {"type": "join", "signature": "pong-v1", "player_id": 22})

    hub.leave(first)

    assert hub.status()["rooms"] == {}
    assert stale.player_id == 0


def test_unified_roles_gate_writes_when_configured(tmp_path) -> None:
    app = create_app(
        {
            "TESTING": True,
            "DATA_DIR": str(tmp_path / "data"),
            "USERS": [
                {"name": "board", "role": "player", "token": "board-secret"},
                {"name": "teacher", "role": "publisher", "token": "teach-secret"},
            ],
        }
    )
    client = app.test_client()

    missing = client.post(
        "/api/scores",
        json={"game": "pong", "player": "Ada", "score": 42},
    )
    assert missing.status_code == 401

    score = client.post(
        "/api/scores",
        headers={"Authorization": "Bearer board-secret"},
        json={"game": "pong", "player": "Ada", "score": 42},
    )
    assert score.status_code == 200

    allowed_publish = client.post(
        "/api/publish",
        headers={"Authorization": "Bearer board-secret"},
        data={"bundle": (io.BytesIO(bundle_bytes()), "bundle.zip")},
        content_type="multipart/form-data",
    )
    assert allowed_publish.status_code == 200
    assert allowed_publish.get_json()["status"] == "pending"

    publisher_publish = client.post(
        "/api/publish",
        headers={"Authorization": "Bearer teach-secret"},
        data={"bundle": (io.BytesIO(bundle_bytes()), "bundle.zip")},
        content_type="multipart/form-data",
    )
    assert publisher_publish.status_code == 200, publisher_publish.get_json()
    assert publisher_publish.get_json()["status"] == "pending"

    me = client.get("/api/me", headers={"Authorization": "Bearer teach-secret"})
    user = me.get_json()["user"]
    assert user["name"] == "teacher"
    assert user["role"] == "publisher"
    assert user["authenticated"] is True


def test_multiplayer_requires_player_role_when_configured(tmp_path) -> None:
    app = create_app(
        {
            "TESTING": True,
            "DATA_DIR": str(tmp_path / "data"),
            "USERS": [{"name": "board", "role": "player", "token": "board-secret"}],
        }
    )
    hub = app.extensions["prg32_multiplayer_hub"]
    messages = []
    peer = hub.connect(messages.append)

    hub.receive(peer, {"type": "join", "signature": "pong-v1"})
    assert messages[-1]["error"] == "player role required"
    assert messages[-1]["code"] == "unauthorized"

    hub.receive(peer, {"type": "join", "signature": "pong-v1", "token": "board-secret"})
    assert messages[-1]["type"] == "welcome"
    assert 1 <= messages[-1]["player_id"] <= 0xFFFFFFFF


def test_discovery_lists_unified_services_and_roles(tmp_path) -> None:
    client = make_client(tmp_path)

    response = client.get("/.well-known/prg32-store.json")

    assert response.status_code == 200
    body = response.get_json()
    services = body["services"]
    assert services["scores"].endswith("/api/scores")
    assert services["metrics"].endswith("/api/runs")
    assert services["multiplayer"].endswith("/api/multiplayer")
    assert "player" in body["roles"]


def test_local_auth_roles_and_admin_gate(tmp_path) -> None:
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})
    client = app.test_client()

    register(client, "student@example.com")

    with sqlite3.connect(app.config["DATABASE"]) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            """
            SELECT users.username, users.role, groups.name AS group_name
            FROM users
            LEFT JOIN user_groups ON user_groups.user_id = users.id
            LEFT JOIN groups ON groups.id = user_groups.group_id
            ORDER BY users.id
            """
        ).fetchall()
    assert [dict(row) for row in rows] == [
        {"username": "admin", "role": "admin", "group_name": "editors"},
        {"username": "student@example.com", "role": "user", "group_name": None},
    ]

    with sqlite3.connect(app.config["DATABASE"]) as db:
        db.row_factory = sqlite3.Row
        role_rows = db.execute("SELECT username, role FROM users ORDER BY id").fetchall()
    assert [dict(row) for row in role_rows] == [
        {"username": "admin", "role": "admin"},
        {"username": "student@example.com", "role": "user"},
    ]

    wrong = client.post(
        "/auth/login",
        data={"username": "admin", "password": "wrongpassword"},
    )
    assert wrong.status_code == 401

    blocked = client.get("/admin/users")
    assert blocked.status_code == 403

    logged_in = client.post(
        "/auth/login",
        data={"username": "admin", "password": "password"},
    )
    assert logged_in.status_code in (200, 302)
    assert client.get("/admin/users").status_code == 200


def test_api_token_can_publish(tmp_path) -> None:
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})
    owner = app.test_client()
    login_default_admin(owner)

    token = owner.post("/auth/tokens", json={"label": "publisher"}).get_json()["token"]
    api_client = app.test_client()
    response = api_client.post(
        "/api/publish",
        headers={"Authorization": f"Bearer {token}"},
        data={"bundle": (io.BytesIO(bundle_bytes()), "bundle.zip")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert response.get_json()["status"] == "pending"
    verified = verify_submission(owner, response.get_json()["submission_id"])
    assert verified.status_code == 200
    game = owner.get("/api/games/org.example.test").get_json()["game"]
    assert game["publisher"] == "admin"


def test_logged_in_developer_can_manage_publication_tokens(tmp_path) -> None:
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})
    developer = app.test_client()
    login_default_admin(developer)

    page = developer.get("/auth/tokens")
    assert page.status_code == 200
    assert b"Publication tokens" in page.data

    created = developer.post("/auth/tokens", json={"label": "Build machine"})
    assert created.status_code == 200
    token_id = created.get_json()["id"]
    token_value = created.get_json()["token"]

    listed = developer.get("/auth/tokens", headers={"Accept": "application/json"})
    assert listed.status_code == 200
    assert listed.get_json()["tokens"] == [
        {
            "id": token_id,
            "label": "Build machine",
            "created_at": listed.get_json()["tokens"][0]["created_at"],
            "last_used": "",
            "expires_at": created.get_json()["expires_at"],
        }
    ]
    assert token_value not in listed.get_data(as_text=True)

    renamed = developer.patch(
        f"/auth/tokens/{token_id}",
        json={"label": "Release laptop"},
    )
    assert renamed.status_code == 200
    assert renamed.get_json()["label"] == "Release laptop"

    revoked = developer.delete(f"/auth/tokens/{token_id}")
    assert revoked.status_code == 200
    assert revoked.get_json() == {"ok": True}
    assert developer.get(
        "/auth/tokens", headers={"Accept": "application/json"}
    ).get_json()["tokens"] == []


def test_developer_cannot_manage_another_users_token(tmp_path) -> None:
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})
    owner = app.test_client()
    login_default_admin(owner)
    token_id = owner.post("/auth/tokens", json={"label": "Owner"}).get_json()["id"]

    other = app.test_client()
    register(other, "developer@example.test")
    renamed = other.patch(f"/auth/tokens/{token_id}", json={"label": "Stolen"})
    revoked = other.delete(f"/auth/tokens/{token_id}")

    assert renamed.status_code == 404
    assert revoked.get_json() == {"ok": False}
    tokens = owner.get(
        "/auth/tokens", headers={"Accept": "application/json"}
    ).get_json()["tokens"]
    assert tokens[0]["label"] == "Owner"


def test_setup_theme_and_logo(tmp_path) -> None:
    client = make_client(tmp_path)

    saved = client.post(
        "/setup",
        data={
            "store_name": "Class Store",
            "store_tagline": "Spring lab",
            "theme_primary_color": "#123456",
            "theme_secondary_color": "#654321",
            "theme_font_family": "system-ui, sans-serif",
            "theme_logo_url": "",
            "theme_favicon_url": "",
            "theme_custom_css": "",
            "auth_allow_registration": "true",
            "auth_default_role": "user",
            "auth_require_email_domain": "",
            "publish_require_auth": "true",
            "publish_max_bundle_mb": "64",
            "publish_allowed_architectures": "qemu,esp32c6",
        },
    )
    assert saved.status_code == 302
    assert "Class Store" in client.get("/").text
    assert "--color-primary: #123456" in client.get("/").text

    logo = client.post(
        "/setup/logo",
        data={"logo": (io.BytesIO(PNG_1X1), "logo.png")},
        content_type="multipart/form-data",
    )
    assert logo.status_code == 302
    with sqlite3.connect(client.application.config["DATABASE"]) as db:
        row = db.execute(
            "SELECT value FROM store_settings WHERE key = 'theme_logo_url'"
        ).fetchone()
    assert row[0].endswith("/static/custom/logo.png")

    oversized = client.post(
        "/setup/logo",
        data={"logo": (io.BytesIO(b"x" * (2 * 1024 * 1024 + 1)), "logo.png")},
        content_type="multipart/form-data",
    )
    assert oversized.status_code == 413


def test_setup_mdns_smtp_and_federated_auth_options(tmp_path) -> None:
    client = make_client(tmp_path)

    saved = client.post(
        "/setup",
        data={
            "store_name": "Class Store",
            "theme_primary_color": "#123456",
            "theme_secondary_color": "#654321",
            "theme_font_family": "system-ui, sans-serif",
            "theme_logo_url": "",
            "theme_favicon_url": "",
            "theme_custom_css": "",
            "auth_allow_registration": "true",
            "auth_default_role": "user",
            "auth_require_email_domain": "",
            "publish_require_auth": "true",
            "publish_max_bundle_mb": "64",
            "publish_allowed_architectures": "qemu,esp32c6",
            "mdns_enabled": "true",
            "mdns_name": "Lab Store",
            "mdns_type": "_prg32store._tcp.local.",
            "mdns_port": "5080",
            "smtp_tls": "true",
            "smtp_host": "smtp.example.edu",
            "smtp_port": "587",
            "smtp_from": "store@example.edu",
            "smtp_user": "store",
            "smtp_password": "secret",
            "oidc_enabled": "true",
            "oidc_issuer": "https://idp.example.edu",
            "oidc_client_id": "client",
            "oidc_client_secret": "secret",
            "oidc_scope": "openid email profile",
            "saml_enabled": "true",
            "saml_entity_id": "https://store.example.edu/auth/saml/metadata",
            "saml_acs_url": "https://store.example.edu/auth/saml/acs",
            "saml_sls_url": "",
            "saml_idp_entity_id": "https://idp.example.edu/saml",
            "saml_idp_sso_url": "https://idp.example.edu/sso",
            "saml_idp_slo_url": "",
            "saml_idp_x509cert": "CERT",
        },
    )

    assert saved.status_code == 302
    with sqlite3.connect(client.application.config["DATABASE"]) as db:
        rows = dict(
            db.execute(
                """
                SELECT key, value
                FROM store_settings
                WHERE key IN ('mdns_name', 'smtp_host', 'oidc_issuer', 'saml_idp_sso_url')
                """
            ).fetchall()
        )
    assert rows["mdns_name"] == "Lab Store"
    assert rows["smtp_host"] == "smtp.example.edu"
    assert rows["oidc_issuer"] == "https://idp.example.edu"
    assert rows["saml_idp_sso_url"] == "https://idp.example.edu/sso"


def test_admin_user_group_and_role_pages(tmp_path) -> None:
    client = make_client(tmp_path)

    assert client.post("/admin/groups", data={"name": "testers"}).status_code == 302
    created = client.post(
        "/admin/users",
        data={
            "username": "teacher",
            "email": "teacher@example.edu",
            "password": "longpassword",
            "role": "publisher",
            "groups": ["editors", "testers"],
        },
    )
    assert created.status_code == 302
    page = client.get("/admin/users")
    assert page.status_code == 200
    assert "teacher@example.edu" in page.text
    assert client.get("/admin/groups").status_code == 200
    assert client.get("/admin/roles").status_code == 200

    with sqlite3.connect(client.application.config["DATABASE"]) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            """
            SELECT users.role, groups.name
            FROM users
            JOIN user_groups ON user_groups.user_id = users.id
            JOIN groups ON groups.id = user_groups.group_id
            WHERE users.username = 'teacher'
            ORDER BY groups.name
            """
        ).fetchall()
    assert [dict(row) for row in rows] == [
        {"role": "publisher", "name": "editors"},
        {"role": "publisher", "name": "testers"},
    ]


def test_admin_cartridge_crud_and_backup_restore(tmp_path) -> None:
    client = make_client(tmp_path)
    submission = upload_bundle(client)
    verify_submission(client, submission.get_json()["submission_id"])

    updated = client.post(
        "/admin/cartridges/org.example.test/1.0.0",
        data={"title": "Edited Game", "summary": "Changed", "tags": "lab, edit"},
    )
    assert updated.status_code == 302
    assert client.get("/api/games/org.example.test").get_json()["game"]["title"] == "Edited Game"

    backup = client.get("/admin/backup/download")
    assert backup.status_code == 200

    deleted = client.post("/admin/cartridges/org.example.test/1.0.0/delete")
    assert deleted.status_code == 302
    assert client.get("/api/games/org.example.test").status_code == 400

    restored = client.post(
        "/admin/backup/restore",
        data={"backup": (io.BytesIO(backup.data), "backup.zip")},
        content_type="multipart/form-data",
    )
    assert restored.status_code == 302
    assert client.get("/api/games/org.example.test").get_json()["game"]["title"] == "Edited Game"


def test_download_stats_and_stats_page(tmp_path) -> None:
    client = make_client(tmp_path)
    published = upload_bundle(client)
    assert published.status_code == 200
    verify_submission(client, published.get_json()["submission_id"])

    download = client.get(
        "/api/games/org.example.test/download?architecture=esp32c6",
        environ_base={"REMOTE_ADDR": "203.0.113.10"},
    )
    assert download.status_code == 200

    with sqlite3.connect(client.application.config["DATABASE"]) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM download_events").fetchone()
    assert row["game_id"] == "org.example.test"
    assert row["architecture"] == "esp32c6"
    assert "203.0.113.10" not in " ".join(str(value) for value in dict(row).values())

    stats = client.get("/api/stats/downloads").get_json()
    assert stats["total"] == 1
    assert stats["series"]
    assert "<svg" in client.get("/stats").text


def test_user_runs_access_and_json_download(tmp_path) -> None:
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})
    owner = app.test_client()
    login_default_admin(owner)
    register(owner, "alice@example.com")

    run = post_metrics_run(owner, "alice-run")
    assert run.status_code == 200
    batch = owner.post(
        "/api/metrics/batch",
        json={"run_id": "alice-run", "samples": [sample_payload()]},
    )
    assert batch.status_code == 200

    other = app.test_client()
    register(other, "bob@example.com")
    assert other.get("/users/alice@example.com/runs").status_code == 404
    assert owner.get("/users/alice@example.com/runs").status_code == 200
    assert owner.get("/users/alice@example.com/runs/alice-run").status_code == 200

    json_download = owner.get("/api/runs/alice-run?format=json")
    assert json_download.status_code == 200
    assert "attachment; filename=run-alice-run.json" in json_download.headers["Content-Disposition"]
    assert owner.get("/api/runs/alice-run/samples.csv").status_code == 200


def test_cartridge_page_score_chart_and_download_count(tmp_path) -> None:
    client = make_client(tmp_path)
    submission = upload_bundle(client)
    verify_submission(client, submission.get_json()["submission_id"])
    client.post("/api/scores", json={"game": "org.example.test", "player": "Ada", "score": 42})
    client.get("/api/games/org.example.test/download?architecture=esp32c6")

    page = client.get("/games/org.example.test")

    assert page.status_code == 200
    assert "<svg" in page.text
    assert "<dt>Downloads</dt><dd>1</dd>" in page.text
