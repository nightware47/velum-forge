"""Internal modular sub-package backing the `vflib.quadflow` public facade."""
from __future__ import annotations

from .conformed_parts import (
    add_conformed_domed_disc_bmesh,
    add_conformed_strap_bmesh,
    bridge_2to1_ring,
    cap_ring_coons_quad,
    extrude_welded_rim_flange_bmesh,
    sample_host_loop_strap_stations,
)

__all__ = [
    "add_conformed_domed_disc_bmesh",
    "add_conformed_strap_bmesh",
    "bridge_2to1_ring",
    "cap_ring_coons_quad",
    "extrude_welded_rim_flange_bmesh",
    "sample_host_loop_strap_stations",
]
