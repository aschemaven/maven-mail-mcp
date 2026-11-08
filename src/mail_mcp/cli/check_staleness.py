#!/usr/bin/env python3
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

"""
Report whether the index has fallen behind the upstream archives.

Exits 0 when every configured list is current, 1 when at least one is stale.
This is meant to run as the scheduler container's health check, so that a
stuck updater surfaces as "unhealthy" in `docker ps` without having to invent
an alerting channel for it.

Watching the scheduler's exit codes would not do the same job: on a laptop the
hourly job legitimately gets skipped whenever the host sleeps, and a single
failed run is harmless because the next one catches up. What matters is only
whether the index is actually behind, which is what this checks.

Usage:
    check-staleness [--threshold-minutes N]
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog

from mail_mcp.api.apache_lists import ApacheListsClient
from mail_mcp.cli.update_current_month import get_configured_lists
from mail_mcp.config import settings
from mail_mcp.storage.elasticsearch import ElasticsearchClient

logger = structlog.get_logger(__name__)


@dataclass
class StalenessResult:
    """Staleness verdict for a single mailing list."""

    list_addr: str
    expected_count: int
    indexed_count: int
    last_indexed_at: datetime | None
    stale: bool
    message: str


def is_stale(
    expected_count: int,
    indexed_count: int,
    last_indexed_at: datetime | None,
    now: datetime,
    stale_after: timedelta
) -> bool:
    """
    Decide whether an index counts as stale.

    Two conditions have to hold together. There must be outstanding work, so
    that a quiet list is never reported as stale, and nothing may have been
    indexed for longer than the threshold, so that the normal gap between a
    new message arriving and the next update run is not reported either.

    Args:
        expected_count: Message count reported by the stats API
        indexed_count: Message count present in the index
        last_indexed_at: When the index was last written to, or None
        now: Current time (timezone-aware)
        stale_after: How long outstanding work may sit untouched

    Returns:
        True if the index is behind and has not been written to recently
    """
    if indexed_count >= expected_count:
        return False
    if last_indexed_at is None:
        return True
    return (now - last_indexed_at) > stale_after


async def check_list(
    list_addr: str,
    es_client: ElasticsearchClient,
    stats_client: ApacheListsClient,
    now: datetime,
    stale_after: timedelta
) -> StalenessResult:
    """
    Check one mailing list for staleness.

    A failure to reach the stats API is deliberately not reported as stale:
    that is a network problem, not a lagging index, and flagging it would make
    the health check fail every time the host loses connectivity.

    Args:
        list_addr: Mailing list address
        es_client: Connected Elasticsearch client
        stats_client: Apache Lists API client
        now: Current time (timezone-aware)
        stale_after: How long outstanding work may sit untouched

    Returns:
        StalenessResult for this list
    """
    current_month = f"{now.year:04d}-{now.month:02d}"

    try:
        stats = await stats_client.get_stats(list_addr)
    except Exception as e:
        logger.warning(
            "staleness_stats_unavailable",
            list=list_addr,
            error_type=type(e).__name__,
            error=str(e)
        )
        return StalenessResult(
            list_addr=list_addr,
            expected_count=-1,
            indexed_count=-1,
            last_indexed_at=None,
            stale=False,
            message=f"Stats API unreachable, not judged: {e}"
        )

    expected_count = stats.months.get(current_month, 0)
    indexed_count = await es_client.count_by_month(list_addr, current_month)
    last_indexed_at = await es_client.max_indexed_at(list_addr)

    stale = is_stale(expected_count, indexed_count, last_indexed_at, now, stale_after)

    if stale:
        message = (
            f"{expected_count - indexed_count} message(s) outstanding for "
            f"{current_month} and nothing indexed since {last_indexed_at}"
        )
    elif indexed_count < expected_count:
        message = (
            f"{expected_count - indexed_count} message(s) outstanding for "
            f"{current_month}, within the grace period"
        )
    else:
        message = f"Index current for {current_month}"

    return StalenessResult(
        list_addr=list_addr,
        expected_count=expected_count,
        indexed_count=indexed_count,
        last_indexed_at=last_indexed_at,
        stale=stale,
        message=message
    )


async def check_all_lists(stale_after: timedelta) -> int:
    """
    Check every configured mailing list.

    Args:
        stale_after: How long outstanding work may sit untouched

    Returns:
        Exit code (0 if all lists are current, 1 if any is stale)
    """
    now = datetime.now(UTC)
    lists = get_configured_lists()

    es_client = ElasticsearchClient(url=settings.elasticsearch_url)
    try:
        await es_client.connect()
    except Exception as e:
        logger.error("elasticsearch_connection_failed", error=str(e))
        return 1

    stats_client = ApacheListsClient()
    results = []
    try:
        for list_addr in lists:
            results.append(
                await check_list(list_addr, es_client, stats_client, now, stale_after)
            )
    finally:
        await es_client.close()

    for result in results:
        log = logger.error if result.stale else logger.info
        log(
            "staleness_result",
            list=result.list_addr,
            expected=result.expected_count,
            indexed=result.indexed_count,
            last_indexed_at=(
                result.last_indexed_at.isoformat() if result.last_indexed_at else None
            ),
            stale=result.stale,
            message=result.message
        )

    stale_lists = [r.list_addr for r in results if r.stale]
    logger.info(
        "staleness_check_complete",
        checked=len(results),
        stale=len(stale_lists),
        threshold_minutes=int(stale_after.total_seconds() // 60)
    )

    return 1 if stale_lists else 0


def main() -> None:
    """Main entry point for check-staleness command."""
    parser = argparse.ArgumentParser(
        description="Check whether the index has fallen behind the archives."
    )
    parser.add_argument(
        "--threshold-minutes",
        type=int,
        default=settings.staleness_threshold_minutes,
        metavar="N",
        help=(
            "How long outstanding messages may sit unindexed before the index "
            f"counts as stale (default: {settings.staleness_threshold_minutes})"
        )
    )

    args = parser.parse_args()
    stale_after = timedelta(minutes=args.threshold_minutes)

    sys.exit(asyncio.run(check_all_lists(stale_after)))


if __name__ == "__main__":
    main()
