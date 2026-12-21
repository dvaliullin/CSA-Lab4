from __future__ import annotations

import argparse
import sys
from pathlib import Path

from src.isa import DEFAULT_BASE, MEM_SIZE, format_instruction
from src.machine.memory import SparseMemory
from src.translator.object_module import ObjectModule


class Linker:
    def __init__(self, modules: list[ObjectModule], default_base: int = DEFAULT_BASE):
        self.modules = sorted(
            modules,
            key=lambda m: 0 if m.base_org is not None else (0 if "_start" in m.symbols else 1),
        )
        self.default_base = default_base
        self.base_addr: int = default_base
        self.end_addr: int = default_base
        self.library_ranges: list[tuple[int, int]] = []

    def link(self) -> tuple[SparseMemory, dict[str, int], list[str]]:
        global_symbols: dict[str, int] = {}
        text_bases: list[int] = []
        data_bases: list[int] = []
        module_abs_symbols: list[dict[str, int]] = []

        # 1. Размещаем сначала все .text секции всех модулей
        current_addr = self.default_base
        for mod in self.modules:
            if mod.base_org is not None:
                current_addr = mod.base_org
            current_addr = (current_addr + 3) & ~3
            text_bases.append(current_addr)
            current_addr += len(mod.text_bytes)
            current_addr = (current_addr + 3) & ~3

        entry_idx = next((idx for idx, mod in enumerate(self.modules) if "_start" in mod.symbols), 0)
        self.library_ranges = [
            (text_bases[idx], text_bases[idx] + len(mod.text_bytes))
            for idx, mod in enumerate(self.modules)
            if idx != entry_idx and mod.text_bytes
        ]

        # 2. Размещаем все .data секции следом за всеми .text секциями
        for mod in self.modules:
            current_addr = (current_addr + 3) & ~3
            data_bases.append(current_addr)
            current_addr += len(mod.data_bytes)
            current_addr = (current_addr + 3) & ~3

        self.base_addr = text_bases[0] if text_bases else self.default_base
        self.end_addr = current_addr

        # 3. Вычисляем абсолютные адреса символов и собираем глобальные символы
        for idx, mod in enumerate(self.modules):
            mod_abs: dict[str, int] = {}
            for sym, off in mod.symbols.items():
                sec = mod.symbol_sections.get(sym, ".text")
                sec_base = data_bases[idx] if sec == ".data" else text_bases[idx]
                mod_abs[sym] = sec_base + off
            module_abs_symbols.append(mod_abs)

            for gsym in mod.globals:
                if gsym in mod_abs:
                    global_symbols[gsym] = mod_abs[gsym]

        image = SparseMemory(MEM_SIZE)
        listing_lines: list[str] = []

        # 4. Загружаем .text и .data в память
        for idx, mod in enumerate(self.modules):
            if mod.text_bytes:
                t_base = text_bases[idx]
                image[t_base : t_base + len(mod.text_bytes)] = mod.text_bytes
            if mod.data_bytes:
                d_base = data_bases[idx]
                image[d_base : d_base + len(mod.data_bytes)] = mod.data_bytes

        # 5. Применяем релокации и формируем листинг для .text
        for idx, mod in enumerate(self.modules):
            t_base = text_bases[idx]
            mod_abs = module_abs_symbols[idx]

            for reloc in mod.relocations:
                patch_addr = t_base + reloc.offset
                if reloc.symbol in mod_abs:
                    target_addr = mod_abs[reloc.symbol]
                elif reloc.symbol in global_symbols:
                    target_addr = global_symbols[reloc.symbol]
                else:
                    raise KeyError(f"Undefined symbol: '{reloc.symbol}' in module {mod.name}")

                word = int.from_bytes(image[patch_addr : patch_addr + 4], "little")
                if reloc.rel_type == "ABS16":
                    word &= ~0xFFFF
                    word |= target_addr & 0xFFFF
                elif reloc.rel_type == "REL26":
                    diff = target_addr - (patch_addr + 4)
                    if diff & 0x3:
                        raise ValueError(f"Unaligned branch/jump target for '{reloc.symbol}': {target_addr:#x}")
                    word_off = diff >> 2
                    if not (-(1 << 25) <= word_off < (1 << 25)):
                        raise ValueError(f"Branch/jump target out of 26-bit range for '{reloc.symbol}'")
                    word &= ~0x3FFFFFF
                    word |= word_off & 0x3FFFFFF
                else:
                    raise ValueError(f"Unsupported relocation type: '{reloc.rel_type}'")

                image[patch_addr : patch_addr + 4] = word.to_bytes(4, "little")

            symbols_by_addr = {sym_addr: sym_name for sym_name, sym_addr in global_symbols.items()}
            for sym_name, sym_addr in mod_abs.items():
                symbols_by_addr[sym_addr] = sym_name

            for offset in range(0, len(mod.text_bytes), 4):
                addr = t_base + offset
                word = int.from_bytes(image[addr : addr + 4], "little")
                mnemonic = format_instruction(word, addr, symbols_by_addr)
                listing_lines.append(f"{addr:04X} - {word:08X} - {mnemonic}")

        # 6. Листинг для секций .data
        for idx, mod in enumerate(self.modules):
            d_base = data_bases[idx]
            padded_len = (len(mod.data_bytes) + 3) & ~3
            for offset in range(0, padded_len, 4):
                addr = d_base + offset
                word = int.from_bytes(image[addr : addr + 4], "little")
                listing_lines.append(f"{addr:04X} - {word:08X} - .DATA")

        return image, global_symbols, listing_lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Link relocatable object files into a machine-code binary.")
    parser.add_argument("objects", nargs="+", help="Input .o object files")
    parser.add_argument("-o", "--output", required=True, help="Output .bin file")
    args = parser.parse_args(argv)

    object_paths = [Path(path) for path in args.objects]
    for object_path in object_paths:
        if not object_path.is_file():
            print(f"Error: object file '{object_path}' not found.", file=sys.stderr)
            sys.exit(1)

    try:
        modules = [ObjectModule.load(path) for path in object_paths]
        linker = Linker(modules)
        image, symbols, listing = linker.link()
    except (KeyError, ValueError, OSError) as exc:
        print(f"Linker Error: {exc}", file=sys.stderr)
        sys.exit(1)

    base_addr = linker.base_addr
    end_addr = linker.end_addr

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(bytes(image[:end_addr]))

    ranges_str = (
        ", ".join(f"0x{start:04X}..0x{end:04X}" for start, end in linker.library_ranges)
        if linker.library_ranges
        else "none"
    )
    dump_path = output_path.with_suffix(".dump")
    dump_lines = [
        f"Memory Dump for {output_path.name}",
        f"Base address: 0x{base_addr:04X}, End address: 0x{end_addr:04X}, Size: {end_addr} bytes",
        f"Library .text ranges: {ranges_str}",
        "",
        "Symbol Table:",
    ]
    for symbol, address in sorted(symbols.items(), key=lambda item: item[1]):
        dump_lines.append(f"  {symbol:<20}: 0x{address:04X} ({address})")
    dump_lines.append("\nDisassembly Listing (<address> - <HEXCODE> - <mnemonic>):")
    dump_lines.extend(listing)
    dump_path.write_text("\n".join(dump_lines) + "\n", encoding="utf-8")

    print("Linking successful:")
    print(f"  Binary: {output_path} ({end_addr} bytes)")
    print(f"  Dump:   {dump_path}")


if __name__ == "__main__":
    main()
