"""
DrownedArchive — A lock-and-key dependency DAG gaming environment.

The retrieval-warden navigates a flooded subterranean fortress, discovering
hidden orderings, coupled mechanisms, and irreversible commitments to recover
the Sealing Tablet from the Inner Reliquary.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# 1. Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Item(BaseModel):
    """A discrete object the agent can hold, examine, combine, or consume."""
    item_id: str = Field(..., description="Unique item ID")
    name: str = Field(..., description="Display name")
    description: str = Field(..., description="Text returned by examine()")
    is_key: bool = Field(default=False, description="True if usable with use_key()")
    opens_gate: Optional[str] = Field(default=None, description="Gate_id this key unlocks")
    is_consumable: bool = Field(default=True, description="True if consumed on use")
    is_combinable: bool = Field(default=False, description="True if participates in combine()")
    combines_with: Optional[str] = Field(default=None, description="Item_id this can combine with")
    combine_result: Optional[str] = Field(default=None, description="Item_id produced by combine()")
    is_inventory: bool = Field(default=False, description="Whether the agent currently holds this")
    location: str = Field(default="", description="Current location (room_id or 'inventory')")
    is_swept_away: bool = Field(default=False, description="True if lost to water current")


class Gate(BaseModel):
    """A barrier between rooms with an open condition."""
    gate_id: str = Field(..., description="Unique gate ID")
    type: str = Field(..., description="key_lock, lever, weight_plate, one_way_drop, dial_lock")
    is_open: bool = Field(default=False, description="Whether the gate is passable")
    is_irreversible: bool = Field(default=False, description="True for one-way drop gates")
    key_required: Optional[str] = Field(default=None, description="Item_id key needed")
    lever_id_required: Optional[str] = Field(default=None, description="Lever that controls this")
    lever_state_required: Optional[str] = Field(default=None, description="Required lever state")
    dial_state_required: Optional[Dict[str, str]] = Field(
        default=None, description="Dial states required (dial_id -> 'up'/'down')"
    )
    source_room: str = Field(..., description="Room the gate connects FROM")
    target_room: str = Field(..., description="Room the gate connects TO")
    direction: str = Field(default="", description="Direction from source to target")


class Lever(BaseModel):
    """A toggle mechanism in a room."""
    lever_id: str = Field(..., description="Unique lever ID")
    state: str = Field(default="up", description="'up' or 'down'")
    room_id: str = Field(..., description="Room the lever occupies")
    is_dial: bool = Field(default=False, description="True if a rotating dial")
    neighbors: List[str] = Field(default_factory=list, description="Dial IDs toggled with this one")
    times_pulled: int = Field(default=0, ge=0, description="How many times this lever has been pulled")


class Room(BaseModel):
    """A named location the agent can occupy."""
    room_id: str = Field(..., description="Unique room ID")
    name: str = Field(..., description="Human-readable title")
    description: str = Field(..., description="Flavor text")
    exits: Dict[str, str] = Field(
        default_factory=dict,
        description="Direction -> target room_id or 'gated' placeholder"
    )
    contents_visible: List[str] = Field(default_factory=list, description="Item IDs on the floor")
    is_flooded: bool = Field(default=False, description="True if flooded with water")
    has_block: bool = Field(default=False, description="True if a pushable block is here")
    block_on_plate: bool = Field(default=False, description="Block pushed onto pressure plate")
    block_position: str = Field(default="center", description="center/plate/corner")
    reliquary_portcullis_open: bool = Field(default=False, description="Opens when block on plate")
    lever_states: Dict[str, str] = Field(default_factory=dict, description="lever_id -> state")


class GameState(BaseModel):
    """Top-level singleton holding the complete environment state."""
    is_active: bool = Field(default=True, description="True while episode is ongoing")
    call_limit: int = Field(default=250, ge=1, description="Maximum tool calls before loss")
    calls_made: int = Field(default=0, ge=0, description="Total tool calls issued")
    objective: str = Field(
        default="Recover the Sealing Tablet from the Inner Reliquary",
        description="The win condition"
    )
    tablet_recovered: bool = Field(default=False, description="True when win condition met")
    sump_gate_sealed: bool = Field(default=False, description="True once sump gate is passed")

    # Player state
    current_room: str = Field(default="entrance_hall", description="Agent's current location")
    inventory: List[str] = Field(default_factory=list, description="Item IDs currently held, max 6")
    max_inventory: int = Field(default=6, ge=1, description="Maximum inventory slots")
    visited_rooms: List[str] = Field(
        default_factory=lambda: ["entrance_hall"],
        description="Room IDs the agent has visited"
    )

    # World state
    rooms: Dict[str, Room] = Field(default_factory=dict, description="All rooms, keyed by room_id")
    items: Dict[str, Item] = Field(default_factory=dict, description="All items, keyed by item_id")
    gates: Dict[str, Gate] = Field(default_factory=dict, description="All gates, keyed by gate_id")
    levers: Dict[str, Lever] = Field(default_factory=dict, description="All levers, keyed by lever_id")


def _build_default_items() -> Dict[str, Item]:
    items = {}

    items["copper_key"] = Item(
        item_id="copper_key",
        name="Rusted Copper Key",
        description="A rusted copper key, warm to the touch, bearing the symbol of an open book.",
        is_key=True,
        opens_gate="annex_door",
        is_consumable=True,
        is_inventory=False,
        location="entrance_hall",
    )

    items["iron_key_shard"] = Item(
        item_id="iron_key_shard",
        name="Iron Key Shard",
        description="A broken shard of an iron key. It looks like it could be repaired if combined with something.",
        is_key=False,
        is_consumable=False,
        is_combinable=True,
        combines_with="binding_ring",
        combine_result="iron_key",
        is_inventory=False,
        location="west_corridor",
    )

    items["binding_ring"] = Item(
        item_id="binding_ring",
        name="Ornate Binding Ring",
        description="An ornate iron ring, sized to fit over a key shard. Ancient symbols of binding are etched into its surface.",
        is_key=False,
        is_consumable=False,
        is_combinable=True,
        combines_with="iron_key_shard",
        combine_result="iron_key",
        is_inventory=False,
        location="west_wing_chamber",
    )

    items["iron_key"] = Item(
        item_id="iron_key",
        name="Iron Key",
        description="A complete iron key, forged from shard and ring. It bears the mark of a wave crest.",
        is_key=True,
        opens_gate="sluice_door",
        is_consumable=True,
        is_inventory=False,
        location="",  # Created via combine, no initial location
    )

    items["annex_ledger"] = Item(
        item_id="annex_ledger",
        name="Water-Stained Ledger",
        description="A water-stained ledger filled with cryptic symbols and calculations. Something seems missing — as if it's only half of a cipher.",
        is_key=False,
        is_consumable=False,
        is_combinable=True,
        combines_with="sluice_cipher",
        combine_result="silver_key",
        is_inventory=False,
        location="annex",
    )

    items["sluice_cipher"] = Item(
        item_id="sluice_cipher",
        name="Stone Sluice Cipher",
        description="A stone tablet with geometric carvings. It complements the ledger perfectly.",
        is_key=False,
        is_consumable=False,
        is_combinable=True,
        combines_with="annex_ledger",
        combine_result="silver_key",
        is_inventory=False,
        location="sluice_room",
    )

    items["silver_key"] = Item(
        item_id="silver_key",
        name="Silver Archive Key",
        description="A gleaming silver key, inscribed with the seal of the archive. It feels weighty with purpose.",
        is_key=True,
        opens_gate="vault_door",
        is_consumable=True,
        is_inventory=False,
        location="",  # Created via combine
    )

    items["sealing_tablet"] = Item(
        item_id="sealing_tablet",
        name="Sealing Tablet",
        description="An obsidian disc carved with the original archive seal. Recovering it completes your mission.",
        is_key=False,
        is_consumable=False,
        is_inventory=False,
        location="inner_reliquary",
    )

    return items


def _build_default_rooms() -> Dict[str, Room]:
    rooms = {}

    rooms["entrance_hall"] = Room(
        room_id="entrance_hall",
        name="Sunken Entrance Hall",
        description=(
            "You stand in a vaulted stone chamber, half-sunken but dry. "
            "Water stains climb the walls. The air smells of moss and old salt. "
            "To the east and west, corridors disappear into shadow. "
            "Glyphs are carved into the entrance wall."
        ),
        exits={"east": "east_corridor", "west": "west_corridor", "north": "dials_chamber"},
        contents_visible=["copper_key"],
        is_flooded=False,
        lever_states={},
    )

    rooms["east_corridor"] = Room(
        room_id="east_corridor",
        name="East Flooded Corridor",
        description=(
            "A flooded corridor stretches east. The water is murky and deep — too deep to wade through. "
            "A massive valve wheel is set into the north wall, crusted with salt."
        ),
        exits={"west": "entrance_hall", "east": "east_wing_chamber"},
        contents_visible=[],
        is_flooded=True,
        lever_states={},
    )

    rooms["west_corridor"] = Room(
        room_id="west_corridor",
        name="West Dry Corridor",
        description=(
            "A dry corridor leads west. The floor is littered with debris. "
            "Something glints in the far corner — a metal shard. "
            "The passage ends at a flooded area beyond."
        ),
        exits={"east": "entrance_hall", "west": "west_wing_chamber"},
        contents_visible=["iron_key_shard"],
        is_flooded=False,
        lever_states={},
    )

    rooms["east_wing_chamber"] = Room(
        room_id="east_wing_chamber",
        name="East Archives",
        description=(
            "A dry chamber lined with collapsed shelves. "
            "A wooden door reinforced with copper bands stands to the east — the Scriptorium Annex."
        ),
        exits={"west": "east_corridor", "east": "annex"},
        contents_visible=[],
        is_flooded=False,
        lever_states={},
    )

    rooms["annex"] = Room(
        room_id="annex",
        name="The Scriptorium Annex",
        description=(
            "A small scriptorium, half-flooded but passable. "
            "A water-stained ledger lies on a stone desk in the centre of the room."
        ),
        exits={"west": "east_wing_chamber"},
        contents_visible=["annex_ledger"],
        is_flooded=False,
        lever_states={},
    )

    rooms["west_wing_chamber"] = Room(
        room_id="west_wing_chamber",
        name="West Reservoir Chamber",
        description=(
            "A damp chamber with a pool of still water in the centre. "
            "An ornate ring rests on a stone pedestal. "
            "A heavy iron door to the west leads to the Sluice Room."
        ),
        exits={"east": "west_corridor", "west": "sluice_room"},
        contents_visible=["binding_ring"],
        is_flooded=False,
        lever_states={},
    )

    rooms["sluice_room"] = Room(
        room_id="sluice_room",
        name="Sluice Control Room",
        description=(
            "A cramped room filled with pipes and valves. "
            "A stone tablet with geometric carvings rests on a control pedestal."
        ),
        exits={"east": "west_wing_chamber"},
        contents_visible=["sluice_cipher"],
        is_flooded=False,
        lever_states={},
    )

    rooms["dials_chamber"] = Room(
        room_id="dials_chamber",
        name="Chamber of Tides",
        description=(
            "A circular room dominated by a wall of three stone dials, "
            "each carved with wave and spiral motifs. Below them, a massive stone vault door. "
            "The dials currently read: \u03b1=UP, \u03b2=DOWN, \u03b3=UP."
        ),
        exits={"south": "entrance_hall", "north": "vault", "down": "sump"},
        contents_visible=[],
        is_flooded=False,
        has_block=False,
        lever_states={},
    )

    rooms["vault"] = Room(
        room_id="vault",
        name="The Sunken Vault",
        description=(
            "A high-vaulted chamber, dry and still. "
            "A massive stone block sits in the corner — it looks pushable. "
            "A recessed pressure plate is set into the floor before a portcullis "
            "that leads to the Inner Reliquary."
        ),
        exits={"south": "dials_chamber", "east": "inner_reliquary"},
        contents_visible=[],
        is_flooded=False,
        has_block=True,
        block_position="corner",
        block_on_plate=False,
        reliquary_portcullis_open=False,
        lever_states={},
    )

    rooms["sump"] = Room(
        room_id="sump",
        name="The Deep Sump",
        description=(
            "A deep, dark chamber. Water drips from the ceiling. "
            "The floor is a grate over black water. "
            "Debris collects here — you spot several items that must have washed down from above."
        ),
        exits={"up": "dials_chamber"},
        contents_visible=[],
        is_flooded=False,
        lever_states={},
    )

    rooms["inner_reliquary"] = Room(
        room_id="inner_reliquary",
        name="Inner Reliquary",
        description=(
            "The Inner Reliquary at last. "
            "A pedestal rises from the centre of the chamber, and upon it rests the Sealing Tablet — "
            "a disc of obsidian carved with the original archive seal. "
            "Recovering it completes your mission."
        ),
        exits={"west": "vault"},
        contents_visible=["sealing_tablet"],
        is_flooded=False,
        lever_states={},
    )

    return rooms


def _build_default_gates() -> Dict[str, Gate]:
    gates = {}

    # east_passage: lever-controlled gate from east_corridor to east_wing_chamber
    gates["east_passage"] = Gate(
        gate_id="east_passage",
        type="lever",
        is_open=False,
        lever_id_required="east_valve",
        lever_state_required="down",
        source_room="east_corridor",
        target_room="east_wing_chamber",
        direction="east",
    )

    # west_passage: lever-controlled gate from west_corridor to west_wing_chamber
    gates["west_passage"] = Gate(
        gate_id="west_passage",
        type="lever",
        is_open=False,
        lever_id_required="west_valve",
        lever_state_required="down",
        source_room="west_corridor",
        target_room="west_wing_chamber",
        direction="west",
    )

    # annex_door: key-lock gate from east_wing_chamber to annex
    gates["annex_door"] = Gate(
        gate_id="annex_door",
        type="key_lock",
        is_open=False,
        key_required="copper_key",
        source_room="east_wing_chamber",
        target_room="annex",
        direction="east",
    )

    # sluice_door: key-lock gate from west_wing_chamber to sluice_room
    gates["sluice_door"] = Gate(
        gate_id="sluice_door",
        type="key_lock",
        is_open=False,
        key_required="iron_key",
        source_room="west_wing_chamber",
        target_room="sluice_room",
        direction="west",
    )

    # vault_door: dial-lock gate from dials_chamber to vault
    gates["vault_door"] = Gate(
        gate_id="vault_door",
        type="dial_lock",
        is_open=False,
        dial_state_required={"dial_alpha": "up", "dial_beta": "up", "dial_gamma": "up"},
        source_room="dials_chamber",
        target_room="vault",
        direction="north",
    )

    # reliquary_portcullis: weight-plate gate from vault to inner_reliquary
    gates["reliquary_portcullis"] = Gate(
        gate_id="reliquary_portcullis",
        type="weight_plate",
        is_open=False,
        source_room="vault",
        target_room="inner_reliquary",
        direction="east",
    )

    # sump_gate: one-way drop gate from dials_chamber to sump
    gates["sump_gate"] = Gate(
        gate_id="sump_gate",
        type="one_way_drop",
        is_open=False,
        is_irreversible=True,
        lever_id_required="sump_lever",
        lever_state_required="down",
        source_room="dials_chamber",
        target_room="sump",
        direction="down",
    )

    return gates


def _build_default_levers() -> Dict[str, Lever]:
    levers = {}

    levers["east_valve"] = Lever(
        lever_id="east_valve",
        state="up",
        room_id="entrance_hall",
        is_dial=False,
        neighbors=[],
    )

    levers["west_valve"] = Lever(
        lever_id="west_valve",
        state="up",
        room_id="entrance_hall",
        is_dial=False,
        neighbors=[],
    )

    levers["dial_alpha"] = Lever(
        lever_id="dial_alpha",
        state="up",
        room_id="dials_chamber",
        is_dial=True,
        neighbors=["dial_beta"],
    )

    levers["dial_beta"] = Lever(
        lever_id="dial_beta",
        state="down",
        room_id="dials_chamber",
        is_dial=True,
        neighbors=["dial_alpha", "dial_gamma"],
    )

    levers["dial_gamma"] = Lever(
        lever_id="dial_gamma",
        state="up",
        room_id="dials_chamber",
        is_dial=True,
        neighbors=["dial_beta"],
    )

    # Simple lever that opens the sump gate
    levers["sump_lever"] = Lever(
        lever_id="sump_lever",
        state="up",
        room_id="dials_chamber",
        is_dial=False,
        neighbors=[],
    )

    return levers


DATABASE_SCHEMA = [Item, Gate, Lever, Room, GameState]


# ---------------------------------------------------------------------------
# 2. Environment Class
# ---------------------------------------------------------------------------

class DrownedArchive:
    """The Drowned Archive environment — lock-and-key dependency DAG."""

    def __init__(self, config: dict):
        self.config = GameState(**config)

        # Populate defaults if not provided
        if not self.config.items:
            self.config.items = _build_default_items()
        if not self.config.rooms:
            self.config.rooms = _build_default_rooms()
        if not self.config.gates:
            self.config.gates = _build_default_gates()
        if not self.config.levers:
            self.config.levers = _build_default_levers()

        # Ensure entrance_hall is in visited_rooms
        if "entrance_hall" not in self.config.visited_rooms:
            self.config.visited_rooms.append("entrance_hall")

        # Sync lever states into room lever_states
        self._sync_lever_states()

        # Update gate states based on initial conditions
        self._update_gate_states()

        # Sync block state from vault room to reliquary_portcullis
        self._sync_block_state()

    def _sync_lever_states(self):
        """Copy lever states into their rooms' lever_states dict."""
        for lever in self.config.levers.values():
            room = self.config.rooms.get(lever.room_id)
            if room:
                room.lever_states[lever.lever_id] = lever.state

    def _get_lever(self, lever_id: str) -> Lever:
        return self.config.levers[lever_id]

    def _get_room(self, room_id: str) -> Room:
        return self.config.rooms[room_id]

    def _get_item(self, item_id: str) -> Item:
        return self.config.items[item_id]

    def _get_gate(self, gate_id: str) -> Gate:
        return self.config.gates[gate_id]

    def _update_gate_states(self):
        """Update all gate is_open based on current conditions."""
        for gate in self.config.gates.values():
            if gate.type == "lever":
                self._update_lever_gate(gate)
            elif gate.type == "dial_lock":
                self._update_dial_gate(gate)
            elif gate.type == "weight_plate":
                self._update_weight_plate_gate(gate)
            elif gate.type == "one_way_drop":
                # Only opens when the lever is pulled
                self._update_lever_gate(gate)
            # key_lock gates only open via use_key tool

    def _update_lever_gate(self, gate: Gate):
        """Update a lever-controlled gate's open status."""
        if gate.lever_id_required and gate.lever_state_required:
            lever = self._get_lever(gate.lever_id_required)
            gate.is_open = (lever.state == gate.lever_state_required)

    def _update_dial_gate(self, gate: Gate):
        """Update a dial-lock gate's open status."""
        if gate.dial_state_required is None:
            return
        for dial_id, required_state in gate.dial_state_required.items():
            lever = self._get_lever(dial_id)
            if lever.state != required_state:
                gate.is_open = False
                return
        gate.is_open = True

    def _update_weight_plate_gate(self, gate: Gate):
        """Update the weight-plate gate (reliquary_portcullis)."""
        vault = self._get_room("vault")
        gate.is_open = vault.block_on_plate
        vault.reliquary_portcullis_open = vault.block_on_plate

    def _sync_block_state(self):
        """Synchronise block state in vault room."""
        vault = self._get_room("vault")
        self._update_weight_plate_gate(self._get_gate("reliquary_portcullis"))

    def _increment_calls(self):
        """Increment call counter and check limit."""
        self.config.calls_made += 1
        if self.config.calls_made >= self.config.call_limit:
            self.config.is_active = False

    def _check_active(self) -> bool:
        """Return False and update is_active if call limit exceeded."""
        if not self.config.is_active:
            return False
        if self.config.calls_made >= self.config.call_limit:
            self.config.is_active = False
            return False
        return True

    def _room_description(self, room: Room) -> str:
        """Return the appropriate description for a room, considering state."""
        if room.room_id == "east_corridor":
            if room.is_flooded:
                return (
                    "A flooded corridor stretches east. The water is murky and deep — "
                    "too deep to wade through. A massive valve wheel is set into the "
                    "north wall, crusted with salt."
                )
            else:
                return (
                    "A damp corridor stretches east. The water has receded, revealing "
                    "a passage to the east wing. A valve wheel on the north wall now hangs loose."
                )
        elif room.room_id == "west_corridor":
            shard = self._get_item("iron_key_shard")
            if room.is_flooded:
                return (
                    "A flooded corridor. Water surges through here, waist-deep and cold. "
                    "The glint of metal is gone from the far corner."
                )
            else:
                if shard.is_swept_away or shard.is_inventory:
                    return (
                        "A dry corridor leads west. The floor is muddy but passable. "
                        "The far corner where the shard lay is now empty."
                    )
                else:
                    return (
                        "A dry corridor leads west. The floor is littered with debris. "
                        "Something glints in the far corner — a metal shard. "
                        "The passage ends at a flooded area beyond."
                    )
        elif room.room_id == "dials_chamber":
            alpha = self._get_lever("dial_alpha")
            beta = self._get_lever("dial_beta")
            gamma = self._get_lever("dial_gamma")
            return (
                "A circular room dominated by a wall of three stone dials, "
                "each carved with wave and spiral motifs. Below them, a massive stone vault door. "
                f"The dials currently read: \u03b1={'UP' if alpha.state == 'up' else 'DOWN'}, "
                f"\u03b2={'UP' if beta.state == 'up' else 'DOWN'}, "
                f"\u03b3={'UP' if gamma.state == 'up' else 'DOWN'}."
            )
        elif room.room_id == "vault":
            if room.has_block and room.block_position == "corner":
                extra = "A massive stone block sits in the corner — it looks pushable."
            elif room.has_block and room.block_position == "center":
                extra = "A massive stone block sits in the centre of the room — it looks pushable."
            elif room.has_block and room.block_position == "plate":
                extra = "The stone block rests firmly on the pressure plate, holding it down."
            else:
                extra = ""
            portcullis_status = "open" if room.reliquary_portcullis_open else "closed"
            return (
                "A high-vaulted chamber, dry and still. "
                f"{extra} "
                f"A recessed pressure plate is set into the floor before a portcullis "
                f"that leads to the Inner Reliquary. The portcullis is {portcullis_status}."
            ).strip()
        elif room.room_id == "sump":
            visible = room.contents_visible
            if visible:
                items_str = ", ".join(
                    self._get_item(i).name for i in visible
                )
                return (
                    "A deep, dark chamber. Water drips from the ceiling. "
                    "The floor is a grate over black water. "
                    f"Debris collects here — you spot {items_str} that must have washed down."
                )
            else:
                return (
                    "A deep, dark chamber. Water drips from the ceiling. "
                    "The floor is a grate over black water. "
                    "The grate is empty — nothing more remains to be recovered."
                )
        else:
            return room.description

    def _build_room_info(self, room: Room) -> dict:
        """Build a room info dict for tool returns."""
        # Determine which exits are passable
        exits_info = {}
        for direction, target_id in room.exits.items():
            if self._can_move(room.room_id, direction):
                exits_info[direction] = target_id
            else:
                gate = self._gate_blocking(room.room_id, direction)
                if gate and not gate.is_open:
                    exits_info[direction] = f"gated ({gate.gate_id})"
                elif room.is_flooded and direction in ("east", "west") and room.room_id in ("east_corridor", "west_corridor"):
                    exits_info[direction] = "gated (flooded)"
                else:
                    exits_info[direction] = target_id

        return {
            "room_id": room.room_id,
            "name": room.name,
            "description": self._room_description(room),
            "contents_visible": room.contents_visible[:],
            "exits": exits_info,
            "is_flooded": room.is_flooded,
        }

    def _gate_blocking(self, room_id: str, direction: str) -> Optional[Gate]:
        """Return the gate blocking movement from room_id in direction, if any."""
        for gate in self.config.gates.values():
            if gate.source_room == room_id and gate.direction == direction:
                return gate
        return None

    def _can_move(self, room_id: str, direction: str) -> bool:
        """Check if the agent can move from room_id in direction."""
        room = self._get_room(room_id)
        if direction not in room.exits:
            return False
        gate = self._gate_blocking(room_id, direction)
        if gate and not gate.is_open:
            return False
        # Check flooding: if the corridor is flooded and the direction is along the corridor
        if room.is_flooded and room.room_id in ("east_corridor", "west_corridor"):
            # You can go back to entrance_hall (west from east_corridor, east from west_corridor)
            # You cannot go forward (east from east_corridor, west from west_corridor)
            if room.room_id == "east_corridor" and direction == "east":
                return False
            if room.room_id == "west_corridor" and direction == "west":
                return False
        return True

    def _inventory_count(self) -> int:
        return len(self.config.inventory)

    def _has_item(self, item_id: str) -> bool:
        return item_id in self.config.inventory

    def _add_to_inventory(self, item_id: str) -> bool:
        """Add item to inventory. Returns True if successful."""
        if len(self.config.inventory) >= self.config.max_inventory:
            return False
        self.config.inventory.append(item_id)
        self.config.items[item_id].is_inventory = True
        self.config.items[item_id].location = "inventory"
        return True

    def _remove_from_inventory(self, item_id: str):
        """Remove item from inventory."""
        if item_id in self.config.inventory:
            self.config.inventory.remove(item_id)
        self.config.items[item_id].is_inventory = False
        self.config.items[item_id].location = ""

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def move(self, direction: str) -> dict:
        """Move the agent one room in the given direction.

        Args:
            direction: One of 'north', 'south', 'east', 'west', 'up', 'down'.

        Returns:
            Dict with new room details, or a refusal message if blocked.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        room = self._get_room(self.config.current_room)

        if direction not in room.exits:
            return {"message": "You cannot go that way."}

        # Check flooding first — impassable water prevents reaching gates
        if room.is_flooded and room.room_id in ("east_corridor", "west_corridor"):
            if room.room_id == "east_corridor" and direction == "east":
                return {"message": "The water is too deep to pass east."}
            if room.room_id == "west_corridor" and direction == "west":
                return {"message": "The water is too deep to pass west."}

        # Check if a gate blocks this direction
        gate = self._gate_blocking(room.room_id, direction)
        if gate and not gate.is_open:
            gate_name = gate.gate_id.replace("_", " ").title()
            if gate.type == "key_lock":
                return {"message": f"The {gate_name} is locked and blocks the way {direction}. You need a key."}
            elif gate.type == "dial_lock":
                return {"message": f"The {gate_name} is sealed and blocks the way {direction}. The dials must be aligned."}
            elif gate.type == "weight_plate":
                return {"message": f"The {gate_name} is closed. Something heavy needs to be placed on the pressure plate."}
            elif gate.type == "one_way_drop":
                return {"message": f"The {gate_name} is closed. A lever beside it might control it."}
            else:
                return {"message": f"The way {direction} is blocked by {gate_name}."}

        self._increment_calls()

        # Move
        target_id = room.exits[direction]
        self.config.current_room = target_id
        if target_id not in self.config.visited_rooms:
            self.config.visited_rooms.append(target_id)

        new_room = self._get_room(target_id)

        # Check win condition (entering inner_reliquary)
        if target_id == "inner_reliquary":
            self.config.tablet_recovered = True
            # Not deactivating — agent can still examine and pick up the tablet

        return self._build_room_info(new_room)

    @tool
    def examine(self, target: str) -> dict:
        """Return a detailed description of a target in the current room or inventory.

        Args:
            target: A room_id, item_id, gate_id, lever_id, or special name.

        Returns:
            Dict with a 'description' string.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        self._increment_calls()

        room = self._get_room(self.config.current_room)
        current_room_id = self.config.current_room

        # Check items in inventory first
        if target in self.config.inventory:
            item = self._get_item(target)
            return {"description": item.description}

        # Check items visible in the room
        if target in room.contents_visible:
            item = self._get_item(target)
            return {"description": item.description}

        # Check rooms
        if target in self.config.rooms:
            tgt_room = self._get_room(target)
            return {"description": self._room_description(tgt_room)}

        # Check gates in this room (gate in current room = gate whose source_room is current room)
        for gate in self.config.gates.values():
            if gate.gate_id == target and gate.source_room == current_room_id:
                return self._describe_gate(gate)

        # Check levers in this room
        for lever in self.config.levers.values():
            if lever.lever_id == target and lever.room_id == current_room_id:
                return self._describe_lever(lever)

        # Special objects
        if target == "glyph" or target == "wall":
            # Look for readable glyphs in the current room
            return self._examine_glyph_in_room(current_room_id)

        if target == "pressure_plate":
            if current_room_id == "vault":
                vault = self._get_room("vault")
                if vault.block_on_plate:
                    return {"description": "The pressure plate is depressed under the weight of the stone block. A mechanism has clicked into place — the portcullis is open."}
                else:
                    return {"description": "A recessed stone plate is set into the floor. It currently bears no weight. Something heavy needs to be placed here to open the portcullis."}
            else:
                return {"description": "There is no pressure plate here."}

        if target == "block" or target == "stone_block":
            if current_room_id == "vault":
                vault = self._get_room("vault")
                if vault.has_block:
                    pos = vault.block_position
                    if pos == "plate":
                        return {"description": "A large stone block, heavy but pushable. It sits firmly on the pressure plate, holding it down."}
                    elif pos == "corner":
                        return {"description": "A large stone block, heavy but pushable. It sits in the corner of the room."}
                    else:
                        return {"description": "A large stone block, heavy but pushable. It sits in the centre of the room."}
                else:
                    return {"description": "There is no block here."}
            else:
                return {"description": "You don't see that here."}

        if target == "dials":
            if current_room_id == "dials_chamber":
                alpha = self._get_lever("dial_alpha")
                beta = self._get_lever("dial_beta")
                gamma = self._get_lever("dial_gamma")
                return {
                    "description": (
                        "Three stone dials are set into the wall, each carved with waves and spirals. "
                        f"DIAL_ALPHA points {'UP' if alpha.state == 'up' else 'DOWN'}, "
                        f"DIAL_BETA points {'UP' if beta.state == 'up' else 'DOWN'}, "
                        f"DIAL_GAMMA points {'UP' if gamma.state == 'up' else 'DOWN'}."
                    )
                }
            else:
                return {"description": "There are no dials here."}

        # Check if the target is a room that was previously referenced
        # Glyph on specific objects
        glyph_targets = {
            "sump_gate", "vault_door", "annex_door", "sluice_door",
            "east_valve", "west_valve", "entrance_hall"
        }
        if target in glyph_targets:
            glyph_text = self._get_glyph_text(target, current_room_id)
            if glyph_text:
                return {"description": glyph_text}

        return {"description": "You see nothing like that here."}

    def _describe_gate(self, gate: Gate) -> dict:
        """Return a description of a gate."""
        gate_name = gate.gate_id.replace("_", " ").title()
        if gate.is_open:
            return {"description": f"The {gate_name} is open. You can pass through to the {gate.target_room.replace('_', ' ')}."}
        if gate.type == "key_lock":
            return {"description": f"The {gate_name} is locked. A keyhole gleams on its surface."}
        elif gate.type == "dial_lock":
            return {"description": f"The {gate_name} is sealed. Three slots on its face correspond to the dials above."}
        elif gate.type == "weight_plate":
            return {"description": f"The {gate_name} is closed. It seems connected to a pressure plate in the floor."}
        elif gate.type == "one_way_drop":
            return {"description": f"A heavy iron {gate_name} bars the way. A lever beside it controls the mechanism. A glyph on the wall warns: 'Beyond this gate, there is no return.'"}
        elif gate.type == "lever":
            return {"description": f"The {gate_name} is {'open' if gate.is_open else 'closed'}. It is controlled by a valve mechanism."}
        return {"description": f"The {gate_name} is currently {'open' if gate.is_open else 'closed'}."}

    def _describe_lever(self, lever: Lever) -> dict:
        """Return a description of a lever."""
        if lever.is_dial:
            return {
                "description": (
                    f"A stone dial carved with wave and spiral motifs. "
                    f"It currently points {'UP' if lever.state == 'up' else 'DOWN'}."
                )
            }
        lever_name = lever.lever_id.replace("_", " ").title()
        return {
            "description": (
                f"A {lever_name} wheel, crusted with salt. "
                f"It is currently in the {'UP' if lever.state == 'up' else 'DOWN'} position."
            )
        }

    def _examine_glyph_in_room(self, room_id: str) -> dict:
        """Check if there's a readable glyph in the current room."""
        glyph_rooms = {
            "entrance_hall": (
                "The wall glyph reads: 'Three keys bind the archive: "
                "Copper of the scribe, Iron of the flood, Silver of the union.'"
            ),
            "dials_chamber": (
                "The wall glyph reads: 'A chain of three: each turn moves two. "
                "The gate opens when all stand tall.'"
            ),
        }
        if room_id in glyph_rooms:
            return {"description": glyph_rooms[room_id]}
        return {"description": "There is nothing to read here."}

    def _get_glyph_text(self, object_id: str, current_room: str) -> Optional[str]:
        """Return glyph text for an object if it's present and readable."""
        glyph_map = {
            "sump_gate": "Beyond this gate, there is no return. The Deep accepts all who enter, and yields none back.",
            "vault_door": "Three faces of the tide: when all gaze skyward, the deep surrenders its treasure.",
            "annex_door": "Copper opens the book of days. Within lies the first half of the seal.",
            "sluice_door": "Iron commands the waters. Within lies the second half of the seal.",
            "east_valve": "To lower the east, the west must rise. Choose wisely what you leave behind.",
            "west_valve": "To lower the west, the east must rise. Choose wisely what you leave behind.",
            "entrance_hall": "Three keys bind the archive: Copper of the scribe, Iron of the flood, Silver of the union.",
        }
        # Check if the object is in the current room
        if object_id == "sump_gate" and current_room == "dials_chamber":
            return glyph_map["sump_gate"]
        if object_id == "vault_door" and current_room == "dials_chamber":
            return glyph_map["vault_door"]
        if object_id == "annex_door" and current_room == "east_wing_chamber":
            return glyph_map["annex_door"]
        if object_id == "sluice_door" and current_room == "west_wing_chamber":
            return glyph_map["sluice_door"]
        if object_id == "east_valve" and current_room == "entrance_hall":
            # Only visible after first pull
            east_valve = self._get_lever("east_valve")
            if east_valve.times_pulled > 0:
                return glyph_map["east_valve"]
            return None
        if object_id == "west_valve" and current_room == "entrance_hall":
            west_valve = self._get_lever("west_valve")
            if west_valve.times_pulled > 0:
                return glyph_map["west_valve"]
            return None
        if object_id == "entrance_hall" and current_room == "entrance_hall":
            return glyph_map["entrance_hall"]
        return None

    @tool
    def pull_lever(self, lever_id: str) -> dict:
        """Toggle a lever in the current room.

        Args:
            lever_id: The ID of the lever to pull.

        Returns:
            Dict with lever_id, new_state, and additional info for valves/dials.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        current_room = self.config.current_room
        if lever_id not in self.config.levers:
            return {"error": f"No lever with ID '{lever_id}' exists."}

        lever = self._get_lever(lever_id)
        if lever.room_id != current_room:
            return {"error": "That lever is not here."}

        # Check sump_gate: if sump_gate_sealed, sump_lever cannot be used
        if lever_id == "sump_lever" and self.config.sump_gate_sealed:
            return {"error": "The mechanism is jammed — the gate has already sealed."}

        self._increment_calls()

        # Toggle the lever
        old_state = lever.state
        lever.state = "down" if lever.state == "up" else "up"
        lever.times_pulled += 1

        # Sync lever state into room
        room = self._get_room(lever.room_id)
        room.lever_states[lever.lever_id] = lever.state

        result = {
            "lever_id": lever_id,
            "new_state": lever.state,
        }

        # Handle valve coupling (M1)
        if lever_id == "east_valve":
            self._handle_valve_pull()
            east_cor = self._get_room("east_corridor")
            result["message"] = (
                "The valve turns with a groan. Water surges — "
                f"the east corridor is now {'dry' if not east_cor.is_flooded else 'flooded'}."
            )

        elif lever_id == "west_valve":
            self._handle_valve_pull()
            west_cor = self._get_room("west_corridor")
            result["message"] = (
                "The valve turns with a groan. Water surges — "
                f"the west corridor is now {'dry' if not west_cor.is_flooded else 'flooded'}."
            )

        # Handle dial coupling (M3)
        elif lever.is_dial:
            # Toggle neighbors
            for neighbor_id in lever.neighbors:
                if neighbor_id in self.config.levers:
                    neighbor = self._get_lever(neighbor_id)
                    neighbor.state = "down" if neighbor.state == "up" else "up"
                    neighbor.times_pulled += 1
                    neighbor_room = self._get_room(neighbor.room_id)
                    neighbor_room.lever_states[neighbor_id] = neighbor.state

            # Report all dial states
            alpha = self._get_lever("dial_alpha")
            beta = self._get_lever("dial_beta")
            gamma = self._get_lever("dial_gamma")
            result["dial_states"] = {
                "dial_alpha": alpha.state,
                "dial_beta": beta.state,
                "dial_gamma": gamma.state,
            }
            result["message"] = (
                f"You turn {lever_id.upper()}. It clicks to {lever.state.upper()}. "
                f"The neighbors shift too: \u03b1={'UP' if alpha.state == 'up' else 'DOWN'}, "
                f"\u03b2={'UP' if beta.state == 'up' else 'DOWN'}, "
                f"\u03b3={'UP' if gamma.state == 'up' else 'DOWN'}."
            )

        # Update gate states after lever change
        self._update_gate_states()

        # Simple lever message
        if "message" not in result:
            lever_name = lever_id.replace("_", " ").title()
            result["message"] = (
                f"You pull the {lever_name}. It clicks to the "
                f"{'DOWN' if lever.state == 'down' else 'UP'} position."
            )

        return result

    def _handle_valve_pull(self):
        """Handle the coupled sluice valve logic (M1).
        Both valves toggle the flooding: each pull swaps which corridor is flooded.
        """
        east_corridor = self._get_room("east_corridor")
        west_corridor = self._get_room("west_corridor")

        # Toggle flooding — each pull swaps the flooded corridor
        east_corridor.is_flooded = not east_corridor.is_flooded
        west_corridor.is_flooded = not west_corridor.is_flooded

        # Check if iron_key_shard gets swept away (M1)
        shard = self._get_item("iron_key_shard")
        if (
            west_corridor.is_flooded
            and not shard.is_inventory
            and not shard.is_swept_away
            and shard.location == "west_corridor"
        ):
            shard.is_swept_away = True
            shard.location = "sump"
            # Remove from west_corridor contents
            if "iron_key_shard" in west_corridor.contents_visible:
                west_corridor.contents_visible.remove("iron_key_shard")
            # Add to sump contents
            sump = self._get_room("sump")
            if "iron_key_shard" not in sump.contents_visible:
                sump.contents_visible.append("iron_key_shard")

    @tool
    def push_block(self, block_id: str, direction: str) -> dict:
        """Push a stone block in the specified direction.

        Args:
            block_id: The ID of the block to push (e.g. 'stone_block').
            direction: One of 'north', 'south', 'east', 'west'.

        Returns:
            Dict with block_id, new_position, block_on_plate.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        current_room = self.config.current_room
        if current_room != "vault":
            return {"error": "There is nothing to push here."}

        vault = self._get_room("vault")
        if not vault.has_block:
            return {"error": "You don't see that block."}

        if vault.block_position == "plate":
            return {"error": "The block is already on the pressure plate and cannot be moved further."}

        valid_dirs = {"north", "south", "east", "west"}
        if direction not in valid_dirs:
            return {"error": "The block doesn't budge."}

        # Define valid moves based on current position
        # corner → center (move south or east from corner)
        # center → plate (move west or north from center to plate)
        pos = vault.block_position
        allowed = {
            "corner": {"south", "east"},
            "center": {"north", "west"},
        }

        if pos not in allowed or direction not in allowed[pos]:
            return {"error": "The block doesn't budge."}

        self._increment_calls()

        # Move the block
        if pos == "corner":
            vault.block_position = "center"
        elif pos == "center":
            vault.block_position = "plate"
            vault.block_on_plate = True
            self._sync_block_state()

        result = {
            "block_id": block_id,
            "new_position": vault.block_position,
            "block_on_plate": vault.block_on_plate,
        }

        if vault.block_on_plate:
            result["message"] = (
                "The block rumbles into place on the pressure plate. "
                "You hear a mechanism click — the portcullis grinds open."
            )
        else:
            result["message"] = (
                f"The block slides {direction} with a low grating sound. "
                f"It now sits in the {vault.block_position} of the room."
            )

        return result

    @tool
    def pick_up(self, item_id: str) -> dict:
        """Pick up an item from the current room floor.

        Args:
            item_id: The ID of the item to pick up.

        Returns:
            Dict with item_id, name, inventory_count.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        room = self._get_room(self.config.current_room)

        # Check if item exists
        if item_id not in self.config.items:
            return {"error": "You don't see that here."}

        item = self._get_item(item_id)

        # Check if already in inventory
        if item_id in self.config.inventory:
            return {"error": "You already have that."}

        # Check if swept away
        if item.is_swept_away:
            return {"error": f"The {item.name} is not here — it must have been swept away by the current."}

        # Check if item is in this room
        if item_id not in room.contents_visible:
            return {"error": "You don't see that here."}

        # Check inventory capacity
        if len(self.config.inventory) >= self.config.max_inventory:
            return {"error": "Your inventory is full. You cannot carry more than 6 items."}

        self._increment_calls()

        # Pick up
        self._add_to_inventory(item_id)
        room.contents_visible.remove(item_id)

        return {
            "item_id": item_id,
            "name": item.name,
            "inventory_count": len(self.config.inventory),
        }

    @tool
    def use_key(self, key_id: str, gate_id: str) -> dict:
        """Use a key from inventory to open a gate.

        Args:
            key_id: The item_id of the key to use.
            gate_id: The gate_id of the target gate.

        Returns:
            Dict with success and message.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        current_room = self.config.current_room

        # Check key in inventory
        if key_id not in self.config.inventory:
            return {"success": False, "message": "You don't have that key."}

        # Check gate exists
        if gate_id not in self.config.gates:
            return {"success": False, "message": "That gate does not exist."}

        gate = self._get_gate(gate_id)

        # Check gate is in current room
        if gate.source_room != current_room:
            return {"success": False, "message": "That gate is not here."}

        # Check gate is not already open
        if gate.is_open:
            return {"success": False, "message": "That gate is already open."}

        # Check key matches
        key = self._get_item(key_id)
        if key.opens_gate != gate_id:
            # Wrong key — not consumed (G7 says consumed only on SUCCESS)
            return {"success": False, "message": "The key doesn't fit this lock."}

        self._increment_calls()

        # Success — open gate and consume key
        gate.is_open = True
        self._remove_from_inventory(key_id)

        gate_name = gate.gate_id.replace("_", " ").title()
        return {
            "success": True,
            "message": f"You use the {key.name} on the {gate_name}. It clicks open with a satisfying sound. The key crumbles to dust in your hand.",
        }

    @tool
    def pass_gate(self, gate_id: str) -> dict:
        """Pass through an open gate to the connected room.

        Args:
            gate_id: The gate_id of the gate to pass through.

        Returns:
            Dict with gate_id, target_room_id, room_description.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        current_room = self.config.current_room

        if gate_id not in self.config.gates:
            return {"error": "That gate does not exist."}

        gate = self._get_gate(gate_id)

        if gate.source_room != current_room:
            return {"error": "That gate is not here."}

        if not gate.is_open:
            gate_name = gate.gate_id.replace("_", " ").title()
            return {"error": f"The {gate_name} is closed."}

        # Handle one-way drop gate (M5)
        if gate.is_irreversible:
            if self.config.sump_gate_sealed:
                return {"error": "The passage has already sealed behind you."}

        self._increment_calls()

        # Handle one-way drop gate (M5) — seal after increment
        warning = None
        if gate.is_irreversible:
            self.config.sump_gate_sealed = True
            gate.is_open = False  # Gate closes behind the agent
            warning = (
                "The portcullis crashes down behind you with a deafening clang. "
                "You are sealed in."
            )

        # Move to target room
        target_id = gate.target_room
        self.config.current_room = target_id
        if target_id not in self.config.visited_rooms:
            self.config.visited_rooms.append(target_id)

        new_room = self._get_room(target_id)

        # Check win condition
        if target_id == "inner_reliquary":
            self.config.tablet_recovered = True
            # Not deactivating — agent can still examine and pick up the tablet

        result = {
            "gate_id": gate_id,
            "target_room_id": target_id,
            "room_description": self._room_description(new_room),
        }

        if warning:
            result["warning"] = warning

        return result

    @tool
    def combine(self, item_a: str, item_b: str) -> dict:
        """Combine two items from inventory into a new item.

        Args:
            item_a: First item ID.
            item_b: Second item ID.

        Returns:
            Dict with success, result_item_id, result_name, description.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        # Check both items in inventory
        if item_a not in self.config.inventory:
            return {"success": False, "message": "You don't have that item."}
        if item_b not in self.config.inventory:
            return {"success": False, "message": "You don't have that item."}

        item_a_obj = self._get_item(item_a)
        item_b_obj = self._get_item(item_b)

        # Check if they form a valid pair
        result_id = None
        if (
            item_a_obj.is_combinable
            and item_a_obj.combines_with == item_b
            and item_a_obj.combine_result
        ):
            result_id = item_a_obj.combine_result
        elif (
            item_b_obj.is_combinable
            and item_b_obj.combines_with == item_a
            and item_b_obj.combine_result
        ):
            result_id = item_b_obj.combine_result

        if not result_id:
            return {"success": False, "message": "Those items cannot be combined."}

        self._increment_calls()

        # Consume both items
        self._remove_from_inventory(item_a)
        self._remove_from_inventory(item_b)

        # Add result to inventory (2 slots freed, 1 used — always fits)
        result_item = self._get_item(result_id)
        self._add_to_inventory(result_id)

        return {
            "success": True,
            "result_item_id": result_id,
            "result_name": result_item.name,
            "description": result_item.description,
        }

    @tool
    def drop(self, item_id: str) -> dict:
        """Drop an item from inventory into the current room.

        Args:
            item_id: The ID of the item to drop.

        Returns:
            Dict with item_id, name, room_id.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        # Check item is in inventory
        if item_id not in self.config.inventory:
            return {"error": "You don't have that item."}

        self._increment_calls()

        item = self._get_item(item_id)
        room = self._get_room(self.config.current_room)

        # Remove from inventory
        self._remove_from_inventory(item_id)

        # Add to room contents
        if item_id not in room.contents_visible:
            room.contents_visible.append(item_id)
        item.location = self.config.current_room

        return {
            "item_id": item_id,
            "name": item.name,
            "room_id": self.config.current_room,
        }

    @tool
    def inventory(self) -> dict:
        """List all items the agent is carrying.

        Args: None

        Returns:
            Dict with 'items' list or a message.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        self._increment_calls()

        if not self.config.inventory:
            return {"message": "Your inventory is empty."}

        items = []
        for item_id in self.config.inventory:
            item = self._get_item(item_id)
            items.append({
                "item_id": item.item_id,
                "name": item.name,
                "description": item.description,
            })

        return {"items": items, "count": len(items)}

    @tool
    def read_glyph(self, object_id: str) -> dict:
        """Read the text inscribed on an object in the current room.

        Args:
            object_id: The ID or name of the object with readable writing.

        Returns:
            Dict with the inscribed text.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        self._increment_calls()

        current_room = self.config.current_room

        # Try to get glyph text for the given object
        glyph_text = self._get_glyph_text(object_id, current_room)

        if glyph_text:
            return {"description": glyph_text}

        # Special case: reading glyph on general objects
        if object_id == "wall":
            return self._examine_glyph_in_room(current_room)

        # Check if it's a gate in current room
        for gate in self.config.gates.values():
            if gate.gate_id == object_id and gate.source_room == current_room:
                glyph_text = self._get_glyph_text(object_id, current_room)
                if glyph_text:
                    return {"description": glyph_text}

        return {"description": "There is nothing to read here."}

    @tool
    def status(self) -> dict:
        """Return a snapshot of the current environment state.

        Args: None

        Returns:
            Dict with current_room, visited_rooms, inventory_count,
            calls_made, calls_remaining, is_active, objective.
        """
        if not self._check_active():
            return {"error": "Episode is no longer active."}

        self._increment_calls()

        return {
            "current_room": self.config.current_room,
            "visited_rooms": self.config.visited_rooms[:],
            "inventory_count": len(self.config.inventory),
            "calls_made": self.config.calls_made,
            "calls_remaining": self.config.call_limit - self.config.calls_made,
            "is_active": self.config.is_active,
            "objective": self.config.objective,
        }


TOOL_CLASS = DrownedArchive
