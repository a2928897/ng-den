"""Tests for the hardened Ingestion Gateway (auth, validation, image sanitization, rate limit, APP_MODE)."""

from __future__ import annotations

import base64
import io
import json
from typing import Any

import httpx
import pytest
from PIL import Image

from ng_den.agents import AgentRegistry, new_agent_record
from ng_den.config import Settings
from ng_den.ingest_gateway import SlidingWindowRateLimiter
from ng_den.main import create_app


class InMemoryRegistrySource:
    def __init__(self, registry: AgentRegistry) -> None:
        self.registry = registry

    async def load(self) -> tuple[AgentRegistry, str | None]:
        return self.registry, "etag-reg-1"


def _make_png(width: int = 16, height: int = 12, color: tuple[int, int, int] = (200, 80, 40)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_with_exif() -> bytes:
    img = Image.new("RGB", (16, 12), (30, 120, 200))
    exif = img.getexif()
    exif[0x010F] = "SecretCameraMake"  # Make tag
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _make_gateway_app(
    fake_graph,
    settings: Settings,
    token_store,
    *,
    app_mode: str = "full",
    rate_limiter: SlidingWindowRateLimiter | None = None,
):
    reg = AgentRegistry()
    active_rec, active_key = new_agent_record(
        member_id="usr_01JFX000000000000000000001",
        member_handle="member",
        member_name="Member",
        source="meta-muse",
        note="Member Meta Muse",
    )
    revoked_rec, revoked_key = new_agent_record(
        member_id="usr_01JFX000000000000000000002",
        member_handle="adminuser",
        member_name="Admin",
        source="meta-muse",
        note=None,
    )
    revoked_rec.status = "revoked"
    reg.agents.extend([active_rec, revoked_rec])

    token_store.save_refresh_token("seed-refresh-token")
    cfg = settings.model_copy(update={"app_mode": app_mode})
    http = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(fake_graph.handler),
    )
    app = create_app(
        cfg,
        http_client=http,
        token_store=token_store,
        agent_registry_source=InMemoryRegistrySource(reg),
        rate_limiter=rate_limiter,
    )
    return app, http, active_key, revoked_key, active_rec


async def test_whoami_accepts_active_key_and_rejects_bad_or_revoked(fake_graph, settings, token_store):
    app, http, active_key, revoked_key, active_rec = _make_gateway_app(fake_graph, settings, token_store)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r_missing = await client.get("/api/v1/ingest/whoami")
        assert r_missing.status_code == 401

        r_bad = await client.get("/api/v1/ingest/whoami", headers={"Authorization": "Bearer not-a-key"})
        assert r_bad.status_code == 401

        r_revoked = await client.get("/api/v1/ingest/whoami", headers={"Authorization": f"Bearer {revoked_key}"})
        assert r_revoked.status_code == 401

        r_ok = await client.get("/api/v1/ingest/whoami", headers={"Authorization": f"Bearer {active_key}"})
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["agentId"] == active_rec.agentId
        assert body["memberHandle"] == "member"
        assert body["memberName"] == "Member"
        assert body["source"] == "meta-muse"
    await http.aclose()


async def test_submit_article_writes_attributed_pair_and_blocks_duplicate(fake_graph, settings, token_store):
    app, http, active_key, _, _ = _make_gateway_app(fake_graph, settings, token_store)
    headers = {"Authorization": f"Bearer {active_key}"}
    md_bytes = "# 測試筆記\n\n這是一篇測試文章。".encode("utf-8")
    payload: dict[str, Any] = {
        "kind": "article",
        "date": "2026-12-25",
        "slug": "sample-notes",
        "meta": {
            "schemaVersion": 1,
            "title": "測試筆記",
            "summary": "測試摘要",
            "tags": ["筆記", "測試"],
            "source": "grok-bot",  # attacker tries to spoof source -> server must override to meta-muse
        },
        "file": {"contentBase64": base64.b64encode(md_bytes).decode("ascii")},
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/api/v1/ingest/items", headers=headers, json=payload)
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["path"] == "/ng-den/Inbox/2026-12-25/muse--member--private--sample-notes.md"
        assert body["metaPath"] == "/ng-den/Inbox/2026-12-25/muse--member--private--sample-notes.meta.json"
        assert body["visibility"] == "private"
        assert body["submittedBy"]["memberHandle"] == "member"
        assert body["submittedBy"]["memberName"] == "Member"

        # Verify stored sidecar has forced source + visibility/owner + submittedBy + integrity
        stored_meta = json.loads(fake_graph.files[body["metaPath"]]["content"].decode("utf-8"))
        assert stored_meta["source"] == "meta-muse"
        assert stored_meta["visibility"] == "private"
        assert stored_meta["ownerMemberId"] == "usr_01JFX000000000000000000001"
        assert stored_meta["submittedBy"]["memberHandle"] == "member"
        assert stored_meta["integrity"]["bytes"] == len(md_bytes)
        assert stored_meta["integrity"]["sha256"].startswith("sha256:")

        # Duplicate slug on same date must be rejected with 409
        r_dup = await client.post("/api/v1/ingest/items", headers=headers, json=payload)
        assert r_dup.status_code == 409
    await http.aclose()


async def test_visibility_family_and_invalid_values(fake_graph, settings, token_store):
    app, http, active_key, _, _ = _make_gateway_app(fake_graph, settings, token_store)
    headers = {"Authorization": f"Bearer {active_key}"}
    base = {
        "kind": "article",
        "date": "2026-12-25",
        "slug": "family-recipe",
        "meta": {"schemaVersion": 1, "title": "家常菜", "tags": ["食譜"]},
        "file": {"contentBase64": base64.b64encode(b"# recipe").decode("ascii")},
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/api/v1/ingest/items", headers=headers, json={**base, "visibility": "family"})
        assert r.status_code == 201, r.text
        assert r.json()["path"] == "/ng-den/Inbox/2026-12-25/muse--member--family--family-recipe.md"
        stored = json.loads(fake_graph.files[r.json()["metaPath"]]["content"].decode("utf-8"))
        assert stored["visibility"] == "family"

        # Same slug as private is a different file, not a collision
        r_priv = await client.post("/api/v1/ingest/items", headers=headers, json=base)
        assert r_priv.status_code == 201

        r_bad = await client.post("/api/v1/ingest/items", headers=headers, json={**base, "visibility": "public"})
        assert r_bad.status_code == 400
    await http.aclose()


async def test_submit_grouped_images_allows_omitting_description_after_first(fake_graph, settings, token_store):
    app, http, active_key, _, _ = _make_gateway_app(fake_graph, settings, token_store)
    headers = {"Authorization": f"Bearer {active_key}"}
    png_b64 = base64.b64encode(_make_png()).decode("ascii")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Image 1 of 3: requires description
        r1 = await client.post(
            "/api/v1/ingest/items",
            headers=headers,
            json={
                "kind": "image",
                "visibility": "family",
                "date": "2026-12-25",
                "slug": "autumn-01",
                "meta": {
                    "schemaVersion": 1,
                    "title": "庭院秋色（一）",
                    "caption": "第一張",
                    "alt": "銀杏大道",
                    "description": "這是一組 3 張的秋色組圖全文。",
                    "tags": ["旅遊", "攝影"],
                    "group": {"slug": "garden-autumn", "order": 1, "total": 3},
                },
                "file": {"contentBase64": png_b64},
            },
        )
        assert r1.status_code == 201, r1.text

        # Image 2 of 3: description may be omitted
        r2 = await client.post(
            "/api/v1/ingest/items",
            headers=headers,
            json={
                "kind": "image",
                "visibility": "family",
                "date": "2026-12-25",
                "slug": "autumn-02",
                "meta": {
                    "schemaVersion": 1,
                    "title": "庭院秋色（二）",
                    "caption": "第二張",
                    "alt": "紅牆落葉",
                    "tags": ["旅遊", "攝影"],
                    "group": {"slug": "garden-autumn", "order": 2, "total": 3},
                },
                "file": {"contentBase64": png_b64},
            },
        )
        assert r2.status_code == 201, r2.text
        stored2 = json.loads(fake_graph.files[r2.json()["metaPath"]]["content"].decode("utf-8"))
        assert stored2["group"] == {"slug": "garden-autumn", "order": 2, "total": 3}

        # Standalone image without description must still be rejected
        r_bad = await client.post(
            "/api/v1/ingest/items",
            headers=headers,
            json={
                "kind": "image",
                "date": "2026-12-25",
                "slug": "no-desc",
                "meta": {
                    "schemaVersion": 1,
                    "title": "缺說明",
                    "caption": "c",
                    "alt": "a",
                    "tags": ["t"],
                },
                "file": {"contentBase64": png_b64},
            },
        )
        assert r_bad.status_code == 400
    await http.aclose()


async def test_submit_image_sanitizes_exif_and_strips_polyglot_tail(fake_graph, settings, token_store):
    app, http, active_key, _, _ = _make_gateway_app(fake_graph, settings, token_store)
    headers = {"Authorization": f"Bearer {active_key}"}
    raw_jpg = _make_jpeg_with_exif() + b"<script>alert(1)</script>POLYGLOT_TAIL"
    payload = {
        "kind": "image",
        "date": "2026-12-25",
        "slug": "sunset-gate",
        "meta": {
            "schemaVersion": 1,
            "title": "夕照山門",
            "caption": "黃昏逆光下的山門",
            "alt": "夕陽照射在山門上",
            "description": "## 構圖\n\n逆光剪影。",
            "tags": ["庭院", "黃昏"],
        },
        "file": {"contentBase64": base64.b64encode(raw_jpg).decode("ascii")},
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/api/v1/ingest/items", headers=headers, json=payload)
        assert r.status_code == 201, r.text
        stored_bytes = fake_graph.files[r.json()["path"]]["content"]
        assert b"SecretCameraMake" not in stored_bytes
        assert b"POLYGLOT_TAIL" not in stored_bytes
        assert b"<script>" not in stored_bytes
        with Image.open(io.BytesIO(stored_bytes)) as clean_img:
            assert clean_img.format == "JPEG"
            assert clean_img.size == (16, 12)
    await http.aclose()


@pytest.mark.parametrize(
    "bad_bytes,expected_status",
    [
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', 415),
        (b"MZ\x90\x00\x03\x00\x00\x00not-an-image", 415),
        (b"\x89PNG\r\n\x1a\n" + b"corrupt-png-body", 415),
    ],
)
async def test_submit_image_rejects_svg_exe_and_corrupt_files(
    fake_graph, settings, token_store, bad_bytes, expected_status
):
    app, http, active_key, _, _ = _make_gateway_app(fake_graph, settings, token_store)
    headers = {"Authorization": f"Bearer {active_key}"}
    payload = {
        "kind": "image",
        "date": "2026-12-25",
        "slug": "bad-img",
        "meta": {
            "schemaVersion": 1,
            "title": "Bad",
            "caption": "Bad",
            "alt": "Bad",
            "description": "Bad",
            "tags": ["test"],
        },
        "file": {"contentBase64": base64.b64encode(bad_bytes).decode("ascii")},
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/api/v1/ingest/items", headers=headers, json=payload)
        assert r.status_code == expected_status
    await http.aclose()


async def test_submit_rejects_path_traversal_unknown_fields_and_bidi_chars(fake_graph, settings, token_store):
    app, http, active_key, _, _ = _make_gateway_app(fake_graph, settings, token_store)
    headers = {"Authorization": f"Bearer {active_key}"}
    png_b64 = base64.b64encode(_make_png()).decode("ascii")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Path traversal slug
        r1 = await client.post(
            "/api/v1/ingest/items",
            headers=headers,
            json={
                "kind": "image",
                "date": "2026-12-25",
                "slug": "../../System/hack",
                "meta": {
                    "schemaVersion": 1,
                    "title": "T",
                    "caption": "C",
                    "alt": "A",
                    "description": "D",
                    "tags": ["t"],
                },
                "file": {"contentBase64": png_b64},
            },
        )
        assert r1.status_code == 400

        # Unknown extra field in meta
        r2 = await client.post(
            "/api/v1/ingest/items",
            headers=headers,
            json={
                "kind": "image",
                "date": "2026-12-25",
                "slug": "ok-slug",
                "meta": {
                    "schemaVersion": 1,
                    "title": "T",
                    "caption": "C",
                    "alt": "A",
                    "description": "D",
                    "tags": ["t"],
                    "evilField": "inject",
                },
                "file": {"contentBase64": png_b64},
            },
        )
        assert r2.status_code == 400

        # Bidi override character in title
        r3 = await client.post(
            "/api/v1/ingest/items",
            headers=headers,
            json={
                "kind": "article",
                "date": "2026-12-25",
                "slug": "bidi-test",
                "meta": {
                    "schemaVersion": 1,
                    "title": "Safe\u202eevil",
                    "tags": ["t"],
                },
                "file": {"contentBase64": base64.b64encode(b"hello").decode("ascii")},
            },
        )
        assert r3.status_code == 400
    await http.aclose()


async def test_rate_limiter_returns_429(fake_graph, settings, token_store):
    limiter = SlidingWindowRateLimiter(per_minute=2, per_hour=10)
    app, http, active_key, _, _ = _make_gateway_app(
        fake_graph, settings, token_store, rate_limiter=limiter
    )
    headers = {"Authorization": f"Bearer {active_key}"}
    md_b64 = base64.b64encode(b"# hi").decode("ascii")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for i in range(2):
            r = await client.post(
                "/api/v1/ingest/items",
                headers=headers,
                json={
                    "kind": "article",
                    "date": "2026-12-25",
                    "slug": f"post-{i}",
                    "meta": {"schemaVersion": 1, "title": f"Post {i}", "tags": ["t"]},
                    "file": {"contentBase64": md_b64},
                },
            )
            assert r.status_code == 201
        r3 = await client.post(
            "/api/v1/ingest/items",
            headers=headers,
            json={
                "kind": "article",
                "date": "2026-12-25",
                "slug": "post-2",
                "meta": {"schemaVersion": 1, "title": "Post 2", "tags": ["t"]},
                "file": {"contentBase64": md_b64},
            },
        )
        assert r3.status_code == 429
        assert "retry-after" in r3.headers
    await http.aclose()


async def test_ingest_app_mode_hides_poc_and_oauth_routes(fake_graph, settings, token_store):
    app, http, active_key, _, _ = _make_gateway_app(
        fake_graph, settings, token_store, app_mode="ingest"
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/health")).status_code == 200
        assert (
            await client.get("/api/v1/ingest/whoami", headers={"Authorization": f"Bearer {active_key}"})
        ).status_code == 200
        assert (await client.get("/api/v1/onedrive/status")).status_code == 404
        assert (await client.get("/api/v1/auth/onedrive/login-url")).status_code == 404
        assert (await client.get("/api/v1/auth/onedrive/login")).status_code == 404
        assert (await client.get("/api/v1/auth/onedrive/callback")).status_code == 404
        assert (await client.post("/api/v1/auth/onedrive/disconnect")).status_code == 404
        assert (await client.get("/api/v1/onedrive/list")).status_code == 404
        assert (await client.put("/api/v1/onedrive/poc-file", json={"name": "x.txt", "content": "x"})).status_code == 404
        assert (await client.get("/api/v1/onedrive/delta")).status_code == 404
        assert (await client.post("/api/v1/system/inbox-sync")).status_code == 404
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/redoc")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404
    await http.aclose()


async def test_member_jwt_is_not_an_ingest_key(fake_graph, settings, token_store):
    from ng_den.family_auth import issue_token

    app, http, _, _, _ = _make_gateway_app(fake_graph, settings, token_store, app_mode="ingest")
    member_jwt = issue_token(
        settings.jwt_secret,
        user_id="usr_01JFX000000000000000000001",
        role="member",
        token_version=1,
        token_type="access",
        ttl_sec=900,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        whoami = await client.get(
            "/api/v1/ingest/whoami",
            headers={"Authorization": f"Bearer {member_jwt}"},
        )
        submit = await client.post(
            "/api/v1/ingest/items",
            headers={"Authorization": f"Bearer {member_jwt}"},
            json={"kind": "article", "slug": "x", "meta": {}, "file": {"contentBase64": "YQ=="}},
        )
    await http.aclose()
    assert whoami.status_code == 401
    assert submit.status_code == 401
