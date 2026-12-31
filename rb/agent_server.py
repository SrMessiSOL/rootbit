"""Experimental, stdio-only MCP entry point. Keep the SDK optional for the CLI."""
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Literal

MAX_BYTES = 16 * 1024
BuildProfile = Literal["experimental"] | None
# Use our interpreter and package directory even if a client starts in another project.
WORKER = "import sys; sys.path.insert(0, sys.argv[1]); from rb.agent_work import main; main()"


def invoke(action, source, **data):
    request = json.dumps(dict(action=action, source=source, **data), ensure_ascii=False).encode()
    if len(source.encode()) > MAX_BYTES or len(request) > MAX_BYTES * 3:
        return {"ok": False, "error": "Expected at most 16 KiB of source and 48 KiB total"}
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-B", "-c", WORKER, str(Path(__file__).resolve().parents[1])],
            input=request, capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Compiler exceeded 20 seconds"}
    if process.returncode:
        return {"ok": False, "error": "Compiler worker failed"}
    return json.loads(process.stdout)


def serve():
    try:
        from mcp.server import MCPServer
    except ImportError as exc:
        raise SystemExit("Install this checkout with the [mcp] extra in a virtual environment") from exc

    server = MCPServer("Rootbit", instructions=(
        "Use trusted inline Rootbit source only. Start with rootbit_example. "
        "Verification covers stated IR properties. Simulations use disposable test accounts."))

    @server.tool()
    def rootbit_example() -> dict[str, Any]:
        """Return a complete bounded quote program, inputs and a signed account fixture."""
        return {"source": ("program bounded\ninput amount:u64\n"
                           "account state mut signer owned quote:u64\n"
                           "require amount <= 1000000\nprove amount * 997 <= 997000000\n"
                           "state.quote = amount * 997\naccept\n"),
                "inputs": {"amount": 2}, "accounts": {"state": {"quote": 1}}}

    @server.tool()
    def rootbit_compile(source: str, include_elf: bool = False, profile: BuildProfile = None) -> dict[str, Any]:
        """Build inline .root source. Use profile="experimental" for the shared benchmark manifest."""
        return invoke("compile", source, include_elf=include_elf, profile=profile)

    @server.tool()
    def rootbit_bundle(routes: list[dict[str, Any]], include_elf: bool = False,
                       profile: Literal["experimental"] = "experimental",
                       errors: dict[str, Any] | None = None) -> dict[str, Any]:
        """Link checked inline {tag, source} handlers and generate per-selector TypeScript and ABIs.

        Supply unique u8 tags. Optional errors map named checks such as signer.payer
        to positive custom codes. No filesystem paths, deployment or transaction signing.
        """
        return invoke("bundle", json.dumps(routes, ensure_ascii=False), include_elf=include_elf,
                      profile=profile, errors=errors)

    @server.tool()
    def rootbit_verify(source: str, profile: BuildProfile = None) -> dict[str, Any]:
        """Check explicit prove/contract obligations on IR with Z3. Inspect verification.status."""
        return invoke("verify", source, profile=profile)

    @server.tool()
    def rootbit_certify(source: str, promise: str, expected_elf_sha256: str,
                        profile: Literal["experimental"] = "experimental") -> dict[str, Any]:
        """Check a full inline .promise on the exact experimental build named by its ELF digest.

        The source declaration in promise is only a label. The tool never resolves it.
        Inspect verification.status and assumptions. Supports fixed modeled ABIs only.
        """
        return invoke("certify", source, promise=promise, expected_elf_sha256=expected_elf_sha256,
                      profile=profile)

    @server.tool()
    def rootbit_client(source: str, profile: BuildProfile = None) -> dict[str, Any]:
        """Generate the CLI's TypeScript client and ABI for a fixed account list."""
        return invoke("client", source, profile=profile)

    @server.tool()
    def rootbit_simulate(source: str, inputs: dict[str, Any],
                         accounts: dict[str, dict[str, Any]],
                         field_encoding: Literal["integer", "decimal"] = "integer",
                         profile: BuildProfile = None) -> dict[str, Any]:
        """Run once in fresh LiteSVM. Status zero means committed.

        Use field_encoding="decimal" for unsigned decimal strings in all u8/u64
        inputs and account fields, including returned accounts, to preserve precision.
        """
        return invoke("simulate", source, inputs=inputs, accounts=accounts,
                      field_encoding=field_encoding, profile=profile)

    @server.tool()
    def rootbit_simulate_batch(source: str, instructions: list[dict[str, Any]],
                               accounts: dict[str, dict[str, Any]],
                               field_encoding: Literal["integer", "decimal"] = "integer",
                               profile: BuildProfile = None) -> dict[str, Any]:
        """Run 1–8 ordered inputs on one program in a signed atomic LiteSVM transaction.

        Use the same fixed account fixture as rootbit_simulate. A nonzero program status
        rolls back all writes. failed_index is zero-based and null on success.
        Use field_encoding="decimal" for unsigned decimal strings in all u8/u64
        inputs and account fields, including returned accounts, to preserve precision.
        """
        return invoke("simulate_batch", source, instructions=instructions, accounts=accounts,
                      field_encoding=field_encoding, profile=profile)

    @server.tool()
    def rootbit_simulate_spl(source: str, amounts: list[Any],
                             profile: BuildProfile = None) -> dict[str, Any]:
        """Simulate 1-8 classic SPL transfers in one signed LiteSVM transaction.

        Use unsigned decimal strings, one u64 input, then ordered SPL program,
        two writable token accounts and signer. Initial test balances are 7 and 5.
        Returns committed balances, failure index, observed transfer CPIs and fee.
        """
        return invoke("simulate_spl", source, amounts=amounts, profile=profile)

    server.run(transport="stdio")
