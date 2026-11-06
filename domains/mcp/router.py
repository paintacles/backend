"""Stateless HTTP router for Model Context Protocol (MCP).

Mounted at /api/v1/mcp. Processes atomic JSON-RPC 2.0 requests over HTTP POST.
Supports anonymous discovery for public tools and scoped token verification for customer tools.
"""

from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.rate_limit import limit
from domains.mcp.deps import AgentContext, get_agent_context
from domains.mcp.server import mcp_server

router = APIRouter(prefix="/mcp", tags=["mcp"])


@router.post("", status_code=status.HTTP_200_OK)
@limit("agent_read")
async def handle_mcp_post(
    request: Request,
    context: AgentContext = Depends(get_agent_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Execute a stateless JSON-RPC 2.0 MCP request over HTTP POST."""
    try:
        body = await request.json()
    except ValueError, UnicodeDecodeError:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error: invalid JSON"},
            },
        )

    response_data = await mcp_server.dispatch(body, context, db)
    if response_data is None:
        # Notifications return 204 No Content
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return JSONResponse(status_code=status.HTTP_200_OK, content=jsonable_encoder(response_data))


@router.get("", status_code=status.HTTP_200_OK)
@limit("agent_public_read")
async def get_mcp_status(request: Request) -> dict[str, Any]:
    """Liveness probe and transport capability discovery for MCP."""
    _ = request
    return {
        "status": "healthy",
        "transport": "stateless_http_post",
        "endpoint": "/api/v1/mcp",
        "protocolVersion": "2024-11-05",
    }
