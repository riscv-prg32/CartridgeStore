"""One set of files per cartridge id and version, and API tokens that expire.

- An id and version already published or waiting for review is refused with other files
  (409, code duplicate_version); the same files again give the earlier submission back.
- API tokens expire (default 180 days, at most 365); an expired token is refused with 401 and
  code token_expired, like a revoked one.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from cartridge_store import create_app
from cartridge_store.auth import TOKEN_DEFAULT_DAYS, init_auth_db
from cartridge_store.database import get_db
from tests.test_api import bundle_bytes, login_default_admin, verify_submission
from tests.test_prg32_format import PNG_1X1, colophon, fake_cart, metadata


@pytest.fixture()
def app(tmp_path):
    return create_app({"TESTING": True, "DATA_DIR": str(tmp_path / "data")})


@pytest.fixture()
def client(app):
    test_client = app.test_client()
    login_default_admin(test_client)
    return test_client


def manifest(**changes) -> dict:
    return {
        **metadata(),
        "summary": "Bundle test",
        "assets": {"icon": "icon.png"},
        "architectures": [{"id": "esp32c6", "file": "game-esp32c6.prg32"}],
        "colophon": colophon(),
        **changes,
    }


def upload(client, data: bytes):
    return client.post(
        "/api/publish/bundle",
        data={"bundle": (io.BytesIO(data), "bundle.zip")},
        content_type="multipart/form-data",
    )


def submission_count(app) -> int:
    with app.app_context():
        return get_db().execute("SELECT COUNT(*) FROM cartridge_submissions").fetchone()[0]


def repacked(data: bytes) -> bytes:
    """The same files in a new zip, in another order and with other compression."""
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in reversed(source.namelist()):
            zf.writestr(name, source.read(name))
    return output.getvalue()


def test_the_same_files_again_give_the_earlier_submission_back(app, client) -> None:
    first = upload(client, bundle_bytes(manifest=manifest()))
    again = upload(client, bundle_bytes(manifest=manifest()))
    repack = upload(client, repacked(bundle_bytes(manifest=manifest())))

    assert first.status_code == 200 and first.get_json()["duplicate"] is False
    for response in (again, repack):
        assert response.status_code == 200
        body = response.get_json()
        assert body["duplicate"] is True
        assert body["submission_id"] == first.get_json()["submission_id"]
        assert body["status"] == "pending"
    assert submission_count(app) == 1


def test_other_files_for_a_pending_version_are_refused(app, client) -> None:
    upload(client, bundle_bytes(manifest=manifest()))
    other = upload(client, bundle_bytes(manifest=manifest(title="Another title")))

    assert other.status_code == 409
    assert other.get_json()["code"] == "duplicate_version"
    assert submission_count(app) == 1


def test_a_published_version_takes_only_its_own_files_again(app, client) -> None:
    first = upload(client, bundle_bytes(manifest=manifest()))
    assert verify_submission(client, first.get_json()["submission_id"]).status_code == 200

    again = upload(client, bundle_bytes(manifest=manifest()))
    other = upload(client, bundle_bytes(manifest=manifest(title="Another title")))

    assert again.status_code == 200
    assert again.get_json()["duplicate"] is True and again.get_json()["status"] == "published"
    assert other.status_code == 409 and other.get_json()["code"] == "duplicate_version"
    game = client.get("/api/games/org.example.test").get_json()["game"]
    assert game["title"] == metadata()["title"]          # the published files were not replaced


def test_a_new_version_and_a_rejected_one_are_not_duplicates(app, client) -> None:
    first = upload(client, bundle_bytes(manifest=manifest()))
    rejected = client.post(f"/api/submissions/{first.get_json()['submission_id']}/reject", json={})
    assert rejected.status_code == 200

    after_rejection = upload(client, bundle_bytes(manifest=manifest(title="Fixed title")))
    new_version = upload(client, bundle_bytes(manifest=manifest(version="1.0.1")))

    assert after_rejection.status_code == 200 and after_rejection.get_json()["duplicate"] is False
    assert new_version.status_code == 200 and new_version.get_json()["duplicate"] is False


def test_a_published_version_without_a_submission_is_refused(app, client) -> None:
    # A version published another way (no submission to compare with) is never replaced.
    first = upload(client, bundle_bytes(manifest=manifest()))
    verify_submission(client, first.get_json()["submission_id"])
    with app.app_context():
        get_db().execute("DELETE FROM cartridge_submissions")
        get_db().commit()
    other = upload(client, bundle_bytes(manifest=manifest(title="Another title")))
    same = upload(client, bundle_bytes(manifest=manifest()))

    assert other.status_code == 409 and other.get_json()["code"] == "duplicate_version"
    assert same.status_code == 409                       # without a record, even the same files


def test_an_older_pending_duplicate_cannot_replace_published_files(app, client) -> None:
    published = upload(client, bundle_bytes(manifest=manifest()))
    verify_submission(client, published.get_json()["submission_id"])
    later = upload(client, bundle_bytes(manifest=manifest(version="1.0.1", title="Another title")))
    later_id = later.get_json()["submission_id"]
    # As a Store from before this rule could have it: a second pending submission for 1.0.0.
    with app.app_context():
        row = get_db().execute("SELECT metadata_json FROM cartridge_submissions WHERE id = ?", (later_id,)).fetchone()
        meta = {**json.loads(row["metadata_json"]), "version": "1.0.0"}
        get_db().execute(
            "UPDATE cartridge_submissions SET version = '1.0.0', metadata_json = ? WHERE id = ?",
            (json.dumps(meta), later_id),
        )
        get_db().commit()

    refused = verify_submission(client, later_id)

    assert refused.status_code == 409 and refused.get_json()["code"] == "duplicate_version"
    game = client.get("/api/games/org.example.test").get_json()["game"]
    assert game["title"] == metadata()["title"]


def make_token(client, **body):
    return client.post("/auth/tokens", json={"label": "Build machine", **body})


def test_a_token_expires_after_the_days_chosen(app, client) -> None:
    default = make_token(client)
    chosen = make_token(client, expires_in_days=30)

    assert default.status_code == 200 and chosen.status_code == 200
    with app.app_context():
        days = {
            row["id"]: row["days"]
            for row in get_db().execute(
                "SELECT id, CAST(ROUND(julianday(expires_at) - julianday(created_at)) AS INTEGER) AS days FROM api_tokens"
            )
        }
    assert days == {default.get_json()["id"]: TOKEN_DEFAULT_DAYS, chosen.get_json()["id"]: 30}
    listed = client.get("/auth/tokens", headers={"Accept": "application/json"}).get_json()["tokens"]
    assert {token["expires_at"] for token in listed} == {default.get_json()["expires_at"], chosen.get_json()["expires_at"]}


@pytest.mark.parametrize("days", [0, -1, 366, "soon", 1.5])
def test_a_token_lifetime_outside_1_to_365_days_is_refused(client, days) -> None:
    response = make_token(client, expires_in_days=days)

    assert response.status_code == 400
    assert "expires_in_days" in response.get_json()["error"]


def test_an_expired_token_is_refused_like_a_revoked_one(app, client) -> None:
    created = make_token(client, expires_in_days=1).get_json()
    reader = app.test_client()
    headers = {"Authorization": f"Bearer {created['token']}"}
    assert reader.get("/api/me", headers=headers).get_json()["user"]["authenticated"] is True

    with app.app_context():
        get_db().execute("UPDATE api_tokens SET expires_at = datetime('now', '-1 minute') WHERE id = ?", (created["id"],))
        get_db().commit()
    upload_with_token = reader.post(
        "/api/publish/bundle",
        headers=headers,
        data={"bundle": (io.BytesIO(bundle_bytes(manifest=manifest())), "bundle.zip")},
        content_type="multipart/form-data",
    )

    assert upload_with_token.status_code == 401
    assert upload_with_token.get_json()["code"] == "token_expired"
    # The Construction Kit reads this refusal from the text as well (its contract's token_expired rule).
    assert "token has expired" in upload_with_token.get_json()["error"]
    assert reader.get("/api/me", headers=headers).get_json()["user"]["authenticated"] is False


def test_tokens_from_before_expiry_get_the_default_lifetime_from_the_upgrade(app, client) -> None:
    created = make_token(client).get_json()
    with app.app_context():
        get_db().execute("UPDATE api_tokens SET expires_at = NULL WHERE id = ?", (created["id"],))
        get_db().commit()
        init_auth_db()
        days = get_db().execute(
            "SELECT CAST(ROUND(julianday(expires_at) - julianday('now')) AS INTEGER) FROM api_tokens WHERE id = ?",
            (created["id"],),
        ).fetchone()[0]
    assert days == TOKEN_DEFAULT_DAYS
    reader = app.test_client()
    me = reader.get("/api/me", headers={"Authorization": f"Bearer {created['token']}"}).get_json()
    assert me["user"]["authenticated"] is True
