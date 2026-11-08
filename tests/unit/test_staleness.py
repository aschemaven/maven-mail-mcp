#
# Copyright 2026 The Apache Software Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""Unit tests for the index staleness check."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from mail_mcp.api.apache_lists import ListStats
from mail_mcp.cli.check_staleness import check_list, is_stale

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
STALE_AFTER = timedelta(minutes=90)


class TestIsStale:
    """Tests for the staleness predicate."""

    def test_current_index_is_not_stale(self):
        """Matching counts are never stale, however old the last write is."""
        long_ago = NOW - timedelta(days=5)
        assert is_stale(24, 24, long_ago, NOW, STALE_AFTER) is False

    def test_more_indexed_than_expected_is_not_stale(self):
        """A count above the expectation is not treated as a lag."""
        assert is_stale(24, 25, NOW, NOW, STALE_AFTER) is False

    def test_outstanding_work_within_grace_is_not_stale(self):
        """A fresh gap is the normal wait for the next update run."""
        recent = NOW - timedelta(minutes=20)
        assert is_stale(25, 24, recent, NOW, STALE_AFTER) is False

    def test_outstanding_work_beyond_grace_is_stale(self):
        """A gap that nothing has worked on for too long is stale."""
        old = NOW - timedelta(minutes=91)
        assert is_stale(25, 24, old, NOW, STALE_AFTER) is True

    def test_exactly_at_threshold_is_not_stale(self):
        """The threshold itself is still inside the grace period."""
        edge = NOW - timedelta(minutes=90)
        assert is_stale(25, 24, edge, NOW, STALE_AFTER) is False

    def test_never_indexed_with_outstanding_work_is_stale(self):
        """An index that was never written to cannot be current."""
        assert is_stale(25, 0, None, NOW, STALE_AFTER) is True

    def test_never_indexed_without_expectation_is_not_stale(self):
        """An empty month with nothing expected is fine."""
        assert is_stale(0, 0, None, NOW, STALE_AFTER) is False


class TestCheckList:
    """Tests for the per-list check."""

    @staticmethod
    def _es(indexed_count, last_indexed_at):
        es = MagicMock()
        es.count_by_month = AsyncMock(return_value=indexed_count)
        es.max_indexed_at = AsyncMock(return_value=last_indexed_at)
        return es

    @staticmethod
    def _stats(months):
        stats = MagicMock()
        stats.get_stats = AsyncMock(return_value=ListStats(
            list_name="dev@maven.apache.org",
            first_year=2002,
            last_year=2026,
            first_month=7,
            last_month=11,
            months=months
        ))
        return stats

    async def test_reports_current_index(self):
        """Matching counts produce a non-stale result."""
        result = await check_list(
            "dev@maven.apache.org",
            self._es(24, NOW),
            self._stats({"2026-11": 24}),
            NOW,
            STALE_AFTER
        )
        assert result.stale is False
        assert result.expected_count == 24
        assert result.indexed_count == 24

    async def test_reports_stale_index(self):
        """An untouched gap beyond the threshold produces a stale result."""
        result = await check_list(
            "dev@maven.apache.org",
            self._es(20, NOW - timedelta(hours=4)),
            self._stats({"2026-11": 24}),
            NOW,
            STALE_AFTER
        )
        assert result.stale is True
        assert "4 message(s) outstanding" in result.message

    async def test_unreachable_stats_api_is_not_stale(self):
        """A network failure must not be reported as a lagging index."""
        stats = MagicMock()
        stats.get_stats = AsyncMock(side_effect=OSError("name resolution failed"))

        result = await check_list(
            "dev@maven.apache.org",
            self._es(20, NOW),
            stats,
            NOW,
            STALE_AFTER
        )
        assert result.stale is False
        assert "unreachable" in result.message
