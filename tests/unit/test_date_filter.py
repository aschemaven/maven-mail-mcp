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

"""Tests for the search date filters and hit-count rendering."""

from datetime import UTC, datetime, timedelta

from mail_mcp.server.tools import build_date_filter, format_total


class TestBuildDateFilter:
    """Tests for build_date_filter."""

    def test_no_arguments_yields_no_clause(self):
        clause, error = build_date_filter(None, None, None)
        assert clause is None
        assert error is None

    def test_absolute_window_is_inclusive_on_both_ends(self):
        clause, error = build_date_filter("2026-10-01", "2026-10-31", None)
        assert error is None
        # lte, not lt: Elasticsearch rounds a date-only upper bound up to the
        # last millisecond of that day, so mail late on the 31st is included.
        assert clause == {"range": {"date": {"gte": "2026-10-01", "lte": "2026-10-31"}}}

    def test_open_ended_lower_bound(self):
        clause, error = build_date_filter("2026-10-01", None, None)
        assert error is None
        assert clause == {"range": {"date": {"gte": "2026-10-01"}}}

    def test_month_granularity_is_accepted(self):
        clause, error = build_date_filter("2026-10", None, None)
        assert error is None
        assert clause == {"range": {"date": {"gte": "2026-10"}}}

    def test_days_back_becomes_a_lower_bound(self):
        clause, error = build_date_filter(None, None, 35)
        assert error is None
        expected = (datetime.now(UTC) - timedelta(days=35)).date().isoformat()
        assert clause == {"range": {"date": {"gte": expected}}}

    def test_days_back_rejects_combination_with_absolute_window(self):
        # The regression this guards: days_back used to be no parameter at all,
        # so it was silently dropped and the search returned unconstrained hits.
        clause, error = build_date_filter("2026-10-01", None, 35)
        assert clause is None
        assert "Cannot combine days_back" in error

    def test_days_back_rejects_non_positive_values(self):
        clause, error = build_date_filter(None, None, 0)
        assert clause is None
        assert "must be 1 or greater" in error

    def test_malformed_date_is_rejected_before_elasticsearch(self):
        clause, error = build_date_filter("01.10.2026", None, None)
        assert clause is None
        assert "Invalid from_date '01.10.2026'" in error
        assert "YYYY-MM-DD" in error

    def test_malformed_upper_bound_names_that_argument(self):
        clause, error = build_date_filter(None, "31/10/2026", None)
        assert clause is None
        assert "Invalid to_date" in error


class TestFormatTotal:
    """Tests for format_total."""

    def test_exact_count_is_rendered_plainly(self):
        assert format_total({"value": 229, "relation": "eq"}) == "229"

    def test_capped_count_is_marked_as_a_lower_bound(self):
        # Elasticsearch stops counting at 10000 and reports a lower bound; the
        # old output printed "Found 10000 results" as if it were exact.
        assert format_total({"value": 10000, "relation": "gte"}) == "more than 10000"

    def test_missing_total_defaults_to_zero(self):
        assert format_total({}) == "0"
