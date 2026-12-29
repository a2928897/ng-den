"""Archive job tests against an in-memory Microsoft Graph stand-in."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from collections.abc import Callable
from urllib.parse import unquote

import httpx
from PIL import Image

from ng_den.archive import ArchiveJob
from ng_den.onedrive import MicrosoftAuthService, OneDriveAdapter

OWNER = "usr_01MANTVSDQXPPA9RDRCXF4GY8A"
ROOT = "/ng-den"


class FakeArchiveGraph:
    """Path-addressed Graph fake that stores folders and file bytes."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.files: dict[str, bytes] = {}
        self.folders: set[str] = set()
        self.fail_paths: set[str] = set()
        self.modified: dict[str, str] = {}
        self.delta_status: int | None = None
        # Called with method and path before each path request; raise to fail it.
        self.before: Callable[[str, str], None] | None = None
        self._ids: dict[str, str] = {}
        self._versions: dict[str, int] = {}
        self._seq = 0
        for folder in (
            ROOT,
            f"{ROOT}/Inbox",
            f"{ROOT}/Content",
            f"{ROOT}/Catalog",
            f"{ROOT}/System",
            f"{ROOT}/UserData",
        ):
            self.folders.add(folder)

    def put(self, path: str, data: bytes | str) -> None:
        path = _norm(path)
        self._ensure_parents(path)
        self._store(path, data.encode("utf-8") if isinstance(data, str) else data)

    def _store(self, path: str, data: bytes) -> None:
        self.files[path] = data
        self._versions[path] = self._versions.get(path, 0) + 1

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        url = unquote(str(request.url))
        method = request.method

        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(
                200,
                json={
                    "access_token": "fake-access-token",
                    "refresh_token": "fake-refresh-token",
                    "expires_in": 3600,
                },
            )
        if url.endswith("/v1.0/me/drive"):
            return httpx.Response(200, json={"id": "drive-1", "name": "OneDrive", "quota": {}})

        if ":/delta" in url or "/root/delta" in url or "deltatoken=" in url:
            if self.delta_status:
                status = self.delta_status
                self.delta_status = None
                return httpx.Response(status, json={"error": {"code": "resyncRequired"}})
            inbox_prefix = f"{ROOT}/Inbox/"
            items = []
            for path, data in self.files.items():
                if path.startswith(inbox_prefix):
                    items.append(self._item(path, folder=False))
            token = "token-2" if "deltatoken=" in url else "token-1"
            return httpx.Response(
                200,
                json={
                    "value": items,
                    "@odata.deltaLink": (
                        "https://graph.microsoft.com/v1.0/me/drive/root:/ng-den/Inbox:/delta"
                        f"?$deltatoken={token}"
                    ),
                },
            )

        path = _path_from_url(url)
        if path is None:
            return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

        if self.before is not None:
            self.before(method, path)

        if path in self.fail_paths and method in {"PUT", "POST"}:
            return httpx.Response(500, json={"error": {"code": "generalException"}})

        if url.rstrip("/").endswith(":/children") or ":/children" in url:
            if method == "POST":
                name = json.loads(request.content.decode("utf-8"))["name"]
                child = _norm(f"{path}/{name}")
                if child in self.folders or child in self.files:
                    return httpx.Response(409, json={"error": {"code": "nameAlreadyExists"}})
                if path not in self.folders and path != "/":
                    return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
                self.folders.add(child)
                return httpx.Response(201, json=self._item(child, folder=True))
            if path not in self.folders:
                return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
            return httpx.Response(200, json={"value": self._children(path)})

        if ":/content" in url:
            if method == "PUT":
                if "conflictBehavior=fail" in url and path in self.files:
                    return httpx.Response(409, json={"error": {"code": "nameAlreadyExists"}})
                parent = path.rsplit("/", 1)[0] or "/"
                if parent not in self.folders:
                    return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
                expected = request.headers.get("if-match")
                if expected and (path not in self.files or expected != self._item(path, folder=False)["eTag"]):
                    return httpx.Response(412, json={"error": {"code": "preconditionFailed"}})
                self._store(path, request.content)
                return httpx.Response(200, json=self._item(path, folder=False))
            if path not in self.files:
                return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
            return httpx.Response(200, content=self.files[path])

        if method == "DELETE":
            if path in self.files:
                del self.files[path]
                return httpx.Response(204)
            if path in self.folders:
                self.folders.remove(path)
                return httpx.Response(204)
            return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

        if path in self.files:
            return httpx.Response(200, json=self._item(path, folder=False))
        if path in self.folders:
            return httpx.Response(200, json=self._item(path, folder=True))
        return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

    def _children(self, folder: str) -> list[dict]:
        prefix = folder.rstrip("/") + "/"
        names: dict[str, bool] = {}
        for path in self.folders:
            if path.startswith(prefix) and "/" not in path[len(prefix) :]:
                names[path[len(prefix) :]] = True
        for path in self.files:
            if path.startswith(prefix) and "/" not in path[len(prefix) :]:
                names[path[len(prefix) :]] = False
        items = []
        for name, is_folder in sorted(names.items()):
            items.append(self._item(f"{folder}/{name}", folder=is_folder))
        return items

    def _item(self, path: str, *, folder: bool) -> dict:
        item_id = self._ids.setdefault(path, self._next_id())
        payload = {
            "id": item_id,
            "name": path.rsplit("/", 1)[-1],
            "eTag": f'"etag-{item_id}-{self._versions.get(path, 0)}"',
            "size": 0 if folder else len(self.files.get(path, b"")),
            "lastModifiedDateTime": self.modified.get(path, "2026-12-01T00:00:00Z"),
        }
        if folder:
            payload["folder"] = {}
        return payload

    def _next_id(self) -> str:
        self._seq += 1
        return f"item-{self._seq}"

    def _ensure_parents(self, path: str) -> None:
        parts = [part for part in path.strip("/").split("/") if part]
        current = ""
        for part in parts[:-1]:
            current = f"{current}/{part}"
            self.folders.add(current)


def _norm(path: str) -> str:
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/"


def _path_from_url(url: str) -> str | None:
    marker = "/me/drive/root:"
    if marker not in url:
        return None
    rest = url.split(marker, 1)[1]
    rest = rest.split(":/", 1)[0].rstrip(":")
    return _norm(rest)


def _png(width: int = 64, height: int = 48, color: tuple[int, int, int] = (180, 90, 40)) -> bytes:
    image = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _sidecar(**fields) -> str:
    payload = {
        "schemaVersion": 1,
        "title": "Evening gate",
        "tags": ["life"],
        "source": "meta-muse",
        "visibility": "private",
        "ownerMemberId": OWNER,
        "createdAt": "2026-12-14T08:00:00+08:00",
    }
    payload.update(fields)
    return json.dumps(payload, ensure_ascii=False)


def _adapter(settings, token_store, graph: FakeArchiveGraph) -> OneDriveAdapter:
    token_store.save_refresh_token("seed-refresh-token")
    client = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(graph.handler),
        timeout=10.0,
    )
    auth = MicrosoftAuthService(settings, token_store, client)
    return OneDriveAdapter(auth, client)


def _job(settings, token_store, graph: FakeArchiveGraph) -> ArchiveJob:
    return ArchiveJob(_adapter(settings, token_store, graph), ROOT)


async def test_private_article_archives_and_cleans_inbox(settings, token_store):
    graph = FakeArchiveGraph()
    body = "# Kubernetes notes\n\nA short private article.\n"
    name = "muse--owner--private--ax-agent-workloads"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-14")
    graph.put(f"{ROOT}/Inbox/2026-12-14/{name}.md", body)
    graph.put(
        f"{ROOT}/Inbox/2026-12-14/{name}.meta.json",
        _sidecar(title="AX workloads", summary="Notes on agent workloads."),
    )

    result = await _job(settings, token_store, graph).run()

    assert result.errors == []
    assert len(result.archived) == 1
    content_id = result.archived[0]["contentId"]
    assert content_id.startswith("art_")
    article_path = f"{ROOT}/Content/Private/{OWNER}/Articles/2026/12/{content_id}.md"
    meta_path = f"{ROOT}/Content/Private/{OWNER}/Articles/2026/12/{content_id}.meta.json"
    assert graph.files[article_path] == body.encode("utf-8")
    meta = json.loads(graph.files[meta_path])
    assert meta["id"] == content_id
    assert meta["revision"] == 1
    assert meta["visibility"] == "private"
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER}/articles-2026.json"])
    assert catalog["items"][0]["id"] == content_id
    assert catalog["items"][0]["summary"] == "Notes on agent workloads."
    stats = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER}/tag-stats.json"])
    assert stats["tags"]["life"]["articles"] == 1
    manifest = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER}/manifest.json"])
    assert manifest["catalogVersion"] == 1
    assert f"{ROOT}/Inbox/2026-12-14/{name}.md" not in graph.files
    assert f"{ROOT}/Inbox/2026-12-14/{name}.meta.json" not in graph.files
    state = json.loads(graph.files[f"{ROOT}/System/ingestion-state.json"])
    assert any(item["contentId"] == content_id for item in state["items"].values())


async def test_family_image_writes_variants_and_family_catalog(settings, token_store):
    graph = FakeArchiveGraph()
    image = _png(800, 600)
    name = "muse--owner--family--garden-watch-light"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-11")
    graph.put(f"{ROOT}/Inbox/2026-12-11/{name}.png", image)
    graph.put(
        f"{ROOT}/Inbox/2026-12-11/{name}.meta.json",
        _sidecar(
            title="Garden light",
            caption="A lantern sits beside the garden path.",
            alt="A lantern beside a garden path",
            description="## Scene\n\nA lantern is beside the garden path.",
            visibility="family",
            tags=["family", "garden"],
        ),
    )

    result = await _job(settings, token_store, graph).run()

    assert result.errors == []
    content_id = result.archived[0]["contentId"]
    assert content_id.startswith("img_")
    folder = f"{ROOT}/Content/Family/Images/2026/12/{content_id}"
    assert graph.files[f"{folder}/original.png"] == image
    assert f"{folder}/display.webp" in graph.files
    assert f"{folder}/thumb.webp" in graph.files
    with Image.open(io.BytesIO(graph.files[f"{folder}/display.webp"])) as display:
        assert max(display.size) <= 1600
        assert display.format == "WEBP"
    with Image.open(io.BytesIO(graph.files[f"{folder}/thumb.webp"])) as thumb:
        assert max(thumb.size) <= 480
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    item = catalog["items"][0]
    assert item["id"] == content_id
    assert item["visibility"] == "family"
    assert item["width"] == 800
    assert item["height"] == 600
    assert item["dominantColor"].startswith("#")
    assert isinstance(item["blurhash"], str) and len(item["blurhash"]) > 6
    assert f"{ROOT}/Content/Private/{OWNER}" not in graph.folders
    assert f"{ROOT}/Inbox/2026-12-11/{name}.png" not in graph.files


async def test_invalid_sidecar_stays_in_inbox(settings, token_store):
    graph = FakeArchiveGraph()
    name = "muse--owner--private--broken-article"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-15")
    graph.put(f"{ROOT}/Inbox/2026-12-15/{name}.md", "# Still here\n")
    graph.put(
        f"{ROOT}/Inbox/2026-12-15/{name}.meta.json",
        _sidecar(title="Broken", tags=[]),
    )

    result = await _job(settings, token_store, graph).run()

    assert result.archived == []
    assert result.errors
    assert f"{ROOT}/Inbox/2026-12-15/{name}.md" in graph.files
    state = json.loads(graph.files[f"{ROOT}/System/ingestion-state.json"])
    assert state["errors"]
    assert not any(path.startswith(f"{ROOT}/Content/Private/") for path in graph.files)


async def test_existing_article_body_reuses_content_id(settings, token_store):
    graph = FakeArchiveGraph()
    body = "# Already archived\n\nSame bytes as the earlier copy.\n"
    existing_id = "art_01MAPBFWKTPJTR02RT8WGFF52F"
    content_folder = f"{ROOT}/Content/Private/{OWNER}/Articles/2026/12"
    for folder in (
        f"{ROOT}/Content/Private",
        f"{ROOT}/Content/Private/{OWNER}",
        f"{ROOT}/Content/Private/{OWNER}/Articles",
        f"{ROOT}/Content/Private/{OWNER}/Articles/2026",
        content_folder,
        f"{ROOT}/Catalog/private",
        f"{ROOT}/Catalog/private/{OWNER}",
        f"{ROOT}/Inbox/2026-12-12",
    ):
        graph.folders.add(folder)
    graph.put(f"{content_folder}/{existing_id}.md", body)
    graph.put(
        f"{content_folder}/{existing_id}.meta.json",
        _sidecar(id=existing_id, revision=1, title="Already archived"),
    )
    graph.put(
        f"{ROOT}/Catalog/private/{OWNER}/articles-2026.json",
        json.dumps(
            {
                "schemaVersion": 1,
                "revision": 1,
                "items": [
                    {
                        "id": existing_id,
                        "type": "article",
                        "title": "Already archived",
                        "createdAt": "2026-12-12T08:00:00+08:00",
                        "visibility": "private",
                        "ownerMemberId": OWNER,
                    }
                ],
            }
        ),
    )
    name = "muse--owner--private--unhobbling-agent-harnesses"
    graph.put(f"{ROOT}/Inbox/2026-12-12/{name}.md", body)
    graph.put(
        f"{ROOT}/Inbox/2026-12-12/{name}.meta.json",
        _sidecar(title="Already archived", createdAt="2026-12-12T08:00:00+08:00"),
    )

    result = await _job(settings, token_store, graph).run()

    assert result.errors == []
    assert result.reused[0]["contentId"] == existing_id
    article_files = [
        path
        for path in graph.files
        if path.startswith(content_folder) and path.endswith(".md")
    ]
    assert article_files == [f"{content_folder}/{existing_id}.md"]
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER}/articles-2026.json"])
    assert [item["id"] for item in catalog["items"]] == [existing_id]
    assert f"{ROOT}/Inbox/2026-12-12/{name}.md" not in graph.files


async def test_catalog_failure_leaves_inbox_copy(settings, token_store):
    graph = FakeArchiveGraph()
    body = "# Catalog will fail\n"
    name = "muse--owner--private--catalog-failure"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-16")
    graph.put(f"{ROOT}/Inbox/2026-12-16/{name}.md", body)
    graph.put(
        f"{ROOT}/Inbox/2026-12-16/{name}.meta.json",
        _sidecar(title="Catalog failure"),
    )
    graph.fail_paths.add(f"{ROOT}/Catalog/private/{OWNER}/articles-2026.json")

    result = await _job(settings, token_store, graph).run()

    assert result.archived == []
    assert result.errors
    assert f"{ROOT}/Inbox/2026-12-16/{name}.md" in graph.files
    assert f"{ROOT}/Inbox/2026-12-16/{name}.meta.json" in graph.files


async def test_rerun_does_not_create_a_second_article(settings, token_store):
    graph = FakeArchiveGraph()
    name = "muse--owner--private--repeat-archive"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-17")
    graph.put(f"{ROOT}/Inbox/2026-12-17/{name}.md", "# Once\n")
    graph.put(
        f"{ROOT}/Inbox/2026-12-17/{name}.meta.json",
        _sidecar(title="Repeat"),
    )
    first = await _job(settings, token_store, graph).run()
    content_id = first.archived[0]["contentId"]

    # Put the Inbox pair back, as if cleanup had not happened, then archive again.
    graph.put(f"{ROOT}/Inbox/2026-12-17/{name}.md", "# Once\n")
    graph.put(
        f"{ROOT}/Inbox/2026-12-17/{name}.meta.json",
        _sidecar(title="Repeat"),
    )
    second = await _job(settings, token_store, graph).run()

    assert second.errors == []
    assert second.reused[0]["contentId"] == content_id
    articles = [
        path
        for path in graph.files
        if path.startswith(f"{ROOT}/Content/Private/{OWNER}/Articles/") and path.endswith(".md")
    ]
    assert len(articles) == 1
    digest = hashlib.sha256(b"# Once\n").hexdigest()
    state = json.loads(graph.files[f"{ROOT}/System/ingestion-state.json"])
    assert any(key.endswith(digest) for key in state["items"])


async def test_fresh_upload_waits_until_size_settles(settings, token_store):
    from datetime import datetime, timezone

    graph = FakeArchiveGraph()
    name = "muse--owner--private--still-uploading"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-18")
    body_path = f"{ROOT}/Inbox/2026-12-18/{name}.md"
    meta_path = f"{ROOT}/Inbox/2026-12-18/{name}.meta.json"
    graph.put(body_path, "# Partial\n")
    graph.put(meta_path, _sidecar(title="Still uploading"))
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    graph.modified[body_path] = now
    graph.modified[meta_path] = now

    result = await ArchiveJob(_adapter(settings, token_store, graph), ROOT, min_age_seconds=60).run()

    assert result.archived == []
    assert result.skipped
    assert body_path in graph.files
    assert meta_path in graph.files


OTHER = "usr_01MANTVSDQXPPA9RDRCXF4GY8B"


def _put_grouped_image(
    graph: FakeArchiveGraph,
    *,
    day: str,
    slug: str,
    order: int,
    total: int = 2,
    group_slug: str = "garden-day",
    visibility: str = "family",
    owner: str = OWNER,
    handle: str = "owner",
    tags: list[str] | None = None,
    description: str | None = None,
    color: tuple[int, int, int] = (40, 120, 200),
) -> str:
    name = f"muse--{handle}--{visibility}--{slug}"
    graph.folders.add(f"{ROOT}/Inbox/{day}")
    graph.put(f"{ROOT}/Inbox/{day}/{name}.png", _png(120, 80, color))
    fields: dict = {
        "title": f"Group frame {order}",
        "caption": f"Frame {order}",
        "alt": f"Grouped image {order}",
        "visibility": visibility,
        "ownerMemberId": owner,
        "createdAt": f"{day}T08:00:00+08:00",
        "tags": tags or ["life", "garden"],
        "group": {"slug": group_slug, "order": order, "total": total},
    }
    if description is not None:
        fields["description"] = description
    elif order == 1:
        fields["description"] = "The whole grouped post."
    graph.put(f"{ROOT}/Inbox/{day}/{name}.meta.json", _sidecar(**fields))
    return name


async def test_complete_group_archives_as_one_post(settings, token_store):
    graph = FakeArchiveGraph()
    first = _put_grouped_image(graph, day="2026-12-19", slug="garden-01", order=1, tags=["Life", "garden"])
    second = _put_grouped_image(
        graph, day="2026-12-19", slug="garden-02", order=2, tags=["garden", "Evening"], color=(10, 20, 30)
    )

    result = await _job(settings, token_store, graph).run()

    assert result.errors == []
    assert len(result.archived) == 1
    content_id = result.archived[0]["contentId"]
    assert content_id.startswith("img_")
    folder = f"{ROOT}/Content/Family/Images/2026/12/{content_id}"
    assert f"{folder}/01/original.png" in graph.files
    assert f"{folder}/01/display.webp" in graph.files
    assert f"{folder}/01/thumb.webp" in graph.files
    assert f"{folder}/02/original.png" in graph.files
    assert f"{folder}/02/display.webp" in graph.files
    assert f"{folder}/meta.json" in graph.files
    assert f"{folder}/original.png" not in graph.files
    with Image.open(io.BytesIO(graph.files[f"{folder}/01/display.webp"])) as display:
        assert max(display.size) <= 1600
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    assert len(catalog["items"]) == 1
    item = catalog["items"][0]
    assert item["id"] == content_id
    assert item["imageCount"] == 2
    assert item["groupSlug"] == "garden-day"
    assert item["tags"] == ["Life", "garden", "Evening"]
    assert isinstance(item["blurhash"], str) and len(item["blurhash"]) > 6
    assert item["dominantColor"].startswith("#")
    assert len(item["storage"]["images"]) == 2
    assert item["storage"]["images"][0]["blurhash"]
    assert f"{ROOT}/Inbox/2026-12-19/{first}.png" not in graph.files
    assert f"{ROOT}/Inbox/2026-12-19/{second}.png" not in graph.files
    state = json.loads(graph.files[f"{ROOT}/System/ingestion-state.json"])
    content_ids = {entry["contentId"] for entry in state["items"].values()}
    assert content_ids == {content_id}


async def test_incomplete_group_stays_in_inbox(settings, token_store):
    graph = FakeArchiveGraph()
    name = _put_grouped_image(graph, day="2026-12-20", slug="waiting-01", order=1, total=2)

    result = await _job(settings, token_store, graph).run()

    assert result.archived == []
    assert result.errors == []
    assert any(item["reason"] == "incomplete image group" for item in result.skipped)
    assert f"{ROOT}/Inbox/2026-12-20/{name}.png" in graph.files
    assert f"{ROOT}/Inbox/2026-12-20/{name}.meta.json" in graph.files
    assert f"{ROOT}/Catalog/family/images-2026.json" not in graph.files
    assert not any("/Content/Family/Images/" in path for path in graph.files)


async def test_group_archives_after_the_last_image_arrives(settings, token_store):
    graph = FakeArchiveGraph()
    first = _put_grouped_image(graph, day="2026-12-21", slug="late-01", order=1)
    first_run = await _job(settings, token_store, graph).run()
    assert first_run.archived == []
    assert f"{ROOT}/Inbox/2026-12-21/{first}.png" in graph.files

    second = _put_grouped_image(graph, day="2026-12-21", slug="late-02", order=2, color=(80, 10, 10))
    second_run = await _job(settings, token_store, graph).run()

    assert second_run.errors == []
    assert len(second_run.archived) == 1
    assert f"{ROOT}/Inbox/2026-12-21/{first}.png" not in graph.files
    assert f"{ROOT}/Inbox/2026-12-21/{second}.png" not in graph.files
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    assert catalog["items"][0]["imageCount"] == 2


async def test_same_slug_does_not_merge_across_visibility_or_owner(settings, token_store):
    graph = FakeArchiveGraph()
    _put_grouped_image(graph, day="2026-12-22", slug="fam-01", order=1, visibility="family")
    _put_grouped_image(graph, day="2026-12-22", slug="fam-02", order=2, visibility="family")
    _put_grouped_image(
        graph,
        day="2026-12-22",
        slug="priv-01",
        order=1,
        visibility="private",
        owner=OWNER,
        handle="owner",
    )
    _put_grouped_image(
        graph,
        day="2026-12-22",
        slug="priv-02",
        order=2,
        visibility="private",
        owner=OWNER,
        handle="owner",
    )
    _put_grouped_image(
        graph,
        day="2026-12-22",
        slug="member-01",
        order=1,
        visibility="family",
        owner=OTHER,
        handle="member",
        group_slug="garden-day",
    )
    _put_grouped_image(
        graph,
        day="2026-12-22",
        slug="member-02",
        order=2,
        visibility="family",
        owner=OTHER,
        handle="member",
        group_slug="garden-day",
    )

    result = await _job(settings, token_store, graph).run()

    assert result.errors == []
    assert len(result.archived) == 3
    family = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    private = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER}/images-2026.json"])
    assert len(family["items"]) == 2
    assert {item["ownerMemberId"] for item in family["items"]} == {OWNER, OTHER}
    assert all(item["imageCount"] == 2 and item["groupSlug"] == "garden-day" for item in family["items"])
    assert len(private["items"]) == 1
    assert private["items"][0]["visibility"] == "private"
    assert private["items"][0]["imageCount"] == 2


async def test_grouped_rerun_reuses_content_id(settings, token_store):
    graph = FakeArchiveGraph()
    first_name = _put_grouped_image(graph, day="2026-12-23", slug="again-01", order=1)
    second_name = _put_grouped_image(graph, day="2026-12-23", slug="again-02", order=2)
    first_bytes = graph.files[f"{ROOT}/Inbox/2026-12-23/{first_name}.png"]
    first_meta = graph.files[f"{ROOT}/Inbox/2026-12-23/{first_name}.meta.json"]
    second_bytes = graph.files[f"{ROOT}/Inbox/2026-12-23/{second_name}.png"]
    second_meta = graph.files[f"{ROOT}/Inbox/2026-12-23/{second_name}.meta.json"]

    first = await _job(settings, token_store, graph).run()
    content_id = first.archived[0]["contentId"]

    graph.put(f"{ROOT}/Inbox/2026-12-23/{first_name}.png", first_bytes)
    graph.put(f"{ROOT}/Inbox/2026-12-23/{first_name}.meta.json", first_meta)
    graph.put(f"{ROOT}/Inbox/2026-12-23/{second_name}.png", second_bytes)
    graph.put(f"{ROOT}/Inbox/2026-12-23/{second_name}.meta.json", second_meta)
    second = await _job(settings, token_store, graph).run()

    assert second.errors == []
    assert second.reused[0]["contentId"] == content_id
    folders = [
        path
        for path in graph.folders
        if path.startswith(f"{ROOT}/Content/Family/Images/2026/12/img_") and path.count("/") == 7
    ]
    assert folders == [f"{ROOT}/Content/Family/Images/2026/12/{content_id}"]
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    assert [item["id"] for item in catalog["items"]] == [content_id]


async def test_grouped_rerun_without_state_reuses_archived_files(settings, token_store):
    graph = FakeArchiveGraph()
    first_name = _put_grouped_image(graph, day="2026-12-25", slug="state-01", order=1)
    second_name = _put_grouped_image(graph, day="2026-12-25", slug="state-02", order=2)
    first_bytes = graph.files[f"{ROOT}/Inbox/2026-12-25/{first_name}.png"]
    first_meta = graph.files[f"{ROOT}/Inbox/2026-12-25/{first_name}.meta.json"]
    second_bytes = graph.files[f"{ROOT}/Inbox/2026-12-25/{second_name}.png"]
    second_meta = graph.files[f"{ROOT}/Inbox/2026-12-25/{second_name}.meta.json"]

    first = await _job(settings, token_store, graph).run()
    content_id = first.archived[0]["contentId"]

    graph.files[f"{ROOT}/System/ingestion-state.json"] = json.dumps(
        {"schemaVersion": 1, "items": {}, "errors": []}
    ).encode("utf-8")
    graph.put(f"{ROOT}/Inbox/2026-12-25/{first_name}.png", first_bytes)
    graph.put(f"{ROOT}/Inbox/2026-12-25/{first_name}.meta.json", first_meta)
    graph.put(f"{ROOT}/Inbox/2026-12-25/{second_name}.png", second_bytes)
    graph.put(f"{ROOT}/Inbox/2026-12-25/{second_name}.meta.json", second_meta)

    second = await _job(settings, token_store, graph).run()

    assert second.errors == []
    assert second.reused[0]["contentId"] == content_id
    folders = [
        path
        for path in graph.folders
        if path.startswith(f"{ROOT}/Content/Family/Images/2026/12/img_") and path.count("/") == 7
    ]
    assert folders == [f"{ROOT}/Content/Family/Images/2026/12/{content_id}"]
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    assert [item["id"] for item in catalog["items"]] == [content_id]


async def test_overlapping_group_archive_writes_one_post(settings, token_store):
    graph = FakeArchiveGraph()
    first_name = _put_grouped_image(graph, day="2026-12-26", slug="race-01", order=1)
    second_name = _put_grouped_image(
        graph, day="2026-12-26", slug="race-02", order=2, color=(90, 40, 10)
    )

    first_job = ArchiveJob(
        _adapter(settings, token_store, graph),
        ROOT,
        lock_wait_seconds=15,
        lock_ttl_seconds=30,
    )
    second_job = ArchiveJob(
        _adapter(settings, token_store, graph),
        ROOT,
        lock_wait_seconds=15,
        lock_ttl_seconds=30,
    )
    first_result, second_result = await asyncio.gather(first_job.run(), second_job.run())

    errors = first_result.errors + second_result.errors
    assert errors == []
    written = first_result.archived + first_result.reused + second_result.archived + second_result.reused
    content_ids = {item["contentId"] for item in written}
    assert len(content_ids) == 1
    content_id = next(iter(content_ids))
    folders = [
        path
        for path in graph.folders
        if path.startswith(f"{ROOT}/Content/Family/Images/2026/12/img_") and path.count("/") == 7
    ]
    assert folders == [f"{ROOT}/Content/Family/Images/2026/12/{content_id}"]
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    assert [item["id"] for item in catalog["items"]] == [content_id]
    assert catalog["items"][0]["imageCount"] == 2
    assert f"{ROOT}/Inbox/2026-12-26/{first_name}.png" not in graph.files
    assert f"{ROOT}/Inbox/2026-12-26/{second_name}.png" not in graph.files
    assert f"{ROOT}/System/archive.lock" not in graph.files


async def test_group_catalog_failure_leaves_inbox_copies(settings, token_store):
    graph = FakeArchiveGraph()
    first = _put_grouped_image(graph, day="2026-12-24", slug="fail-01", order=1)
    second = _put_grouped_image(graph, day="2026-12-24", slug="fail-02", order=2)
    graph.fail_paths.add(f"{ROOT}/Catalog/family/images-2026.json")

    result = await _job(settings, token_store, graph).run()

    assert result.archived == []
    assert result.errors
    assert f"{ROOT}/Inbox/2026-12-24/{first}.png" in graph.files
    assert f"{ROOT}/Inbox/2026-12-24/{second}.png" in graph.files


def _put_article(graph: FakeArchiveGraph, day: str, slug: str, body: str) -> str:
    name = f"muse--owner--private--{slug}"
    graph.put(f"{ROOT}/Inbox/{day}/{name}.md", body)
    graph.put(f"{ROOT}/Inbox/{day}/{name}.meta.json", _sidecar(title=slug))
    return f"{ROOT}/Inbox/{day}/{name}.md"


async def test_network_error_in_one_group_leaves_the_others_archived(settings, token_store):
    graph = FakeArchiveGraph()
    broken = [
        _put_grouped_image(graph, day="2026-12-27", slug=f"broken-{n}", order=n, group_slug="broken")
        for n in (1, 2)
    ]
    for n in (1, 2):
        _put_grouped_image(graph, day="2026-12-27", slug=f"fine-{n}", order=n, group_slug="fine", color=(n, 9, 9))
    failed_once: list[str] = []

    def drop_first_original(method: str, path: str) -> None:
        if method == "PUT" and path.endswith("/original.png") and not failed_once:
            failed_once.append(path)
            raise httpx.ReadTimeout("https://download.example/secret-link")

    graph.before = drop_first_original
    first = await _job(settings, token_store, graph).run()

    assert [item["inboxPath"].rsplit("--", 1)[1] for item in first.archived] == ["fine-1.png"]
    assert {error["path"] for error in first.errors} == {
        f"{ROOT}/Inbox/2026-12-27/{name}.png" for name in broken
    }
    assert all(error["retryable"] for error in first.errors)
    assert "secret-link" not in json.dumps(first.to_dict())
    assert first.needs_retry
    assert f"{ROOT}/System/archive.lock" not in graph.files

    second = await _job(settings, token_store, graph).run()
    assert second.errors == [] and not second.needs_retry
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    assert sorted(item["groupSlug"] for item in catalog["items"]) == ["broken", "fine"]


async def test_connection_error_while_reading_inbox_only_skips_that_item(settings, token_store):
    graph = FakeArchiveGraph()
    unreadable = _put_article(graph, "2026-12-27", "a-unreadable", "# One\n")
    readable = _put_article(graph, "2026-12-27", "b-readable", "# Two\n")

    def refuse(method: str, path: str) -> None:
        if path == unreadable:
            raise httpx.ConnectError("refused")

    graph.before = refuse
    result = await _job(settings, token_store, graph).run()

    assert [item["inboxPath"] for item in result.archived] == [readable]
    assert result.errors == [{"path": unreadable, "reason": "network error: ConnectError", "retryable": True}]


async def test_state_is_saved_after_each_post(settings, token_store, monkeypatch):
    graph = FakeArchiveGraph()
    _put_article(graph, "2026-12-27", "a-first", "# One\n")
    _put_article(graph, "2026-12-27", "b-second", "# Two\n")
    original = ArchiveJob._commit_prepared

    async def die_on_second(self, prepared, state):
        if prepared.parsed.slug == "b-second":
            raise asyncio.CancelledError
        return await original(self, prepared, state)

    monkeypatch.setattr(ArchiveJob, "_commit_prepared", die_on_second)
    try:
        await _job(settings, token_store, graph).run()
    except asyncio.CancelledError:
        pass

    state = json.loads(graph.files[f"{ROOT}/System/ingestion-state.json"])
    assert [key.split("|")[1] for key in state["items"]] == ["muse--owner--private--a-first.md"]
    assert f"{ROOT}/System/archive.lock" not in graph.files


async def test_invalid_item_is_not_worth_a_retry(settings, token_store):
    graph = FakeArchiveGraph()
    graph.put(f"{ROOT}/Inbox/2026-12-27/muse--owner--private--bad.md", "# Bad\n")
    graph.put(f"{ROOT}/Inbox/2026-12-27/muse--owner--private--bad.meta.json", _sidecar(tags=[]))
    result = await _job(settings, token_store, graph).run()
    assert result.errors and not result.needs_retry


async def test_exhausted_budget_defers_the_rest_and_releases_the_lock(settings, token_store):
    graph = FakeArchiveGraph()
    waiting = _put_article(graph, "2026-12-27", "later", "# Later\n")
    result = await ArchiveJob(_adapter(settings, token_store, graph), ROOT, budget_seconds=0).run()
    assert result.deferred and result.needs_retry
    assert result.archived == []
    assert waiting in graph.files
    assert f"{ROOT}/System/archive.lock" not in graph.files


async def test_inbox_cleanup_survives_a_dropped_connection(settings, token_store, monkeypatch):
    graph = FakeArchiveGraph()
    names = [_put_grouped_image(graph, day="2026-12-27", slug=f"clean-{n}", order=n) for n in (1, 2)]
    dropped: list[str] = []

    def drop_once(method: str, path: str) -> None:
        if method == "DELETE" and path.endswith(f"{names[1]}.png") and not dropped:
            dropped.append(path)
            raise httpx.RemoteProtocolError("server disconnected")

    graph.before = drop_once
    monkeypatch.setattr("ng_den.archive.INBOX_DELETE_BACKOFF_SECONDS", 0)
    result = await _job(settings, token_store, graph).run()
    assert dropped and result.errors == []
    assert not any(path.startswith(f"{ROOT}/Inbox/2026-12-27/") for path in graph.files)


FAMILY_DECEMBER = f"{ROOT}/Content/Family/Images/2026/12"
FAMILY_IMAGES = f"{ROOT}/Catalog/family/images-2026.json"
STATE = f"{ROOT}/System/ingestion-state.json"


def _content_ids(graph: FakeArchiveGraph, parent: str = FAMILY_DECEMBER) -> set[str]:
    return {path[len(parent) + 1 :] for path in graph.folders if path.startswith(f"{parent}/img_") and path.count("/") == 7}


def _catalog_ids(graph: FakeArchiveGraph, path: str = FAMILY_IMAGES) -> list[str]:
    return [item["id"] for item in json.loads(graph.files[path])["items"]]


def _reads(graph: FakeArchiveGraph) -> list[str]:
    """Paths downloaded or listed through the Graph fake."""
    return [_path_from_url(unquote(str(r.url))) or "" for r in graph.seen if r.method == "GET"]


def _forget_state(graph: FakeArchiveGraph) -> None:
    graph.put(STATE, json.dumps({"schemaVersion": 1, "items": {}, "errors": []}))


def seed_archived_groups(graph: FakeArchiveGraph, count: int) -> list[str]:
    """Family image groups already archived this month and listed in Catalog."""
    ids = [f"img_{n:026d}" for n in range(count)]
    items = []
    for n, content_id in enumerate(ids):
        group = {"slug": f"seed-{n}", "order": 1, "total": 2}
        shared = {"visibility": "family", "ownerMemberId": OWNER, "createdAt": "2026-12-05T08:00:00+08:00"}
        folder = f"{FAMILY_DECEMBER}/{content_id}"
        for order in ("01", "02"):
            graph.put(f"{folder}/{order}/original.png", f"{content_id}-{order}")
        graph.put(f"{folder}/meta.json", json.dumps({"id": content_id, **shared, "imageCount": 2, "group": group}))
        items.append({"id": content_id, "type": "image", **shared, "imageCount": 2, "groupSlug": group["slug"]})
    graph.put(FAMILY_IMAGES, json.dumps({"schemaVersion": 1, "revision": 1, "items": items}))
    return ids


async def test_duplicate_check_does_not_read_meta_of_cataloged_images(settings, token_store):
    graph = FakeArchiveGraph()
    seeded = seed_archived_groups(graph, 90)
    for order in (1, 2):
        _put_grouped_image(graph, day="2026-12-28", slug=f"new-{order}", order=order, color=(order, 5, 5))

    result = await _job(settings, token_store, graph).run()

    assert result.errors == [] and len(result.archived) == 1
    reads = _reads(graph)
    assert not any(content_id in path for path in reads for content_id in seeded)
    listings = [r for r in graph.seen if r.method == "GET" and f"{FAMILY_DECEMBER}:/children" in unquote(str(r.url))]
    assert len(listings) == 1
    assert len(_catalog_ids(graph)) == 91


async def test_group_written_to_content_but_not_catalog_keeps_its_id(settings, token_store):
    for keep_state in (True, False):
        graph = FakeArchiveGraph()
        seed_archived_groups(graph, 3)
        for order in (1, 2):
            _put_grouped_image(graph, day="2026-12-28", slug=f"lost-{order}", order=order, color=(order, 5, 5))
        before = _content_ids(graph)
        graph.fail_paths.add(FAMILY_IMAGES)
        first = await _job(settings, token_store, graph).run()
        assert first.archived == [] and first.needs_retry
        (orphan,) = _content_ids(graph) - before
        if not keep_state:
            _forget_state(graph)
        graph.fail_paths.clear()

        second = await _job(settings, token_store, graph).run()

        assert second.errors == []
        assert [item["contentId"] for item in second.reused] == [orphan]
        assert _content_ids(graph) - before == {orphan}
        assert _catalog_ids(graph).count(orphan) == 1 and len(_catalog_ids(graph)) == 4
        item = next(i for i in json.loads(graph.files[FAMILY_IMAGES])["items"] if i["id"] == orphan)
        assert item["metaRevision"] == 1


async def test_half_written_group_is_finished_under_the_same_id(settings, token_store):
    graph = FakeArchiveGraph()
    for order in (1, 2):
        _put_grouped_image(graph, day="2026-12-28", slug=f"half-{order}", order=order, color=(order, 5, 5))

    def die(method: str, path: str) -> None:
        if method == "PUT" and path.endswith("/02/original.png"):
            raise asyncio.CancelledError

    graph.before = die
    try:
        await _job(settings, token_store, graph).run()
    except asyncio.CancelledError:
        pass
    (started,) = _content_ids(graph)
    assert not any(path.endswith("/meta.json") for path in graph.files if started in path)

    graph.before = None
    second = await _job(settings, token_store, graph).run()
    assert second.errors == []
    assert _content_ids(graph) == {started}
    assert _catalog_ids(graph) == [started]


def _put_single_image(graph: FakeArchiveGraph, slug: str, image: bytes) -> None:
    name = f"muse--owner--family--{slug}"
    graph.put(f"{ROOT}/Inbox/2026-12-28/{name}.png", image)
    graph.put(
        f"{ROOT}/Inbox/2026-12-28/{name}.meta.json",
        _sidecar(
            title=slug,
            caption="A gate.",
            alt="A gate",
            description="A gate at dusk.",
            visibility="family",
            createdAt="2026-12-28T08:00:00+08:00",
        ),
    )


async def test_single_image_reuses_id_and_downloads_only_same_size_originals(settings, token_store):
    graph = FakeArchiveGraph()
    small, large = _png(64, 48), _png(300, 200, (9, 80, 7))
    assert len(small) != len(large)
    _put_single_image(graph, "a-small", small)
    _put_single_image(graph, "b-large", large)
    first = await _job(settings, token_store, graph).run()
    small_id, large_id = (item["contentId"] for item in first.archived)

    _forget_state(graph)
    graph.seen.clear()
    _put_single_image(graph, "renamed", large)
    second = await _job(settings, token_store, graph).run()

    assert [item["contentId"] for item in second.reused] == [large_id]
    assert sorted(_catalog_ids(graph)) == sorted([small_id, large_id])
    originals = [path for path in _reads(graph) if "/original." in path]
    assert any(large_id in path for path in originals)
    assert not any(small_id in path for path in originals)


async def test_single_image_missing_from_catalog_keeps_its_id(settings, token_store):
    graph = FakeArchiveGraph()
    _put_single_image(graph, "gate", _png())
    graph.fail_paths.add(FAMILY_IMAGES)
    await _job(settings, token_store, graph).run()
    (orphan,) = _content_ids(graph)
    _forget_state(graph)
    graph.fail_paths.clear()

    second = await _job(settings, token_store, graph).run()

    assert [item["contentId"] for item in second.reused] == [orphan]
    assert _content_ids(graph) == {orphan}
    assert _catalog_ids(graph) == [orphan]


async def test_article_check_downloads_only_files_of_the_same_size(settings, token_store):
    articles = f"{ROOT}/Content/Private/{OWNER}/Articles/2026/12"
    catalog = f"{ROOT}/Catalog/private/{OWNER}/articles-2026.json"
    graph = FakeArchiveGraph()
    for n in range(20):
        graph.put(f"{articles}/art_{n:026d}.md", "x" * (100 + n))
    _put_article(graph, "2026-12-28", "orphan", "# Orphan\n")
    graph.fail_paths.add(catalog)
    await _job(settings, token_store, graph).run()
    (orphan,) = {
        path.rsplit("/", 1)[1].removesuffix(".md") for path in graph.files if graph.files[path] == b"# Orphan\n" and "art_" in path
    }
    _forget_state(graph)
    graph.fail_paths.clear()
    graph.seen.clear()

    second = await _job(settings, token_store, graph).run()

    assert [item["contentId"] for item in second.reused] == [orphan]
    assert _catalog_ids(graph, catalog) == [orphan]
    assert {path for path in _reads(graph) if path.startswith(articles) and path.endswith(".md")} == {
        f"{articles}/{orphan}.md"
    }


async def test_same_article_under_a_new_name_is_found_in_state(settings, token_store):
    graph = FakeArchiveGraph()
    _put_article(graph, "2026-12-28", "first-name", "# Same\n")
    first = await _job(settings, token_store, graph).run()
    graph.seen.clear()
    _put_article(graph, "2026-12-28", "second-name", "# Same\n")

    second = await _job(settings, token_store, graph).run()

    assert second.reused[0]["contentId"] == first.archived[0]["contentId"]
    assert not any("/Content/" in path and path.endswith(".md") for path in _reads(graph))


async def test_lost_response_to_a_state_save_does_not_fail_later_posts(settings, token_store):
    graph = FakeArchiveGraph()
    _put_article(graph, "2026-12-28", "a-first", "# One\n")
    _put_article(graph, "2026-12-28", "b-second", "# Two\n")
    bumped: list[str] = []

    def newer_copy(method: str, path: str) -> None:
        if method == "PUT" and path == STATE and STATE in graph.files and not bumped:
            bumped.append(path)
            graph.put(STATE, graph.files[STATE])

    graph.before = newer_copy
    result = await _job(settings, token_store, graph).run()

    assert bumped and result.errors == []
    assert len(result.archived) == 2
    assert len(json.loads(graph.files[STATE])["items"]) == 2
