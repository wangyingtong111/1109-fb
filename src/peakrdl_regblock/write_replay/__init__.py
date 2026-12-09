"""Optional bounded, tagged write-replay tracking.

The normal regblock write path assumes every accepted write is a new register
access.  A link that can lose a response may retransmit the same write instead.
For non-idempotent fields (for example ``wot`` or write-one-clear fields),
replaying that write would repeat the field side effect.

The optional tracker adds a transaction identity (tag) sideband in front of
address decode.  It stores one bounded entry per tag, suppresses retransmissions
with the same tag and payload, and forwards every new transaction exactly once.
The feature is disabled by default so existing CPU interfaces and timing are
unchanged.
"""

import os
from typing import TYPE_CHECKING

import jinja2 as jj

if TYPE_CHECKING:
    from ..exporter import RegblockExporter


class WriteReplay:
    STATUS_WIDTH = 4

    STATUS_NEW = 0
    STATUS_REPLAY = 1
    STATUS_CONFLICT = 2
    STATUS_WRAP = 3
    STATUS_NO_EFFECT = 4

    def __init__(self, exp: 'RegblockExporter') -> None:
        self.exp = exp
        ds = exp.ds
        self.enabled = bool(ds.write_replay_enabled)
        self.tag_width = int(ds.write_replay_tag_width)
        self.generation_width = int(ds.write_replay_generation_width)

        if self.enabled:
            if not 1 <= self.tag_width <= 12:
                raise ValueError("write_replay_tag_width must be between 1 and 12")
            if not 1 <= self.generation_width <= 8:
                raise ValueError("write_replay_generation_width must be between 1 and 8")

        self._template_env = jj.Environment(
            loader=jj.FileSystemLoader(os.path.dirname(__file__)),
            undefined=jj.StrictUndefined,
        )

    @property
    def tag_count(self) -> int:
        return 1 << self.tag_width

    @property
    def status_width(self) -> int:
        return self.STATUS_WIDTH

    @property
    def reset_async(self) -> bool:
        reset = self.exp.cpuif.reset
        if reset is not None:
            return bool(reset.get_property('async'))
        return bool(self.exp.ds.default_reset_async)

    @property
    def port_declaration(self) -> str:
        if not self.enabled:
            return ""

        lines = [
            f"input wire [{self.tag_width - 1}:0] wr_replay_tag",
            "input wire wr_replay_release_valid",
            f"input wire [{self.tag_width - 1}:0] wr_replay_release_tag",
            "output wire wr_replay_response_valid",
            f"output wire [{self.tag_width - 1}:0] wr_replay_response_tag",
            f"output wire [{self.status_width - 1}:0] wr_replay_response_status",
            f"output wire [{self.generation_width - 1}:0] wr_replay_generation",
            f"output wire [{self.exp.cpuif.data_width - 1}:0] wr_replay_response_mask",
            f"output wire [{self.tag_width}:0] wr_replay_occupied",
        ]
        return ",\n".join(lines)

    @property
    def core_req_signal(self) -> str:
        return "wr_replay_core_req" if self.enabled else "cpuif_req_masked"

    @property
    def core_is_wr_signal(self) -> str:
        return "wr_replay_core_req_is_wr" if self.enabled else "cpuif_req_is_wr"

    @property
    def core_addr_signal(self) -> str:
        return "wr_replay_core_addr" if self.enabled else "cpuif_addr"

    @property
    def core_data_signal(self) -> str:
        return "wr_replay_core_wr_data" if self.enabled else "cpuif_wr_data"

    @property
    def core_biten_signal(self) -> str:
        return "wr_replay_core_wr_biten" if self.enabled else "cpuif_wr_biten"

    @property
    def response_ack_signal(self) -> str:
        """Acknowledgement used only for a suppressed (non-forwarded) write."""
        return "wr_replay_response_ack"

    def _render(self, template_name: str) -> str:
        template = self._template_env.get_template(template_name)
        return template.render({
            "wr": self,
            "ds": self.exp.ds,
            "cpuif": self.exp.cpuif,
            "get_always_ff_event": self.exp.dereferencer.get_always_ff_event,
            "get_resetsignal": self.exp.dereferencer.get_resetsignal,
        })

    def get_instantiation(self) -> str:
        if not self.enabled:
            return ""
        return self._render("instantiation_tmpl.sv")

    def get_tracker_definition(self) -> str:
        if not self.enabled:
            return ""
        return self._render("tracker_tmpl.sv")
