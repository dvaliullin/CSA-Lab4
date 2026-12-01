from __future__ import annotations

import argparse
import sys
from pathlib import Path

from src.translator.encoder import InstructionEncoder, _is_int_literal
from src.translator.object_module import ObjectModule, RelocationEntry, SectionItem
from src.translator.preprocessor import Preprocessor

__all__ = [
    "Assembler",
    "InstructionEncoder",
    "ObjectModule",
    "Preprocessor",
    "RelocationEntry",
    "SectionItem",
    "main",
]


def _decode_pstr(raw_content: str, mnemonic: str) -> str:
    raw_str = raw_content.strip()
    if raw_str.lower().startswith(mnemonic):
        raw_str = raw_str[len(mnemonic) :].strip()
    raw_str = raw_str.strip('"')
    try:
        return bytes(raw_str, "utf-8").decode("unicode_escape")
    except (UnicodeDecodeError, ValueError):
        return raw_str


def _assign_section_offsets(items: list[SectionItem], section: str, module: ObjectModule) -> None:
    current_offset = 0
    for idx, it in enumerate(items):
        next_mnemonic = it.mnemonic
        if not next_mnemonic:
            for next_it in items[idx + 1 :]:
                if next_it.mnemonic:
                    next_mnemonic = next_it.mnemonic
                    break
        if next_mnemonic == ".word":
            current_offset = (current_offset + 3) & ~3

        if it.label:
            module.symbols[it.label] = current_offset
            module.symbol_sections[it.label] = section

        if it.mnemonic == ".word":
            cnt = len(" ".join(it.args).replace(",", " ").split())
            current_offset += 4 * cnt
        elif it.mnemonic == ".byte":
            cnt = len(" ".join(it.args).replace(",", " ").split())
            current_offset += cnt
        elif it.mnemonic in (".pstr", ".string"):
            pstr_content = _decode_pstr(it.raw_content, it.mnemonic)
            current_offset += 1 + len(pstr_content)
        elif it.mnemonic:
            current_offset += 4


def _emit_section_items(items: list[SectionItem], buf: bytearray, module: ObjectModule) -> None:
    for it in items:
        if it.mnemonic == ".word":
            while len(buf) % 4 != 0:
                buf.append(0)
            for val_s in " ".join(it.args).replace(",", " ").split():
                val = int(val_s.strip(), 0)
                buf.extend((val & 0xFFFFFFFF).to_bytes(4, "little", signed=False))
        elif it.mnemonic == ".byte":
            for val_s in " ".join(it.args).replace(",", " ").split():
                val = int(val_s.strip(), 0)
                buf.extend((val & 0xFF).to_bytes(1, "little", signed=False))
        elif it.mnemonic in (".pstr", ".string"):
            pstr_content = _decode_pstr(it.raw_content, it.mnemonic)
            buf.append(len(pstr_content) & 0xFF)
            buf.extend(pstr_content.encode("ascii"))
        elif it.mnemonic:
            offset = module.symbols.get(it.label, 0) if it.label else len(buf)
            word = InstructionEncoder.encode(it.mnemonic, it.args, offset, module)
            buf.extend(word.to_bytes(4, "little", signed=False))


class Assembler:
    def __init__(self, filename: str, source_code: str) -> None:
        self.filename = filename
        self.source_code = source_code
        self.preprocessor = Preprocessor()
        self.preprocessed_lines: list[str] = []

    def assemble(self) -> ObjectModule:
        self.preprocessed_lines = self.preprocessor.process(self.source_code)
        module = ObjectModule(name=self.filename)
        current_section = ".text"
        collected_items: list[SectionItem] = []

        for line in self.preprocessed_lines:
            if line.startswith("."):
                parts = line.split()
                directive = parts[0].lower()
                if directive in (".text", ".data", ".section"):
                    current_section = (
                        ".data" if directive == ".data" or (len(parts) > 1 and parts[1] == ".data") else ".text"
                    )
                    continue
                if directive == ".org":
                    module.base_org = int(parts[1], 0)
                    continue
                if directive in (".global", ".globl"):
                    module.globals.append(parts[1])
                    continue
                if directive == ".extern":
                    module.externs.append(parts[1])
                    continue
                if directive in (".word", ".byte", ".pstr", ".string"):
                    raw = line[len(directive) :].strip()
                    collected_items.append(SectionItem(None, directive, parts[1:], current_section, raw))
                    continue

            label = None
            if ":" in line:
                label_part, *rest = line.split(":")
                label = label_part.strip()
                line = ":".join(rest).strip()
                if not line:
                    collected_items.append(SectionItem(label, "", [], current_section, ""))
                    continue

            parts = line.replace(",", " ").split()
            mnemonic = parts[0].lower()
            args = parts[1:]

            if mnemonic == "li":
                mnemonic = "addi"
                args = [args[0], "r0", args[1]]
            elif mnemonic == "lis":
                mnemonic = "addis"
                args = [args[0], "r0", args[1]]
            elif mnemonic == "mr":
                mnemonic = "or"
                args = [args[0], args[1], args[1]]
            elif mnemonic == "nop":
                mnemonic = "ori"
                args = ["r0", "r0", "0"]
            elif len(args) == 3 and _is_int_literal(args[2]):
                shift_map = {"slw": "slwi", "srw": "srwi", "sraw": "srawi"}
                if mnemonic in shift_map:
                    mnemonic = shift_map[mnemonic]

            collected_items.append(SectionItem(label, mnemonic, args, current_section, line))

        text_items = [it for it in collected_items if it.section == ".text"]
        data_items = [it for it in collected_items if it.section == ".data"]

        _assign_section_offsets(text_items, ".text", module)
        _assign_section_offsets(data_items, ".data", module)

        _emit_section_items(text_items, module.text_bytes, module)
        _emit_section_items(data_items, module.data_bytes, module)

        return module


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Translate one assembly source file into a relocatable object file.")
    parser.add_argument("source", help="Source .asm file")
    parser.add_argument("-o", "--output", dest="output_opt", help="Output object file path")
    args = parser.parse_args(argv)

    source_path = Path(args.source)
    if not source_path.is_file():
        print(f"Error: source file '{source_path}' not found.", file=sys.stderr)
        sys.exit(1)

    output_path = Path(args.output_opt) if args.output_opt else Path("out") / f"{source_path.stem}.o"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with source_path.open("r", encoding="utf-8") as source_file:
        assembler = Assembler(source_path.name, source_file.read())
        module = assembler.assemble()

    module.save(output_path)
    prep_path = output_path.with_suffix(".preprocessed")
    prep_path.write_text("\n".join(assembler.preprocessed_lines) + "\n", encoding="utf-8")

    print("Translation successful:")
    print(f"  Object:      {output_path}")
    print(f"  Preprocessed: {prep_path}")


if __name__ == "__main__":
    main()
