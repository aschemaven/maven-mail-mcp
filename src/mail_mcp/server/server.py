#
# Copyright 2025 The Apache Software Foundation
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

"""MCP server implementation for Maven mailing list archives."""

# MUST import logging_config FIRST to configure stderr output

import structlog
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

import mail_mcp.logging_config  # noqa: F401
from mail_mcp.config import settings
from mail_mcp.server.tools import (
    find_references,
    get_message,
    get_thread,
    list_available_lists,
    search_by_contributor,
    search_emails,
)

logger = structlog.get_logger(__name__)


class StrictArgumentsFastMCP(FastMCP):
    """
    FastMCP variant that refuses arguments no tool declares.

    The SDK derives each tool's argument model from the function signature and
    registers the handler with `validate_input=False`, which its own comment
    marks as kept "for backwards compatibility". Pydantic's default
    `extra="ignore"` therefore applies and an argument the server does not know
    is dropped without a word.

    That silence is the dangerous part. A caller that misremembers a parameter
    name gets a confident answer to a question it never asked - a `days_back`
    window that was never applied reads as "no mail matched in that period"
    rather than "that filter does not exist". Refusing the call costs one
    round trip; a plausible wrong answer costs trust in every other answer.

    The permitted names come from the published input schema via the public
    `list_tools()`, so they cannot drift from what clients are told.
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._known_arguments: dict[str, set[str]] | None = None

    async def _permitted_arguments(self, name: str) -> set[str] | None:
        """
        Look up the argument names a tool declares.

        Args:
            name: Tool name as the caller addressed it

        Returns:
            The declared argument names, or None if they cannot be determined
        """
        if self._known_arguments is None:
            self._known_arguments = {
                tool.name: set((tool.inputSchema or {}).get("properties") or {})
                for tool in await self.list_tools()
            }
        return self._known_arguments.get(name)

    async def call_tool(self, name: str, arguments: dict):
        permitted = await self._permitted_arguments(name)
        # An unknown tool is the SDK's error to report, not ours.
        if permitted is not None:
            unexpected = sorted(set(arguments) - permitted)
            if unexpected:
                logger.warning(
                    "tool_call_unknown_arguments",
                    tool=name,
                    unexpected=unexpected,
                )
                raise ToolError(
                    f"Unknown argument(s) for {name}: {', '.join(unexpected)}. "
                    f"Accepted arguments: {', '.join(sorted(permitted))}"
                )
        return await super().call_tool(name, arguments)


def create_server() -> FastMCP:
    """
    Create and configure the MCP server for Maven mailing list archives.

    Returns:
        Configured FastMCP server instance
    """
    # Create FastMCP server. The strict subclass rejects undeclared
    # arguments instead of silently discarding them.
    mcp = StrictArgumentsFastMCP(
        name="maven-mail-mcp",
        instructions="""
        Maven Mailing List Archive Server

        This server provides access to Apache Maven mailing list archives,
        with support for searching discussions, retrieving messages, and
        analyzing threads.

        Available tools:
        - list_available_lists: List all indexed mailing lists (dev@, users@, etc.)
        - search_emails: Full-text search across email archives (with optional from_address filter)
        - search_by_contributor: Find all emails from a specific contributor
        - get_message: Retrieve a specific message by ID
        - get_thread: Retrieve an entire email thread
        - find_references: Find emails referencing JIRA issues or GitHub PRs

        The archives include discussions from dev@maven.apache.org, users@maven.apache.org,
        and other Maven project mailing lists, indexed with metadata extraction for
        JIRA references, GitHub references, version numbers, and decisions.

        Use list_available_lists first to see which mailing lists are indexed.
        """,
        debug=settings.log_level == "DEBUG",
    )

    # Register tools
    mcp.add_tool(list_available_lists)
    mcp.add_tool(search_emails)
    mcp.add_tool(search_by_contributor)
    mcp.add_tool(get_message)
    mcp.add_tool(get_thread)
    mcp.add_tool(find_references)

    # Register custom HTTP endpoints (included in streamable_http_app)
    @mcp.custom_route("/health", methods=["GET"])
    async def health_check(request: Request) -> Response:
        """Health check endpoint for container orchestration."""
        return JSONResponse({
            "status": "healthy",
            "service": "maven-mail-mcp",
            "elasticsearch_url": settings.elasticsearch_url
        })

    @mcp.custom_route("/info", methods=["GET"])
    async def server_info_route(request: Request) -> Response:
        """Get MCP server information and capabilities."""
        return JSONResponse({
            "name": "maven-mail-mcp",
            "version": "1.0.0",
            "tools": [
                {"name": "list_available_lists", "description": "List indexed mailing lists"},
                {"name": "search_emails", "description": "Search archives"},
                {"name": "search_by_contributor", "description": "Find by contributor"},
                {"name": "get_message", "description": "Get message by ID"},
                {"name": "get_thread", "description": "Get email thread"},
                {"name": "find_references", "description": "Find JIRA/GitHub refs"}
            ],
            "note": "For full MCP protocol support, use /mcp endpoint with an MCP client"
        })

    logger.info(
        "mcp_server_created",
        name="maven-mail-mcp",
        tools=[
            "list_available_lists", "search_emails", "search_by_contributor",
            "get_message", "get_thread", "find_references"
        ],
    )

    return mcp


# Create global server instance
server = create_server()
