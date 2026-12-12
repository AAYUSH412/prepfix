"""MCP server: lets AI agents (Claude Code, Claude Desktop, others) use the PDF fixer.

    prepfix-mcp                     # speaks MCP over stdio

Claude Code:   claude mcp add prepfix -- uv run --directory /path/to/prepfix --extra mcp prepfix-mcp

It works on files on this computer only and never uploads anything.
"""
from __future__ import annotations

from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__
from .cli import doctor, fix_file

server = MCPServer(
    name="prepfix",
    title="prepfix: PDF fixer for CorelDRAW",
    version=__version__,
    instructions=(
        "Fixes print PDFs (also AI and EPS files) so CorelDRAW opens them correctly. "
        "Call check_setup once first. fix_pdf takes a full path to a file on this computer "
        "and writes NAME-fixed.pdf (PDF 1.3: always opens in CorelDRAW, text as curves, "
        "transparency flattened), or with editable=true NAME-editable.pdf (PDF 1.4: text "
        "stays editable), plus NAME.cdr when cdr=true. Read every message: 'warn' ones (a missing "
        "font, a page that looks different) need a human. status 'needs_password' means: ask "
        "the user for the PDF's password and call again with it."),
)


@server.tool(
    title="Fix a PDF for CorelDRAW",
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                idempotentHint=True, openWorldHint=False),
    structured_output=True,
)
async def fix_pdf(path: str, out_dir: str | None = None, cdr: bool = False,
                  cmyk: bool = False, password: str = "",
                  editable: bool = False) -> dict[str, Any]:
    """Fix one PDF, AI or EPS file for CorelDRAW.

    Args:
        path: full path of the input file on this computer.
        out_dir: folder for the results (default: the input file's folder). Existing
            results with the same names are replaced; the input file is never changed.
        cdr: also make a CorelDRAW .cdr file (version 24, CorelDRAW 2022/2023).
        cmyk: convert colours to CMYK for print.
        editable: keep the text editable (PDF 1.4) instead of turning it into curves. Only
            when someone must change the wording; it needs the fonts, and CorelDRAW may show
            transparency wrong in it.
        password: the password, only if a previous call returned status needs_password.

    Returns status (ok, needs_password, wrong_password, not_pdf, error), the messages
    (level ok/info/warn/error, some with links) and the output files with full paths.
    """
    return await anyio.to_thread.run_sync(
        lambda: fix_file(path, out_dir, cdr=cdr, cmyk=cmyk, password=password,
                         editable=editable))


@server.tool(
    title="Check the fixer's setup",
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    structured_output=True,
)
def check_setup() -> dict[str, Any]:
    """Is Ghostscript (always needed) and tracedraw-cli (only for cdr) installed, and where
    is the fonts folder (put missing .ttf fonts there)?"""
    return doctor()


def main():
    server.run("stdio")


if __name__ == "__main__":
    main()
