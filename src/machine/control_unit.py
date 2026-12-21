from __future__ import annotations

import logging

from src.isa import Opcode, decode_instruction
from src.machine.datapath import DataPath
from src.microcode import (
    ArSel,
    CondSel,
    MicroInstruction,
    SeqOp,
    WDataSelect,
    build_control_store,
)

logger = logging.getLogger("machine")


def _to_signed32(value: int) -> int:
    u = value & 0xFFFFFFFF
    return u - 0x100000000 if u & 0x80000000 else u


class MapROM:
    def __init__(self, dispatch_table: dict[int, int]) -> None:
        self.dispatch_table = dispatch_table

    def lookup(self, opcode: Opcode) -> int:
        return self.dispatch_table.get(opcode.value, 0)


class MicroProgramROM:
    def __init__(self, words: list[MicroInstruction]) -> None:
        self.words = words

    def read(self, address: int) -> MicroInstruction:
        return self.words[address & 0xFF]


class MPCIncrementer:
    @staticmethod
    def increment(mpc: int) -> int:
        return (mpc + 1) & 0xFF


class MuxMPC:
    @staticmethod
    def select(seq_op: SeqOp, next_maddr: int, mapped: int, mpc_inc: int, flag_status: bool) -> int:
        if seq_op is SeqOp.NEXT_MADDR:
            return next_maddr
        if seq_op is SeqOp.MPC_INC:
            return mpc_inc
        if seq_op is SeqOp.MAP_ADDR:
            return mapped
        if seq_op is SeqOp.FETCH0:
            return 0
        if seq_op is SeqOp.FLAG_STATUS:
            return next_maddr if flag_status else mpc_inc
        return mpc_inc


class MuxCond:
    @staticmethod
    def select(cond_sel: CondSel, z: int, n: int, vcnt_done: bool) -> bool:
        if cond_sel is CondSel.UNCOND:
            return True
        if cond_sel is CondSel.VCNT_LOOP:
            return not vcnt_done
        if cond_sel is CondSel.EQ:
            return z == 1
        if cond_sel is CondSel.NE:
            return z == 0
        if cond_sel is CondSel.LT:
            return n == 1
        if cond_sel is CondSel.GE:
            return n == 0
        if cond_sel is CondSel.LE:
            return n == 1 or z == 1
        if cond_sel is CondSel.GT:
            return n == 0 and z == 0
        return False


class ControlUnit:
    def __init__(self, datapath: DataPath) -> None:
        self.dp: DataPath = datapath
        control_store, dispatch_table = build_control_store()
        self.rom = MicroProgramROM(control_store)
        self.map_rom = MapROM(dispatch_table)
        self.mpc_inc = MPCIncrementer()
        self.mux_mpc = MuxMPC()
        self.mux_cond = MuxCond()
        self.mpc: int = 0
        self.tick_count: int = 0
        self.instruction_count: int = 0
        self.halted: bool = False
        self.addr_to_symbol: dict[int, str] = {}
        self.library_ranges: list[tuple[int, int]] = []
        self._lib_call_stack: list[str] = []
        self._last_logged_state: tuple[object, ...] | None = None

    def set_library_context(
        self,
        symbols: dict[str, int] | None = None,
        library_ranges: list[tuple[int, int]] | None = None,
    ) -> None:
        if symbols:
            self.addr_to_symbol = {addr: name for name, addr in symbols.items()}
        if library_ranges is not None:
            self.library_ranges = list(library_ranges)

    def _is_library_addr(self, addr: int) -> bool:
        return any(start <= addr < end for start, end in self.library_ranges)

    def step(self) -> None:
        if self.halted:
            return

        # 1. Чтение микрокоманды напрямую из комбинационного ROM
        uop = self.rom.read(self.mpc)
        self.tick_count += 1

        if uop.halt_en:
            self.halted = True
            logger.info("HALT: instruction TRAP executed at PC=%08X (ticks: %d)", self.dp.pc, self.tick_count)
            final_str = "".join(chr(b) for b in self.dp.mem.io_output_buffer)
            logger.info("output_buffer: %r", final_str)
            return

        # Вход в код внешнего (библиотечного) модуля на такте FETCH до инкремента PC
        if self.mpc == 0x00 and not self._lib_call_stack and self._is_library_addr(self.dp.pc):
            func_name = self.addr_to_symbol.get(self.dp.pc, f"sub_0x{self.dp.pc:04X}")
            self._lib_call_stack.append(func_name)
            r3_raw = self.dp.srf.read_port_1(3)
            logger.debug("CALL:   %s(r3=%d / 0x%X)", func_name, _to_signed32(r3_raw), r3_raw)

        was_in_lib = bool(self._lib_call_stack)

        # 2. Декодирование IR, проверка условия и чтение SRF
        decoded = decode_instruction(self.dp.ir)
        self.dp.ir_imm = decoded.imm
        flag_status = self.mux_cond.select(uop.cond_sel, self.dp.flag_z, self.dp.flag_n, self.dp.vcnt_done())

        rs1_val = self.dp.srf.read_port_1(decoded.rs1)
        rs2_sel = decoded.rd if (uop.mem_write and uop.wdata_sel is WDataSelect.STB_STW_DATA) else decoded.rs2
        rs2_val = self.dp.srf.read_port_2(rs2_sel)

        # 3. SALU
        self.dp.rs1 = self.dp.select_salu_a(uop.salu_a_sel, rs1_val)
        self.dp.rs2 = self.dp.select_salu_b(uop.salu_b_sel, rs2_val)

        res, new_z, new_n = self.dp.salu.execute(self.dp.rs1, self.dp.rs2, uop.alu_op)
        self.dp.salu_out = res
        self.dp.data_addr = res
        self.dp.branch_target = res & 0xFFFFFFFF

        if uop.flags_we:
            if new_z is not None:
                self.dp.flag_z = new_z
            if new_n is not None:
                self.dp.flag_n = new_n

        # 4. AR и чтение памяти
        if uop.ar_en:
            ar_sel = uop.ar_sel
            if uop.valu_op in ("VLD", "VST"):
                ar_sel = ArSel.DATA_ADDR if self.dp.vcnt == 0 else ArSel.AR_PLUS_4
            self.dp.ar = self.dp.select_ar_in(ar_sel) & 0xFFFFFFFF

        if uop.mem_read:
            self.dp.rdata = self.dp.mem.read(self.dp.ar, mem_size=uop.mem_size)
            if uop.ir_en:
                self.dp.ir = self.dp.rdata & 0xFFFFFFFF

        # 5. Vector DataPath и запись памяти
        if uop.valu_op in ("VADD", "VSUB", "VMUL", "VDIV", "VCMP"):
            v1 = self.dp.vrf.read_port_1(decoded.vs1)
            v2 = self.dp.vrf.read_port_2(decoded.vs2)
            self.dp.valu_out = self.dp.valu.execute(v1, v2, uop.valu_op)
        elif uop.valu_op == "VLD":
            self.dp.packed_data = self.dp.packer.pack(self.dp.vcnt, self.dp.rdata)
        elif uop.valu_op == "VST":
            vrs1 = self.dp.vrf.read_port_1(decoded.vd)
            self.dp.splitted_data = self.dp.splitter.split(vrs1, self.dp.vcnt)

        if uop.vrf_we:
            vrf_wb = self.dp.select_vrf_wb(uop.vrf_sel)
            self.dp.vrf.write_back(decoded.vd, vrf_wb, True)

        if uop.mem_write:
            if uop.wdata_sel is WDataSelect.SPLITTED_DATA:
                self.dp.wdata = self.dp.splitted_data
                self.dp.mem.write(
                    self.dp.ar,
                    0,
                    mem_size=uop.mem_size,
                    wdata_sel=WDataSelect.SPLITTED_DATA,
                    splitted_data=self.dp.splitted_data,
                )
            else:
                self.dp.wdata = rs2_val
                self.dp.mem.write(
                    self.dp.ar,
                    rs2_val,
                    mem_size=uop.mem_size,
                    wdata_sel=WDataSelect.STB_STW_DATA,
                )

        # 6. Обновление регистров по фронту такта
        if uop.vcnt_rst:
            self.dp.vcnt = 0
            self.dp.packer.reset()
        elif uop.vcnt_en:
            self.dp.vcnt = (self.dp.vcnt + 1) & 0x03

        if uop.srf_we:
            srf_wb = self.dp.select_srf_wb(uop.srf_sel)
            self.dp.srf.write_back(decoded.rd, srf_wb, True)

        if uop.lr_en:
            self.dp.lr = self.dp.select_lr_in(uop.lr_sel, rs1_val) & 0xFFFFFFFF

        if uop.pc_en:
            self.dp.pc = self.dp.select_pc_in(uop.pc_sel) & 0xFFFFFFFF

        # Отслеживание вложенных BL и возвратов BLR внутри библиотечного кода
        if self._lib_call_stack and uop.pc_en:
            if decoded.opcode == Opcode.BL:
                nested_name = self.addr_to_symbol.get(self.dp.pc, f"sub_0x{self.dp.pc:04X}")
                self._lib_call_stack.append(nested_name)
            elif decoded.opcode == Opcode.BLR:
                finished = self._lib_call_stack.pop()
                if not self._lib_call_stack:
                    r3_raw = self.dp.srf.read_port_1(3)
                    logger.debug("RETURN: %s -> r3=%d (0x%X)", finished, _to_signed32(r3_raw), r3_raw)

        # 7. Логирование состояния (вне библиотек и только при изменении состояния)
        log_decoded = decode_instruction(self.dp.ir) if uop.ir_en else decoded
        if not was_in_lib and not self._lib_call_stack:
            regs_all = self.dp.srf.get_all()
            vecs_all = self.dp.vrf.get_all()
            state_key = (
                self.dp.pc,
                self.dp.ir,
                self.dp.ar,
                self.dp.lr,
                self.dp.flag_z,
                self.dp.flag_n,
                tuple(regs_all),
                tuple(tuple(vec) for vec in vecs_all),
            )
            if state_key != self._last_logged_state:
                self._last_logged_state = state_key
                non_zero_regs = " ".join(f"r{idx}={val:X}" for idx, val in enumerate(regs_all) if val != 0)
                non_zero_vecs = " ".join(
                    f"v{idx}=[{' '.join(f'{lane:X}' for lane in vec)}]"
                    for idx, vec in enumerate(vecs_all)
                    if any(lane != 0 for lane in vec)
                )
                logger.debug(
                    "TICK: %4d MPC: %02X PC: %08X IR: %08X AR: %08X LR: %08X %-10s Z: %d N: %d R: {%s} V: {%s}",
                    self.tick_count,
                    self.mpc,
                    self.dp.pc,
                    self.dp.ir,
                    self.dp.ar,
                    self.dp.lr,
                    f"[{log_decoded.opcode.name}]",
                    self.dp.flag_z,
                    self.dp.flag_n,
                    non_zero_regs,
                    non_zero_vecs,
                )

        # 8. Выбор следующего адреса микропрограммы (MUX_MPC)
        mapped = self.map_rom.lookup(log_decoded.opcode)
        if uop.seq_op is SeqOp.MAP_ADDR and log_decoded.opcode is not Opcode.TRAP:
            self.instruction_count += 1

        self.mpc = self.mux_mpc.select(
            uop.seq_op,
            uop.next_maddr,
            mapped,
            self.mpc_inc.increment(self.mpc),
            flag_status,
        )
