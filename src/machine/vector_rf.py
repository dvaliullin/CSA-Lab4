from __future__ import annotations


class VectorAddressDecoder:
    def __init__(self, num_regs: int = 32) -> None:
        self.num_regs = num_regs

    def decode_write_enables(self, vr_addr: int, vrf_we_mask: int) -> list[int]:
        addr = vr_addr & 0x1F
        mask = vrf_we_mask & 0x0F
        return [mask if i == addr else 0 for i in range(self.num_regs)]


class VectorLaneBank:
    def __init__(self, num_regs: int = 32) -> None:
        self._regs: list[int] = [0] * num_regs

    def read_mux_1(self, idx: int) -> int:
        return self._regs[idx]

    def read_mux_2(self, idx: int) -> int:
        return self._regs[idx]

    def write(self, idx: int, val: int) -> None:
        self._regs[idx] = val & 0xFFFFFFFF


class VectorRegisterFile:
    def __init__(self, num_regs: int = 32, num_lanes: int = 4) -> None:
        self.address_decoder = VectorAddressDecoder(num_regs)
        self._lanes: list[VectorLaneBank] = [VectorLaneBank(num_regs) for _ in range(num_lanes)]

    def read_port_1(self, vrs1_sel: int) -> list[int]:
        idx = vrs1_sel & 0x1F
        return [lane.read_mux_1(idx) for lane in self._lanes]

    def read_port_2(self, vrs2_sel: int) -> list[int]:
        idx = vrs2_sel & 0x1F
        return [lane.read_mux_2(idx) for lane in self._lanes]

    def write_back(self, vr_addr: int, vrf_wb: list[int], vrf_we: int) -> None:
        if vrf_we == 0:
            return
        enables = self.address_decoder.decode_write_enables(vr_addr, vrf_we)
        for idx, lane_mask in enumerate(enables):
            if lane_mask:
                for lane_idx, lane in enumerate(self._lanes):
                    if (lane_mask >> lane_idx) & 1:
                        lane.write(idx, vrf_wb[lane_idx])

    def get_all(self) -> list[list[int]]:
        return [[lane.read_mux_1(idx) for lane in self._lanes] for idx in range(self.address_decoder.num_regs)]
