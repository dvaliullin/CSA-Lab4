from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto


class AluOp(Enum):
    NOP = auto()
    PASS_A = auto()
    PASS_B = auto()
    ADD = auto()
    SUB = auto()
    MUL = auto()
    DIV = auto()
    MOD = auto()
    AND = auto()
    OR = auto()
    XOR = auto()
    LSL = auto()
    LSR = auto()
    ASR = auto()
    CMP = auto()
    CMPL = auto()
    ADDIS = auto()


class SaluASel(Enum):
    NONE = auto()
    RS1 = auto()
    PC_OUT = auto()


class SaluBSel(Enum):
    NONE = auto()
    RS2 = auto()
    IR_IMM = auto()


class SrfSel(Enum):
    SALU_OUT = 0
    RDATA = 1
    RET_ADDR = 2


class VrfSel(Enum):
    VALU_OUT = 0
    RDATA = 1


class LrSel(Enum):
    PC_OUT = 0
    RS1 = 1


class PcSel(Enum):
    PC_PLUS_4 = 0
    BRANCH_TARGET = 1
    BLR_TARGET = 2


class ArSel(Enum):
    PC_OUT = 0
    DATA_ADDR = 1
    AR_PLUS_4 = 2


class CondSel(Enum):
    NONE = 0  # 000 -> 0 (MPC + 1)
    EQ = 1  # 001 -> Z
    NE = 2  # 010 -> ~Z
    LT = 3  # 011 -> N
    GE = 4  # 100 -> ~N
    LE = 5  # 101 -> N | Z
    GT = 6  # 110 -> ~(N | Z)
    UNCOND = 7  # 111 -> 1 (NEXT_MADDR)


class MemSize(Enum):
    BYTE = "BYTE"
    WORD = "WORD"


class WDataSelect(Enum):
    STB_STW_DATA = "STB_STW_DATA"
    SPLITTED_DATA = "SPLITTED_DATA"


@dataclass(frozen=True)
class MicroInstruction:
    # Scalar DataPath
    alu_op: AluOp = AluOp.NOP
    salu_a_sel: SaluASel = SaluASel.NONE
    salu_b_sel: SaluBSel = SaluBSel.NONE
    srf_sel: SrfSel = SrfSel.SALU_OUT
    srf_we: bool = False
    flags_we: bool = False

    # Flow Control
    ir_en: bool = False
    pc_en: bool = False
    pc_sel: PcSel = PcSel.PC_PLUS_4
    lr_en: bool = False
    lr_sel: LrSel = LrSel.PC_OUT
    ar_en: bool = False
    ar_sel: ArSel = ArSel.PC_OUT
    halt_en: bool = False

    # Memory
    mem_read: bool = False
    mem_write: bool = False
    mem_size: MemSize = MemSize.WORD
    wdata_sel: WDataSelect = WDataSelect.STB_STW_DATA

    # Vector DataPath
    valu_op: str = "NONE"
    vrf_we: int = 0  # 4-битная маска записи VRF_WE[3:0] (Lane 0..3)
    vrf_sel: VrfSel = VrfSel.VALU_OUT
    vout_sel: int = 0  # 2-битный выбор дорожки MUX_VOUT (0..3)

    # Control Unit Sequencer
    cond_sel: CondSel = CondSel.NONE
    seq_op: bool = False
    mpc_rst: bool = False
    next_maddr: int = 0


def build_control_store() -> tuple[list[MicroInstruction], dict[int, int]]:
    store: list[MicroInstruction] = [MicroInstruction() for _ in range(256)]
    dispatch: dict[int, int] = {}

    # Часть A: Общие циклы (0x00..0x03)
    store[0x00] = MicroInstruction(
        ar_sel=ArSel.PC_OUT,
        ar_en=True,
        mem_read=True,
        mem_size=MemSize.WORD,
        ir_en=True,
        pc_sel=PcSel.PC_PLUS_4,
        pc_en=True,
    )
    store[0x01] = MicroInstruction(seq_op=True)
    store[0x02] = MicroInstruction(mpc_rst=True)
    dispatch[0x00] = 0x02  # NOP (3 такта)

    store[0x03] = MicroInstruction(halt_en=True, cond_sel=CondSel.UNCOND, next_maddr=0x03)
    dispatch[0x3F] = 0x03  # TRAP (3 такта)

    # Часть B: Скалярные команды R-типа (4 такта)
    r_alu = [
        (0x01, 0x04, AluOp.ADD),
        (0x02, 0x06, AluOp.SUB),
        (0x03, 0x08, AluOp.MUL),
        (0x04, 0x0A, AluOp.DIV),
        (0x05, 0x0C, AluOp.MOD),
        (0x06, 0x0E, AluOp.AND),
        (0x07, 0x10, AluOp.OR),
        (0x08, 0x12, AluOp.XOR),
        (0x09, 0x14, AluOp.LSL),
        (0x0A, 0x16, AluOp.LSR),
        (0x0B, 0x18, AluOp.ASR),
    ]
    for opcode, base_addr, alu_op in r_alu:
        store[base_addr] = MicroInstruction(alu_op=alu_op, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.RS2)
        store[base_addr + 1] = MicroInstruction(
            alu_op=alu_op,
            salu_a_sel=SaluASel.RS1,
            salu_b_sel=SaluBSel.RS2,
            srf_sel=SrfSel.SALU_OUT,
            srf_we=True,
            mpc_rst=True,
        )
        dispatch[opcode] = base_addr

    # CMPW / CMPLW
    store[0x1A] = MicroInstruction(alu_op=AluOp.CMP, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.RS2)
    store[0x1B] = MicroInstruction(
        alu_op=AluOp.CMP, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.RS2, flags_we=True, mpc_rst=True
    )
    dispatch[0x0C] = 0x1A

    store[0x1C] = MicroInstruction(alu_op=AluOp.CMPL, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.RS2)
    store[0x1D] = MicroInstruction(
        alu_op=AluOp.CMPL, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.RS2, flags_we=True, mpc_rst=True
    )
    dispatch[0x0D] = 0x1C

    # ADDIS / LIS
    store[0x1E] = MicroInstruction(alu_op=AluOp.ADDIS, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM)
    store[0x1F] = MicroInstruction(
        alu_op=AluOp.ADDIS,
        salu_a_sel=SaluASel.RS1,
        salu_b_sel=SaluBSel.IR_IMM,
        srf_sel=SrfSel.SALU_OUT,
        srf_we=True,
        mpc_rst=True,
    )
    dispatch[0x0E] = 0x1E

    # Часть C: Скалярные команды I-типа (4 такта)
    i_alu = [
        (0x10, 0x20, AluOp.ADD),
        (0x11, 0x22, AluOp.SUB),
        (0x12, 0x24, AluOp.AND),
        (0x13, 0x26, AluOp.OR),
        (0x15, 0x2A, AluOp.LSL),
        (0x16, 0x2C, AluOp.LSR),
        (0x17, 0x2E, AluOp.ASR),
    ]
    for opcode, base_addr, alu_op in i_alu:
        store[base_addr] = MicroInstruction(alu_op=alu_op, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM)
        store[base_addr + 1] = MicroInstruction(
            alu_op=alu_op,
            salu_a_sel=SaluASel.RS1,
            salu_b_sel=SaluBSel.IR_IMM,
            srf_sel=SrfSel.SALU_OUT,
            srf_we=True,
            mpc_rst=True,
        )
        dispatch[opcode] = base_addr

    # CMPWI
    store[0x28] = MicroInstruction(alu_op=AluOp.CMP, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM)
    store[0x29] = MicroInstruction(
        alu_op=AluOp.CMP, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM, flags_we=True, mpc_rst=True
    )
    dispatch[0x14] = 0x28

    # Часть D: Скалярная память / MMIO (5 тактов)
    store[0x30] = MicroInstruction(
        alu_op=AluOp.ADD, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM, ar_sel=ArSel.DATA_ADDR, ar_en=True
    )
    store[0x31] = MicroInstruction(mem_read=True, mem_size=MemSize.WORD)
    store[0x32] = MicroInstruction(srf_sel=SrfSel.RDATA, srf_we=True, mpc_rst=True)
    dispatch[0x18] = 0x30

    store[0x33] = MicroInstruction(
        alu_op=AluOp.ADD, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM, ar_sel=ArSel.DATA_ADDR, ar_en=True
    )
    store[0x34] = MicroInstruction(mem_read=True, mem_size=MemSize.BYTE)
    store[0x35] = MicroInstruction(srf_sel=SrfSel.RDATA, srf_we=True, mpc_rst=True)
    dispatch[0x19] = 0x33

    store[0x36] = MicroInstruction(
        alu_op=AluOp.ADD, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM, ar_sel=ArSel.DATA_ADDR, ar_en=True
    )
    store[0x37] = MicroInstruction(mem_write=True, mem_size=MemSize.WORD, wdata_sel=WDataSelect.STB_STW_DATA)
    store[0x38] = MicroInstruction(mpc_rst=True)
    dispatch[0x20] = 0x36

    store[0x39] = MicroInstruction(
        alu_op=AluOp.ADD, salu_a_sel=SaluASel.RS1, salu_b_sel=SaluBSel.IR_IMM, ar_sel=ArSel.DATA_ADDR, ar_en=True
    )
    store[0x3A] = MicroInstruction(mem_write=True, mem_size=MemSize.BYTE, wdata_sel=WDataSelect.STB_STW_DATA)
    store[0x3B] = MicroInstruction(mpc_rst=True)
    dispatch[0x21] = 0x39

    # Часть E: Ветвления, переходы и LR (4-5 тактов)
    branch_conds = [
        (0x28, CondSel.EQ),
        (0x29, CondSel.NE),
        (0x2A, CondSel.LT),
        (0x2B, CondSel.GE),
        (0x2C, CondSel.LE),
        (0x2D, CondSel.GT),
    ]
    for idx, (b_op, cond_sel) in enumerate(branch_conds):
        chk_addr = 0x40 + idx * 2
        no_addr = chk_addr + 1
        store[chk_addr] = MicroInstruction(cond_sel=cond_sel, next_maddr=0x4C)
        store[no_addr] = MicroInstruction(mpc_rst=True)
        dispatch[b_op] = chk_addr

    store[0x4C] = MicroInstruction(
        alu_op=AluOp.ADD,
        salu_a_sel=SaluASel.PC_OUT,
        salu_b_sel=SaluBSel.IR_IMM,
        pc_sel=PcSel.BRANCH_TARGET,
        pc_en=True,
        mpc_rst=True,
    )

    store[0x4E] = MicroInstruction(alu_op=AluOp.ADD, salu_a_sel=SaluASel.PC_OUT, salu_b_sel=SaluBSel.IR_IMM)
    store[0x4F] = MicroInstruction(
        alu_op=AluOp.ADD,
        salu_a_sel=SaluASel.PC_OUT,
        salu_b_sel=SaluBSel.IR_IMM,
        pc_sel=PcSel.BRANCH_TARGET,
        pc_en=True,
        mpc_rst=True,
    )
    dispatch[0x30] = 0x4E

    store[0x50] = MicroInstruction(lr_sel=LrSel.PC_OUT, lr_en=True)
    store[0x51] = MicroInstruction(alu_op=AluOp.ADD, salu_a_sel=SaluASel.PC_OUT, salu_b_sel=SaluBSel.IR_IMM)
    store[0x52] = MicroInstruction(
        alu_op=AluOp.ADD,
        salu_a_sel=SaluASel.PC_OUT,
        salu_b_sel=SaluBSel.IR_IMM,
        pc_sel=PcSel.BRANCH_TARGET,
        pc_en=True,
        mpc_rst=True,
    )
    dispatch[0x31] = 0x50

    store[0x53] = MicroInstruction(pc_sel=PcSel.BLR_TARGET)
    store[0x54] = MicroInstruction(pc_sel=PcSel.BLR_TARGET, pc_en=True, mpc_rst=True)
    dispatch[0x32] = 0x53

    store[0x55] = MicroInstruction(srf_sel=SrfSel.RET_ADDR)
    store[0x56] = MicroInstruction(srf_sel=SrfSel.RET_ADDR, srf_we=True, mpc_rst=True)
    dispatch[0x33] = 0x55

    store[0x57] = MicroInstruction(lr_sel=LrSel.RS1)
    store[0x58] = MicroInstruction(lr_sel=LrSel.RS1, lr_en=True, mpc_rst=True)
    dispatch[0x3B] = 0x57

    # Часть F: Векторная SIMD-арифметика (4 такта, VRF_WE = 0b1111)
    for opcode, base_addr, valu_op in [
        (0x34, 0x60, "VADD"),
        (0x35, 0x62, "VSUB"),
        (0x36, 0x64, "VMUL"),
        (0x37, 0x66, "VDIV"),
        (0x38, 0x68, "VCMP"),
    ]:
        store[base_addr] = MicroInstruction(valu_op=valu_op)
        store[base_addr + 1] = MicroInstruction(valu_op=valu_op, vrf_sel=VrfSel.VALU_OUT, vrf_we=0b1111, mpc_rst=True)
        dispatch[opcode] = base_addr

    # Часть G: Векторная память (6 тактов, без Packer и VCNT)
    # LVX (0x70..0x73)
    store[0x70] = MicroInstruction(
        alu_op=AluOp.ADD,
        salu_a_sel=SaluASel.RS1,
        salu_b_sel=SaluBSel.IR_IMM,
        ar_sel=ArSel.DATA_ADDR,
        ar_en=True,
        mem_read=True,
        mem_size=MemSize.WORD,
        vrf_sel=VrfSel.RDATA,
        vrf_we=0b0001,
    )
    store[0x71] = MicroInstruction(
        ar_sel=ArSel.AR_PLUS_4, ar_en=True, mem_read=True, mem_size=MemSize.WORD, vrf_sel=VrfSel.RDATA, vrf_we=0b0010
    )
    store[0x72] = MicroInstruction(
        ar_sel=ArSel.AR_PLUS_4, ar_en=True, mem_read=True, mem_size=MemSize.WORD, vrf_sel=VrfSel.RDATA, vrf_we=0b0100
    )
    store[0x73] = MicroInstruction(
        ar_sel=ArSel.AR_PLUS_4,
        ar_en=True,
        mem_read=True,
        mem_size=MemSize.WORD,
        vrf_sel=VrfSel.RDATA,
        vrf_we=0b1000,
        mpc_rst=True,
    )
    dispatch[0x39] = 0x70

    # STVX (0x74..0x77)
    store[0x74] = MicroInstruction(
        alu_op=AluOp.ADD,
        salu_a_sel=SaluASel.RS1,
        salu_b_sel=SaluBSel.IR_IMM,
        ar_sel=ArSel.DATA_ADDR,
        ar_en=True,
        vout_sel=0,
        mem_write=True,
        mem_size=MemSize.WORD,
        wdata_sel=WDataSelect.SPLITTED_DATA,
    )
    store[0x75] = MicroInstruction(
        ar_sel=ArSel.AR_PLUS_4,
        ar_en=True,
        vout_sel=1,
        mem_write=True,
        mem_size=MemSize.WORD,
        wdata_sel=WDataSelect.SPLITTED_DATA,
    )
    store[0x76] = MicroInstruction(
        ar_sel=ArSel.AR_PLUS_4,
        ar_en=True,
        vout_sel=2,
        mem_write=True,
        mem_size=MemSize.WORD,
        wdata_sel=WDataSelect.SPLITTED_DATA,
    )
    store[0x77] = MicroInstruction(
        ar_sel=ArSel.AR_PLUS_4,
        ar_en=True,
        vout_sel=3,
        mem_write=True,
        mem_size=MemSize.WORD,
        wdata_sel=WDataSelect.SPLITTED_DATA,
        mpc_rst=True,
    )
    dispatch[0x3A] = 0x74

    return store, dispatch
