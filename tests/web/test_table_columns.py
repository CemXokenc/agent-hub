"""Every row of a guild table has as many cells as its header has columns."""

import re

import pytest

from tests.web.helpers import (
    RAID,
    forever_entry,
    forever_progress,
    progress,
    progress_row,
    routes,
    site_for,
)

API = {
    "/forever/progress": forever_progress(forever_entry(1, "Alpha")),
    "/raids": [RAID],
    "/raids/progress": progress(progress_row(guild_name="Grim")),
}


@pytest.mark.parametrize("version", ["retail", "forever"])
async def test_the_cells_match_the_header(version: str) -> None:
    async with site_for(routes(API)) as site:
        page = (await site.get(f"/wow/guilds?version={version}")).text

    header = re.search(r"<thead>(.*?)</thead>", page, re.S)
    row = re.search(r"<tbody>.*?<tr[^>]*>(.*?)</tr>", page, re.S)
    assert header is not None and row is not None
    assert len(re.findall(r"<th[ >]", header[1])) == len(re.findall(r"<td[ >]", row[1]))
