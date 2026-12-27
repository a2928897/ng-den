"""Tag usage counts rebuilt from Catalog partitions."""

from __future__ import annotations

import json

from ng_den.tag_stats import count_catalog_tags
from test_archive import OWNER, ROOT, FakeArchiveGraph, _job, _sidecar


def test_count_catalog_tags_uses_each_item_once():
    tags = count_catalog_tags(
        [
            {"tags": ["技術文章", " GitHub ", "技術文章"]},
            {"tags": ["GitHub", "Copilot"]},
        ],
        [{"tags": ["庭院", "建築"]}, {"tags": ["庭院"]}],
    )

    assert tags["技術文章"] == {"articles": 1, "images": 0, "total": 1}
    assert tags["GitHub"] == {"articles": 2, "images": 0, "total": 2}
    assert tags["庭院"] == {"articles": 0, "images": 2, "total": 2}
    assert tags["建築"]["total"] == 1


async def test_archive_writes_private_tag_stats(settings, token_store):
    graph = FakeArchiveGraph()
    name = "muse--owner--private--ax-agent-workloads"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-14")
    graph.put(f"{ROOT}/Inbox/2026-12-14/{name}.md", "# notes\n")
    graph.put(
        f"{ROOT}/Inbox/2026-12-14/{name}.meta.json",
        _sidecar(title="AX workloads", tags=["life", "notes"]),
    )

    result = await _job(settings, token_store, graph).run()

    assert result.errors == []
    stats = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER}/tag-stats.json"])
    assert stats["tags"]["life"] == {"articles": 1, "images": 0, "total": 1}
    assert stats["tags"]["notes"]["articles"] == 1
    assert stats["revision"] == 1
