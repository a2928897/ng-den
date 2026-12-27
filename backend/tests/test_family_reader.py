"""Family reader backend: login, catalog, articles, media, likes and comments."""

from __future__ import annotations

import io
import json

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from family_fakes import ROOT, FakeFamilyGraph
from ng_den.archive import ArchiveJob
from ng_den.config import Settings
from ng_den.family_auth import hash_password
from ng_den.ids import new_id
from ng_den.main import create_app
from ng_den.onedrive import FileTokenStore, MicrosoftAuthService, OneDriveAdapter

OWNER_ID = "usr_01JFZ3AAAAAAAAAAAAAAAAAAAA"
MEMBER_ID = "usr_01JFZ4AAAAAAAAAAAAAAAAAAAA"
ADMIN_ID = "usr_01JFZ5AAAAAAAAAAAAAAAAAAAA"
GUEST_ID = "usr_01JFZ6AAAAAAAAAAAAAAAAAAAA"
OWNER_PASSWORD = "Owner-Read-9"
MEMBER_PASSWORD = "Member-Read-9"
ADMIN_PASSWORD = "Admin-Read-99"
GUEST_PASSWORD = "Guest-Read-9"


def _png() -> bytes:
    image = Image.new("RGB", (64, 48), (180, 90, 40))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _members_doc() -> dict:
    return {
        "schemaVersion": 1,
        "revision": 1,
        "members": [
            {
                "userId": OWNER_ID,
                "displayName": "Owner",
                "avatarColor": "#3b6ea5",
                "username": "owner",
                "role": "owner",
                "status": "active",
                "createdAt": "2026-12-25T10:00:00+08:00",
            },
            {
                "userId": MEMBER_ID,
                "displayName": "Member",
                "avatarColor": "#a5523b",
                "username": "member",
                "role": "member",
                "status": "active",
                "createdAt": "2026-12-25T10:30:00+08:00",
            },
            {
                "userId": ADMIN_ID,
                "displayName": "Admin",
                "avatarColor": "#3b8a5a",
                "username": "adminuser",
                "role": "admin",
                "status": "active",
                "createdAt": "2026-12-25T10:40:00+08:00",
            },
            {
                "userId": GUEST_ID,
                "displayName": "Guest",
                "avatarColor": "#666666",
                "username": "guest",
                "role": "viewer",
                "status": "active",
                "createdAt": "2026-12-25T10:50:00+08:00",
            },
        ],
    }


def _credentials_doc() -> dict:
    def row(password: str) -> dict:
        return {
            "passwordHash": hash_password(password),
            "mustChangePassword": False,
            "passwordChangedAt": "2026-12-25T10:30:00+08:00",
            "tokenVersion": 1,
            "failedLoginCount": 0,
            "lockedUntil": None,
        }

    return {
        "schemaVersion": 1,
        "revision": 1,
        "credentials": {
            OWNER_ID: row(OWNER_PASSWORD),
            MEMBER_ID: row(MEMBER_PASSWORD),
            ADMIN_ID: row(ADMIN_PASSWORD),
            GUEST_ID: row(GUEST_PASSWORD),
        },
    }


def _seed_users(graph: FakeFamilyGraph) -> None:
    graph.put(f"{ROOT}/UserData/members.json", json.dumps(_members_doc(), ensure_ascii=False))
    graph.put(f"{ROOT}/System/credentials.json", json.dumps(_credentials_doc(), ensure_ascii=False))


def _put_article(graph: FakeFamilyGraph, *, visibility: str, owner: str, slug: str, handle: str) -> None:
    name = f"muse--{handle}--{visibility}--{slug}"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-24")
    graph.put(f"{ROOT}/Inbox/2026-12-24/{name}.md", f"# {slug}\n\nFamily reader article.\n")
    graph.put(
        f"{ROOT}/Inbox/2026-12-24/{name}.meta.json",
        json.dumps(
            {
                "schemaVersion": 1,
                "title": slug,
                "summary": "A short article.",
                "tags": ["tech"],
                "source": "meta-muse",
                "visibility": visibility,
                "ownerMemberId": owner,
                "createdAt": "2026-12-24T08:00:00+08:00",
            },
            ensure_ascii=False,
        ),
    )


def _put_grouped_image(
    graph: FakeFamilyGraph,
    *,
    visibility: str,
    owner: str,
    slug: str,
    handle: str,
    order: int,
    total: int = 2,
    group_slug: str = "shared-private-group",
) -> None:
    name = f"muse--{handle}--{visibility}--{slug}"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-24")
    graph.put(f"{ROOT}/Inbox/2026-12-24/{name}.png", _png())
    payload = {
        "schemaVersion": 1,
        "title": f"{slug}-{order}",
        "caption": "A caption.",
        "alt": "Alt text",
        "tags": ["life"],
        "source": "meta-muse",
        "visibility": visibility,
        "ownerMemberId": owner,
        "createdAt": "2026-12-24T18:30:00+08:00",
        "group": {"slug": group_slug, "order": order, "total": total},
    }
    if order == 1:
        payload["description"] = "Full description"
    graph.put(
        f"{ROOT}/Inbox/2026-12-24/{name}.meta.json",
        json.dumps(payload, ensure_ascii=False),
    )


def _put_image(graph: FakeFamilyGraph, *, visibility: str, owner: str, slug: str, handle: str) -> None:
    name = f"muse--{handle}--{visibility}--{slug}"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-24")
    graph.put(f"{ROOT}/Inbox/2026-12-24/{name}.png", _png())
    graph.put(
        f"{ROOT}/Inbox/2026-12-24/{name}.meta.json",
        json.dumps(
            {
                "schemaVersion": 1,
                "title": slug,
                "caption": "A caption.",
                "alt": "Alt text",
                "description": "Full description",
                "tags": ["life"],
                "source": "meta-muse",
                "visibility": visibility,
                "ownerMemberId": owner,
                "createdAt": "2026-12-24T18:30:00+08:00",
            },
            ensure_ascii=False,
        ),
    )


def _adapter(settings: Settings, token_store: FileTokenStore, graph: FakeFamilyGraph) -> OneDriveAdapter:
    token_store.save_refresh_token("seed-refresh-token")
    client = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(graph.handler),
        timeout=10.0,
    )
    auth = MicrosoftAuthService(settings, token_store, client)
    return OneDriveAdapter(auth, client)


def _client(settings: Settings, token_store: FileTokenStore, graph: FakeFamilyGraph, **kwargs) -> TestClient:
    token_store.save_refresh_token("seed-refresh-token")
    http = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(graph.handler),
        timeout=10.0,
    )
    app = create_app(settings, http_client=http, token_store=token_store, **kwargs)
    return TestClient(app)


def _login(client: TestClient, username: str, password: str) -> dict:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "passwordHash" not in json.dumps(body)
    return body


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


async def _archive(settings: Settings, token_store: FileTokenStore, graph: FakeFamilyGraph) -> None:
    result = await ArchiveJob(_adapter(settings, token_store, graph), ROOT).run()
    assert result.errors == []


def test_login_and_me(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        me = client.get("/api/v1/me", headers=_auth(tokens))
        members = client.get("/api/v1/members", headers=_auth(tokens))
    assert me.status_code == 200
    assert me.json()["userId"] == MEMBER_ID
    assert me.json()["role"] == "member"
    assert members.status_code == 200
    names = {row["displayName"] for row in members.json()["members"]}
    assert names == {"Owner", "Member", "Admin", "Guest"}
    assert all("passwordHash" not in row and "username" not in row for row in members.json()["members"])


def test_login_hides_unknown_user_and_locks_after_failures(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        missing = client.post("/api/v1/auth/login", json={"username": "nobody", "password": "whatever1"})
        wrong = client.post("/api/v1/auth/login", json={"username": "member", "password": "wrong-password"})
        for _ in range(4):
            client.post("/api/v1/auth/login", json={"username": "member", "password": "wrong-password"})
        locked = client.post("/api/v1/auth/login", json={"username": "member", "password": MEMBER_PASSWORD})
    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert missing.json()["detail"] == wrong.json()["detail"] == "帳號或密碼錯誤"
    assert locked.status_code == 401


def test_refresh_logout_and_password_change_invalidate_tokens(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        refreshed = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
        assert refreshed.status_code == 200
        logout = client.post(
            "/api/v1/auth/logout",
            json={"refreshToken": tokens["refreshToken"]},
            headers=_auth(tokens),
        )
        assert logout.status_code == 200
        reuse = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
        assert reuse.status_code == 401
        tokens = _login(client, "member", MEMBER_PASSWORD)
        changed = client.put(
            "/api/v1/me/password",
            json={"oldPassword": MEMBER_PASSWORD, "newPassword": "Member-Newpass-9"},
            headers=_auth(tokens),
        )
        assert changed.status_code == 200
        stale = client.get("/api/v1/me", headers=_auth(tokens))
        fresh = client.get("/api/v1/me", headers=_auth(changed.json()))
    assert stale.status_code == 401
    assert fresh.status_code == 200


def test_must_change_password_blocks_catalog(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    credentials = _credentials_doc()
    credentials["credentials"][MEMBER_ID]["mustChangePassword"] = True
    graph.put(f"{ROOT}/System/credentials.json", json.dumps(credentials))
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        blocked = client.get("/api/v1/catalog/family/manifest", headers=_auth(tokens))
        me = client.get("/api/v1/me", headers=_auth(tokens))
    assert tokens["mustChangePassword"] is True
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "mustChangePassword"
    assert me.status_code == 200


async def test_catalog_article_image_and_private_isolation(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_article(graph, visibility="family", owner=OWNER_ID, slug="family-notes", handle="owner")
    _put_article(graph, visibility="private", owner=MEMBER_ID, slug="member-notes", handle="member")
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)

    family_articles = json.loads(graph.files[f"{ROOT}/Catalog/family/articles-2026.json"])
    family_images = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    private_articles = json.loads(graph.files[f"{ROOT}/Catalog/private/{MEMBER_ID}/articles-2026.json"])
    family_article_id = family_articles["items"][0]["id"]
    family_image_id = family_images["items"][0]["id"]
    private_article_id = private_articles["items"][0]["id"]

    with _client(settings, token_store, graph) as client:
        member = _login(client, "member", MEMBER_PASSWORD)
        owner = _login(client, "owner", OWNER_PASSWORD)
        unauth = client.get("/api/v1/catalog/family/manifest")
        manifest = client.get("/api/v1/catalog/family/manifest", headers=_auth(member))
        articles = client.get("/api/v1/catalog/family/articles-2026.json", headers=_auth(member))
        tag_stats = client.get("/api/v1/catalog/family/tag-stats.json", headers=_auth(member))
        unchanged = client.get(
            "/api/v1/catalog/family/articles-2026.json",
            headers=_auth(member),
            params={"sinceVersion": articles.json()["revision"]},
        )
        article = client.get(f"/api/v1/articles/{family_article_id}", headers=_auth(member))
        image = client.get(f"/api/v1/images/{family_image_id}", headers=_auth(member))
        own_private = client.get(f"/api/v1/articles/{private_article_id}", headers=_auth(member))
        owner_sees_private = client.get(f"/api/v1/articles/{private_article_id}", headers=_auth(owner))
        owner_private_catalog = client.get(
            f"/api/v1/catalog/private/articles-2026.json", headers=_auth(owner)
        )
        etag = manifest.headers["etag"]
        cached = client.get(
            "/api/v1/catalog/family/manifest",
            headers={**_auth(member), "If-None-Match": etag},
        )

    assert unauth.status_code == 401
    assert manifest.status_code == 200
    assert articles.status_code == 200
    assert tag_stats.status_code == 200
    assert tag_stats.json()["tags"]
    assert unchanged.status_code == 304
    assert cached.status_code == 304
    assert article.status_code == 200
    assert "Family reader article" in article.json()["markdown"]
    assert image.status_code == 200
    assert image.json()["meta"]["description"] == "Full description"
    assert own_private.status_code == 200
    assert owner_sees_private.status_code == 404
    assert owner_private_catalog.status_code == 404


async def test_protected_media_requires_login_and_hides_private_images(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    _put_image(graph, visibility="private", owner=MEMBER_ID, slug="member-photo", handle="member")
    await _archive(settings, token_store, graph)
    family_id = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])["items"][0]["id"]
    private_id = json.loads(graph.files[f"{ROOT}/Catalog/private/{MEMBER_ID}/images-2026.json"])["items"][0]["id"]

    with _client(settings, token_store, graph) as client:
        member = _login(client, "member", MEMBER_PASSWORD)
        owner = _login(client, "owner", OWNER_PASSWORD)
        unauth = client.get(f"/api/v1/media/{family_id}/thumb")
        thumb = client.get(f"/api/v1/media/{family_id}/thumb", headers=_auth(member))
        display = client.get(f"/api/v1/media/{family_id}/display", headers=_auth(member))
        original = client.get(f"/api/v1/media/{family_id}/original", headers=_auth(member))
        own_private = client.get(f"/api/v1/media/{private_id}/thumb", headers=_auth(member))
        hidden = client.get(f"/api/v1/media/{private_id}/thumb", headers=_auth(owner))

    assert unauth.status_code == 401
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/webp"
    assert display.status_code == 200
    assert original.status_code == 200
    assert original.headers["content-type"] == "image/png"
    assert own_private.status_code == 200
    assert hidden.status_code == 404


async def test_grouped_private_images_stay_hidden_from_other_members(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_grouped_image(
        graph,
        visibility="private",
        owner=MEMBER_ID,
        slug="member-group-01",
        handle="member",
        order=1,
    )
    _put_grouped_image(
        graph,
        visibility="private",
        owner=MEMBER_ID,
        slug="member-group-02",
        handle="member",
        order=2,
    )
    _put_grouped_image(
        graph,
        visibility="private",
        owner=OWNER_ID,
        slug="owner-group-01",
        handle="owner",
        order=1,
    )
    _put_grouped_image(
        graph,
        visibility="private",
        owner=OWNER_ID,
        slug="owner-group-02",
        handle="owner",
        order=2,
    )
    await _archive(settings, token_store, graph)
    member_items = json.loads(graph.files[f"{ROOT}/Catalog/private/{MEMBER_ID}/images-2026.json"])["items"]
    owner_items = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER_ID}/images-2026.json"])["items"]
    member_ids = [item["id"] for item in member_items]
    owner_ids = [item["id"] for item in owner_items]

    with _client(settings, token_store, graph) as client:
        member = _login(client, "member", MEMBER_PASSWORD)
        owner = _login(client, "owner", OWNER_PASSWORD)
        member_catalog = client.get("/api/v1/catalog/private/images-2026.json", headers=_auth(member))
        owner_catalog = client.get("/api/v1/catalog/private/images-2026.json", headers=_auth(owner))
        member_reads_own = [client.get(f"/api/v1/images/{image_id}", headers=_auth(member)) for image_id in member_ids]
        owner_reads_member = [client.get(f"/api/v1/images/{image_id}", headers=_auth(owner)) for image_id in member_ids]
        owner_media_member = [
            client.get(f"/api/v1/media/{image_id}/thumb", headers=_auth(owner)) for image_id in member_ids
        ]
        member_reads_owner = [client.get(f"/api/v1/images/{image_id}", headers=_auth(member)) for image_id in owner_ids]

    assert member_catalog.status_code == 200
    catalog_ids = {item["id"] for item in member_catalog.json()["items"]}
    assert catalog_ids == set(member_ids)
    assert owner_catalog.status_code == 200
    owner_catalog_ids = {item["id"] for item in owner_catalog.json()["items"]}
    assert owner_catalog_ids == set(owner_ids)
    assert catalog_ids.isdisjoint(owner_catalog_ids)
    assert all(response.status_code == 200 for response in member_reads_own)
    assert all(response.status_code == 404 for response in owner_reads_member)
    assert all(response.status_code == 404 for response in owner_media_member)
    assert all(response.status_code == 404 for response in member_reads_owner)


async def test_likes_comments_roles_and_idempotency(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    image_id = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])["items"][0]["id"]
    like_op = new_id("op")
    comment_op = new_id("op")
    reply_op = new_id("op")
    comment_id = new_id("cmt")
    reply_id = new_id("cmt")

    with _client(settings, token_store, graph) as client:
        member = _login(client, "member", MEMBER_PASSWORD)
        admin = _login(client, "adminuser", ADMIN_PASSWORD)
        guest = _login(client, "guest", GUEST_PASSWORD)
        like = client.put(
            f"/api/v1/interactions/image/{image_id}/like",
            headers={**_auth(member), "Idempotency-Key": like_op},
        )
        like_again = client.put(
            f"/api/v1/interactions/image/{image_id}/like",
            headers={**_auth(member), "Idempotency-Key": like_op},
        )
        comment = client.post(
            f"/api/v1/interactions/image/{image_id}/comments",
            headers={**_auth(member), "Idempotency-Key": comment_op},
            json={"id": comment_id, "body": "石階的引導線很漂亮。", "authorId": ADMIN_ID},
        )
        reply = client.post(
            f"/api/v1/interactions/image/{image_id}/comments",
            headers={**_auth(admin), "Idempotency-Key": reply_op},
            json={"id": reply_id, "body": "這是去年去的那次嗎？", "parentId": comment_id},
        )
        guest_like = client.put(
            f"/api/v1/interactions/image/{image_id}/like",
            headers={**_auth(guest), "Idempotency-Key": new_id("op")},
        )
        edited = client.patch(
            f"/api/v1/interactions/image/{image_id}/comments/{comment_id}",
            headers={**_auth(member), "Idempotency-Key": new_id("op")},
            json={"body": "石階的引導線很漂亮，可以當作構圖範例。"},
        )
        admin_edit = client.patch(
            f"/api/v1/interactions/image/{image_id}/comments/{comment_id}",
            headers={**_auth(admin), "Idempotency-Key": new_id("op")},
            json={"body": "不該成功"},
        )
        deleted = client.delete(
            f"/api/v1/interactions/image/{image_id}/comments/{comment_id}",
            headers={**_auth(admin), "Idempotency-Key": new_id("op")},
        )
        summary = client.get("/api/v1/interactions/summary", params={"year": 2026}, headers=_auth(member))
        detail = client.get(f"/api/v1/interactions/image/{image_id}", headers=_auth(member))
        cached = client.get(
            f"/api/v1/interactions/image/{image_id}",
            headers={**_auth(member), "If-None-Match": detail.headers["etag"]},
        )

    assert like.status_code == 200
    assert like_again.status_code == 200
    assert like.json()["likes"][0]["userId"] == MEMBER_ID
    assert comment.status_code == 200
    assert comment.json()["comments"][0]["authorId"] == MEMBER_ID
    assert reply.status_code == 200
    assert guest_like.status_code == 403
    assert edited.status_code == 200
    assert admin_edit.status_code == 403
    assert deleted.status_code == 200
    deleted_comment = next(row for row in deleted.json()["comments"] if row["id"] == comment_id)
    assert deleted_comment["deletedAt"]
    assert summary.status_code == 200
    assert summary.json()["items"][image_id]["likedBy"] == [MEMBER_ID]
    assert summary.json()["items"][image_id]["commentCount"] == 1
    assert cached.status_code == 304


def test_ingest_mode_hides_family_login(settings, token_store):
    graph = FakeFamilyGraph()
    cfg = settings.model_copy(update={"app_mode": "ingest"})
    with _client(cfg, token_store, graph) as client:
        assert client.post("/api/v1/auth/login", json={"username": "member", "password": MEMBER_PASSWORD}).status_code == 404
        assert client.get("/health").status_code == 200


def test_family_routes_require_auth_except_login_refresh_and_health(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/me").status_code == 401
        assert client.get("/api/v1/members").status_code == 401
        assert client.get("/api/v1/auth/onedrive/login-url").status_code == 401
