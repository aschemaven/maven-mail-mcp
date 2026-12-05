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

"""Tests for rejection of undeclared tool arguments."""

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mail_mcp.server.server import StrictArgumentsFastMCP


async def echo(text: str, times: int = 1) -> str:
    """Echo text, for testing argument handling."""
    return text * times


@pytest.fixture
def server():
    mcp = StrictArgumentsFastMCP(name="test-server")
    mcp.add_tool(echo)
    return mcp


class TestStrictArguments:
    """Tests for StrictArgumentsFastMCP.call_tool."""

    async def test_declared_arguments_are_accepted(self, server):
        result = await server.call_tool("echo", {"text": "ab", "times": 2})
        assert "abab" in str(result)

    async def test_defaults_still_apply(self, server):
        result = await server.call_tool("echo", {"text": "x"})
        assert "x" in str(result)

    async def test_undeclared_argument_is_refused(self, server):
        # The regression this guards: the SDK registers call_tool with
        # validate_input=False, so an unknown argument used to be dropped and
        # the call answered as if the caller had never passed it.
        with pytest.raises(ToolError) as exc:
            await server.call_tool("echo", {"text": "x", "days_back": 35})

        assert "days_back" in str(exc.value)

    async def test_error_names_the_accepted_arguments(self, server):
        with pytest.raises(ToolError) as exc:
            await server.call_tool("echo", {"text": "x", "nonsense": 1})

        message = str(exc.value)
        assert "text" in message
        assert "times" in message

    async def test_all_unexpected_arguments_are_listed(self, server):
        with pytest.raises(ToolError) as exc:
            await server.call_tool("echo", {"text": "x", "aaa": 1, "zzz": 2})

        message = str(exc.value)
        assert "aaa" in message
        assert "zzz" in message

    async def test_unknown_tool_is_left_to_the_sdk(self, server):
        # Not our error to report: the SDK already raises for unknown tools,
        # and shadowing it here would hide the real cause.
        with pytest.raises(Exception) as exc:
            await server.call_tool("no_such_tool", {"whatever": 1})

        assert "no_such_tool" in str(exc.value)
