from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

from src.machine.control_unit import ControlUnit
from src.machine.datapath import DataPath
from src.machine.memory import Memory
from src.machine.scalar_alu import ScalarALU
from src.machine.scalar_rf import ScalarRegisterFile
from src.machine.vector_alu import VectorALU
from src.machine.vector_rf import VectorRegisterFile

__all__ = [
    "ControlUnit",
    "DataPath",
    "Memory",
    "ScalarALU",
    "ScalarRegisterFile",
    "VectorALU",
    "VectorRegisterFile",
    "collapse_loops",
    "main",
    "run_simulation",
]

_TICK_RE = re.compile(r"TICK:\s+\d+\s+MPC:\s+([0-9A-Fa-f]+)\s+PC:\s+([0-9A-Fa-f]+)")
_TICK_STATE_RE = re.compile(r"TICK:\s+\d+\s+MPC:\s+[0-9A-Fa-f]+\s+(PC:\s+[0-9A-Fa-f]+.*)$")


def deduplicate_unchanged_ticks(lines: list[str]) -> list[str]:
    result: list[str] = []
    prev_state: str | None = None
    for line in lines:
        match = _TICK_STATE_RE.search(line)
        if not match:
            result.append(line)
            continue
        state = match.group(1)
        if state == prev_state:
            continue
        prev_state = state
        result.append(line)
    return result


def _chunk_has_io(chunk_lines: list[str]) -> bool:
    return any(marker in ln for ln in chunk_lines for marker in ("INPUT:", "OUTPUT:", "CALL:", "RETURN:"))


def _collapse_chunks(
    chunks: list[tuple[str, list[str]]],
    min_loop_len: int = 2,
    max_loop_len: int = 300,
    min_reps: int = 3,
) -> list[str]:
    pcs = [pc for pc, _ in chunks]
    out: list[str] = []
    i = 0
    n = len(chunks)

    while i < n:
        if not pcs[i]:
            out.extend(chunks[i][1])
            i += 1
            continue

        matched_len = 0
        max_l = min(max_loop_len, (n - i) // min_reps)
        for length in range(min_loop_len, max_l + 1):
            window = pcs[i : i + length]
            if not all(window):
                continue
            if all(
                pcs[i + r * length : i + (r + 1) * length] == window
                and not any(_chunk_has_io(lines) for _, lines in chunks[i + r * length : i + (r + 1) * length])
                for r in range(min_reps)
            ):
                matched_len = length
                break

        if matched_len > 0:
            pattern = pcs[i : i + matched_len]
            reps = min_reps
            while (
                i + (reps + 1) * matched_len <= n
                and pcs[i + reps * matched_len : i + (reps + 1) * matched_len] == pattern
                and not any(
                    _chunk_has_io(lines) for _, lines in chunks[i + reps * matched_len : i + (reps + 1) * matched_len]
                )
            ):
                reps += 1

            out.extend(_collapse_chunks(chunks[i : i + matched_len], min_loop_len, max_loop_len, min_reps))
            omitted_lines = sum(len(lines) for _, lines in chunks[i + matched_len : i + reps * matched_len])
            out.append(
                f"... [loop of {matched_len} instructions repeated {reps - 1} more times "
                f"({omitted_lines} log lines omitted)] ..."
            )
            i += reps * matched_len
        else:
            out.extend(chunks[i][1])
            i += 1

    return out


def collapse_loops(log_text: str) -> str:
    normalized = log_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return ""

    lines = deduplicate_unchanged_ticks(normalized.splitlines())
    chunks: list[tuple[str, list[str]]] = []
    current_pc = ""
    current_lines: list[str] = []

    for line in lines:
        match = _TICK_RE.search(line)
        if match:
            mpc_hex, pc_hex = match.groups()
            if int(mpc_hex, 16) == 0:
                if current_lines:
                    chunks.append((current_pc, current_lines))
                current_pc = pc_hex
                current_lines = [line]
                continue
        elif "HALT:" in line:
            if current_lines:
                chunks.append((current_pc, current_lines))
            chunks.append(("", [line]))
            current_pc = ""
            current_lines = []
            continue

        current_lines.append(line)

    if current_lines:
        chunks.append((current_pc, current_lines))

    collapsed = _collapse_chunks(chunks)
    return "\n".join(collapsed) + "\n"


def run_simulation(
    code_image: bytes | bytearray,
    start_pc: int = 0x0000,
    stdin_text: str = "",
    limit: int = 100000,
    symbols: dict[str, int] | None = None,
    library_ranges: list[tuple[int, int]] | None = None,
) -> tuple[str, int, int]:
    dp = DataPath()
    dp.mem.raw_mem[0 : len(code_image)] = code_image
    dp.pc = start_pc
    if stdin_text:
        dp.mem.io_input_buffer = [ord(c) for c in stdin_text]

    cu = ControlUnit(dp)
    if symbols or library_ranges:
        cu.set_library_context(symbols, library_ranges)

    while not cu.halted and cu.tick_count < limit:
        cu.step()

    output = "".join(chr(b) for b in dp.mem.io_output_buffer)
    return output, cu.instruction_count, cu.tick_count


def _load_dump_context(bin_path: Path) -> tuple[dict[str, int], list[tuple[int, int]]]:
    dump_path = bin_path.with_suffix(".dump")
    if not dump_path.is_file():
        return {}, []

    symbols: dict[str, int] = {}
    library_ranges: list[tuple[int, int]] = []
    in_sym_table = False

    for line in dump_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Library .text ranges:"):
            raw = line.partition(":")[2].strip()
            if raw != "none":
                for part in raw.split(","):
                    start_s, _, end_s = part.strip().partition("..")
                    if start_s and end_s:
                        library_ranges.append((int(start_s, 0), int(end_s, 0)))
            continue
        if line.strip() == "Symbol Table:":
            in_sym_table = True
            continue
        if in_sym_table:
            if not line.strip() or line.startswith("Disassembly Listing"):
                break
            name_part, _, rest = line.partition(":")
            addr_token = rest.strip().split()[0] if rest.strip() else ""
            if name_part.strip() and addr_token:
                symbols[name_part.strip()] = int(addr_token, 0)

    return symbols, library_ranges


def setup_logger(log_dest: str | None, debug: bool) -> logging.Handler | None:
    if not log_dest and not debug:
        logging.disable(logging.CRITICAL)
        return None

    logger = logging.getLogger("machine")
    level = logging.DEBUG if debug else logging.INFO
    logger.setLevel(level)

    formatter = logging.Formatter("%(levelname)-7s %(name)s:%(funcName)-10s %(message)s")

    handler: logging.Handler
    if log_dest == "-" or (debug and not log_dest):
        handler = logging.StreamHandler(sys.stderr)
    else:
        assert log_dest is not None
        p = Path(log_dest)
        p.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(p, mode="w", encoding="utf-8")

    handler.setLevel(level)
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return handler


def detect_entry(code_image: bytes) -> int:
    for address in range(0, len(code_image) - 3, 4):
        if code_image[address : address + 4] != b"\x00\x00\x00\x00":
            return address
    raise ValueError("Binary image does not contain an executable instruction")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="PowerPC/AltiVec RISC Microcoded Processor Simulator.")
    parser.add_argument("binary", help="Path to executable binary file (.bin)")
    parser.add_argument("--input", "-i", dest="input_file", help="Path to text file with input tokens (STDIN)")
    parser.add_argument(
        "--log",
        "-l",
        dest="log_dest",
        nargs="?",
        const="-",
        default=None,
        help="Log file path. If specified without argument, logs to console (stderr)",
    )
    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        help="Enable detailed tick-by-tick step trace of the processor",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100000,
        help="Maximum simulation tick limit (default: 100000)",
    )
    args = parser.parse_args(argv)

    bin_path = Path(args.binary)
    if not bin_path.is_file():
        print(f"Error: binary file '{bin_path}' not found.", file=sys.stderr)
        sys.exit(1)

    with open(bin_path, "rb") as f_bin:
        bin_data = f_bin.read()

    stdin_text = ""
    if args.input_file:
        inp_path = Path(args.input_file)
        if not inp_path.is_file():
            print(f"Error: input file '{inp_path}' not found.", file=sys.stderr)
            sys.exit(1)
        with open(inp_path, "r", encoding="utf-8") as f_in:
            stdin_text = f_in.read()

    handler = setup_logger(args.log_dest, args.debug)
    symbols, library_ranges = _load_dump_context(bin_path)

    try:
        output_str, instr_cnt, ticks_cnt = run_simulation(
            code_image=bytearray(bin_data),
            start_pc=detect_entry(bin_data),
            stdin_text=stdin_text,
            limit=args.limit,
            symbols=symbols,
            library_ranges=library_ranges,
        )
    finally:
        if handler:
            logging.getLogger("machine").removeHandler(handler)
            handler.close()

    if isinstance(handler, logging.FileHandler):
        log_path = Path(handler.baseFilename)
        log_path.write_text(collapse_loops(log_path.read_text(encoding="utf-8")), encoding="utf-8")

    print(output_str, end="" if output_str.endswith("\n") else "\n")
    print(f"Instructions executed: {instr_cnt}")
    print(f"Simulation ticks:      {ticks_cnt}")


if __name__ == "__main__":
    main()
