from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool

# ──────────────────────────────────────────────
# Database Schema — Pydantic v2 Models
# ──────────────────────────────────────────────

class Item(BaseModel):
    """A discrete object the agent can hold, examine, combine, or consume."""
    item_id: str = Field(..., description="Unique ID, e.g. copper_key, iron_key_shard, silver_key")
    name: str = Field(..., description="Display name, e.g. 'Rusted Copper Key'")
    description: str = Field("", description="Text returned by examine(item_id)")
    is_key: bool = Field(False, description="True if usable with use_key")
    opens_gate: Optional[str] = Field(None, description="Gate_id this key unlocks (if is_key)", exclude=True)
    is_consumable: bool = Field(True, description="Keys consumed on use; ledgers/ciphers not")
    is_combinable: bool = Field(False, description="True if participates in combine()")
    combines_with: Optional[str] = Field(None, description="Item_id this can combine with", exclude=True)
    combine_result: Optional[str] = Field(None, description="Item_id produced by combine()", exclude=True)
    is_inventory: bool = Field(False, description="Whether the agent currently holds this")
    location: str = Field(..., description="Current location: room_id or 'inventory'")
    is_swept_away: bool = Field(False, description="True if lost to water current (M1)")


class Gate(BaseModel):
    """A barrier between rooms with a type and open condition."""
    gate_id: str = Field(..., description="Unique ID")
    type: str = Field(..., description="One of: key_lock, lever, weight_plate, one_way_drop, dial_lock")
    is_open: bool = Field(False, description="Whether passable")
    is_irreversible: bool = Field(False, description="True for one_way_drop gates")
    key_required: Optional[str] = Field(None, description="For key_lock: item_id of key needed", exclude=True)
    lever_id_required: Optional[str] = Field(None, description="For lever gates: lever that controls")
    lever_state_required: Optional[str] = Field(None, description="'up' or 'down'")
    dial_state_required: Optional[Dict[str, str]] = Field(None, description="For dial_lock: dial_id -> 'up'", exclude=True)
    source_room: str = Field(..., description="Room the gate connects from")
    target_room: str = Field(..., description="Room the gate connects to")


class Lever(BaseModel):
    """A toggle mechanism in a room."""
    lever_id: str = Field(..., description="Unique ID")
    state: str = Field("up", description="'up' or 'down'")
    room_id: str = Field(..., description="Which room this lever occupies")
    is_dial: bool = Field(False, description="True if a rotating dial (M3)")
    neighbors: List[str] = Field(default=[], description="For dials: list of dial_ids toggled with this one")


class Room(BaseModel):
    """A named location the agent can occupy."""
    room_id: str = Field(..., description="Unique ID")
    name: str = Field(..., description="Human-readable title")
    description: str = Field("", description="Flavor text; may change with state")
    exits: Dict[str, Optional[str]] = Field(default={}, description="direction -> target room_id or None")
    contents_visible: List[str] = Field(default=[], description="Item IDs visible/pickable in this room")
    is_flooded: bool = Field(False, description="If true, some passages impassable; items may be swept")
    has_block: bool = Field(False, description="Whether a pushable block exists here")
    block_on_plate: bool = Field(False, description="Block on pressure plate; controls reliquary_portcullis")
    block_position: str = Field("center", description="One of: center, plate, corner")
    reliquary_portcullis_open: bool = Field(False, description="True iff block_on_plate")


class GameState(BaseModel):
    """Top-level singleton holding win condition, call tracking, global flags."""
    is_active: bool = Field(True, description="False once won or call limit exceeded")
    call_limit: int = Field(250, description="Maximum tool calls before episode loss")
    calls_made: int = Field(0, description="Total tool calls so far")
    objective: str = Field("Recover the Sealing Tablet from the Inner Reliquary",
                           description="Win condition")
    tablet_recovered: bool = Field(False, description="True when pass_gate(inner_reliquary) succeeds")
    sump_gate_sealed: bool = Field(False, description="True after first pass_gate(sump); irreversible")
    visited_rooms: List[str] = Field(default=[], description="Room IDs the agent has entered")


class Player(BaseModel):
    """The retrieval-warden agent state."""
    current_room: str = Field("entrance_hall", description="Agent's current location")
    inventory: List[str] = Field(default=[], description="Item IDs currently held; max 6")


class DrownedArchiveState(BaseModel):
    """Complete environment state — the only state container."""
    game_state: GameState = Field(default_factory=GameState)
    player: Player = Field(default_factory=Player)
    rooms: Dict[str, Room] = Field(default={}, description="All rooms keyed by room_id")
    items: Dict[str, Item] = Field(default={}, description="All items keyed by item_id")
    gates: Dict[str, Gate] = Field(default={}, description="All gates keyed by gate_id")
    levers: Dict[str, Lever] = Field(default={}, description="All levers keyed by lever_id")


DATABASE_SCHEMA = [Item, Gate, Lever, Room, GameState, Player, DrownedArchiveState]

# ──────────────────────────────────────────────
# Environment Class
# ──────────────────────────────────────────────

class DrownedArchive:
    """A flooded subterranean fortress with deterministic lock-and-key dependency DAG.

    The agent must discover hidden coupling mechanics across multiple tool calls
    to reach the Inner Reliquary and recover the Sealing Tablet.
    """

    GATE_DIRECTIONS: Dict[str, str] = {
        "east_passage": "east",
        "west_passage": "west",
        "annex_door": "north",
        "sluice_door": "west",
        "vault_door": "north",
        "reliquary_portcullis": "south",
        "sump_gate": "down",
    }

    LEVER_CONTROLLED_GATES: Dict[str, str] = {
        "sump_lever": "sump_gate",
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = DrownedArchiveState(**config)
        if not self.config.rooms:
            self._build_world(self.config)
        self._restore_secrets(self.config)

    # ── World Builder ──────────────────────────

    def _build_world(self, state: DrownedArchiveState) -> None:
        """Populate the initial world state in the given DrownedArchiveState."""
        self._build_rooms(state)
        self._build_items(state)
        self._build_gates(state)
        self._build_levers(state)
        for gate in state.gates.values():
            self._update_exit_for_gate(gate)
        state.game_state.visited_rooms.append("entrance_hall")

    def _build_rooms(self, s: DrownedArchiveState) -> None:
        s.rooms = {}

        s.rooms["entrance_hall"] = Room(
            room_id="entrance_hall",
            name="Sunken Entrance Hall",
            description=(
                "You stand in a vaulted stone chamber, half-sunken but dry. "
                "Water stains climb the walls. The air smells of moss and old salt. "
                "To the east and west, corridors disappear into shadow. "
                "A passage leads north. Glyphs are carved into the entrance wall."
            ),
            exits={"east": "east_corridor", "west": "west_corridor",
                   "north": "dials_chamber",
                   "south": None, "up": None, "down": None},
            contents_visible=["copper_key"],
            is_flooded=False,
            has_block=False,
            block_on_plate=False,
            block_position="center",
            reliquary_portcullis_open=False,
        )

        s.rooms["east_corridor"] = Room(
            room_id="east_corridor",
            name="East Flooded Corridor",
            description=(
                "A flooded corridor stretches east. The water is murky and deep "
                "— too deep to wade through. A massive valve wheel is set into "
                "the north wall, crusted with salt."
            ),
            exits={"west": "entrance_hall", "east": None,
                   "north": None, "south": None, "up": None, "down": None},
            contents_visible=[],
            is_flooded=True,
            has_block=False,
            block_on_plate=False,
            block_position="center",
            reliquary_portcullis_open=False,
        )

        s.rooms["west_corridor"] = Room(
            room_id="west_corridor",
            name="West Dry Corridor",
            description=(
                "A dry corridor leads west. The floor is littered with debris. "
                "Something glints in the far corner — a metal shard. "
                "The passage ends at a flooded area beyond."
            ),
            exits={"east": "entrance_hall", "west": None,
                   "down": None, "north": None, "south": None, "up": None},
            contents_visible=["iron_key_shard"],
            is_flooded=False,
            has_block=False,
            block_on_plate=False,
            block_position="center",
            reliquary_portcullis_open=False,
        )

        s.rooms["east_wing_chamber"] = Room(
            room_id="east_wing_chamber",
            name="East Archives",
            description=(
                "A dry, dust-filled chamber lined with collapsed shelves. "
                "A wooden door reinforced with copper bands stands on the far wall."
            ),
            exits={"west": "east_corridor",
                   "north": None, "south": None, "east": None, "up": None, "down": None},
            contents_visible=[],
            is_flooded=False,
        )

        s.rooms["annex"] = Room(
            room_id="annex",
            name="The Scriptorium Annex",
            description=(
                "A small scriptorium, its walls covered in faded murals. "
                "A water-stained ledger lies open on a stone desk."
            ),
            exits={"south": "east_wing_chamber",
                   "north": None, "east": None, "west": None, "up": None, "down": None},
            contents_visible=["annex_ledger"],
            is_flooded=False,
        )

        s.rooms["west_wing_chamber"] = Room(
            room_id="west_wing_chamber",
            name="West Reservoir Chamber",
            description=(
                "A damp chamber dominated by a stone reservoir. "
                "An ornate binding ring sits on a pedestal. "
                "A heavy iron door leads further west."
            ),
            exits={"east": "west_corridor",
                   "west": None, "north": None, "south": None, "up": None, "down": None},
            contents_visible=["binding_ring"],
            is_flooded=False,
        )

        s.rooms["sluice_room"] = Room(
            room_id="sluice_room",
            name="Sluice Control Room",
            description=(
                "A circular room with a sluice mechanism in the centre. "
                "A stone tablet with geometric carvings rests on a ledge."
            ),
            exits={"east": "west_wing_chamber",
                   "north": None, "south": None, "west": None, "up": None, "down": None},
            contents_visible=["sluice_cipher"],
            is_flooded=False,
        )

        s.rooms["dials_chamber"] = Room(
            room_id="dials_chamber",
            name="Chamber of Tides",
            description=(
                "A circular room dominated by a wall of three stone dials, "
                "each carved with wave and spiral motifs. Below them, "
                "a massive stone vault door. The dials currently read: "
                "\u03b1=UP, \u03b2=DOWN, \u03b3=UP."
            ),
            exits={"south": "entrance_hall",
                   "north": None, "east": None, "west": None, "up": None, "down": None},
            contents_visible=[],
            is_flooded=False,
            has_block=False,
        )

        s.rooms["vault"] = Room(
            room_id="vault",
            name="The Sunken Vault",
            description=(
                "A rectangular stone chamber. At the far end, a heavy portcullis "
                "bars the way to the Inner Reliquary. A large stone block sits "
                "in the corner. A recessed pressure plate is set into the floor "
                "before the portcullis."
            ),
            exits={"east": "dials_chamber",
                   "south": None, "north": None, "west": None, "up": None, "down": None},
            contents_visible=[],
            is_flooded=False,
            has_block=True,
            block_on_plate=False,
            block_position="corner",
            reliquary_portcullis_open=False,
        )

        s.rooms["sump"] = Room(
            room_id="sump",
            name="The Deep Sump",
            description=(
                "A deep, dark chamber. Water drips from the ceiling. "
                "The floor is a grate over black water. Debris collects here "
                "— you spot several items that must have washed down from above. "
                "A narrow service ladder climbs the wall, leading up."
            ),
            exits={"up": "vault",
                   "north": None, "south": None, "east": None, "west": None, "down": None},
            contents_visible=[],
            is_flooded=False,
        )

        s.rooms["inner_reliquary"] = Room(
            room_id="inner_reliquary",
            name="Inner Reliquary",
            description=(
                "The Inner Reliquary at last. A pedestal rises from the centre "
                "of the chamber, and upon it rests the Sealing Tablet — "
                "a disc of obsidian carved with the original archive seal. "
                "Recovering it completes your mission."
            ),
            exits={"north": "vault",
                   "south": None, "east": None, "west": None, "up": None, "down": None},
            contents_visible=["sealing_tablet"],
            is_flooded=False,
        )

    def _build_items(self, s: DrownedArchiveState) -> None:
        s.items = {
            "copper_key": Item(
                item_id="copper_key",
                name="Rusted Copper Key",
                description="A rusted copper key, warm to the touch, bearing the symbol of an open book.",
                is_key=True,
                opens_gate="annex_door",
                is_consumable=True,
                is_combinable=False,
                is_inventory=False,
                location="entrance_hall",
                is_swept_away=False,
            ),
            "iron_key_shard": Item(
                item_id="iron_key_shard",
                name="Iron Key Shard",
                description="A broken shard of an iron key. It bears half of a geometric pattern. "
                            "It looks like it could be combined with something.",
                is_key=False,
                is_consumable=False,
                is_combinable=True,
                combines_with="binding_ring",
                combine_result="iron_key",
                is_inventory=False,
                location="west_corridor",
                is_swept_away=False,
            ),
            "binding_ring": Item(
                item_id="binding_ring",
                name="Ornate Binding Ring",
                description="An ornate iron ring, sized to fit around a key shank. "
                            "Arcane symbols run along its surface.",
                is_key=False,
                is_consumable=False,
                is_combinable=True,
                combines_with="iron_key_shard",
                combine_result="iron_key",
                is_inventory=False,
                location="west_wing_chamber",
                is_swept_away=False,
            ),
            "iron_key": Item(
                item_id="iron_key",
                name="Iron Key",
                description="A whole iron key, forged from the shard and ring. "
                            "It pulses with a faint watery light.",
                is_key=True,
                opens_gate="sluice_door",
                is_consumable=True,
                is_combinable=False,
                is_inventory=False,
                location="inventory",
                is_swept_away=False,
            ),
            "annex_ledger": Item(
                item_id="annex_ledger",
                name="Water-Stained Ledger",
                description="A water-stained ledger filled with cryptic symbols and calculations. "
                            "Something seems missing — as if it's only half of a cipher.",
                is_key=False,
                is_consumable=False,
                is_combinable=True,
                combines_with="sluice_cipher",
                combine_result="silver_key",
                is_inventory=False,
                location="annex",
                is_swept_away=False,
            ),
            "sluice_cipher": Item(
                item_id="sluice_cipher",
                name="Stone Sluice Cipher",
                description="A stone tablet with geometric carvings. "
                            "It complements the ledger perfectly.",
                is_key=False,
                is_consumable=False,
                is_combinable=True,
                combines_with="annex_ledger",
                combine_result="silver_key",
                is_inventory=False,
                location="sluice_room",
                is_swept_away=False,
            ),
            "silver_key": Item(
                item_id="silver_key",
                name="Silver Archive Key",
                description="A silver key, inscribed with the seal of the archive. "
                            "It shimmers with a pale light.",
                is_key=True,
                opens_gate="vault_door",
                is_consumable=True,
                is_combinable=False,
                is_inventory=False,
                location="inventory",
                is_swept_away=False,
            ),
            "sealing_tablet": Item(
                item_id="sealing_tablet",
                name="Sealing Tablet",
                description="A disc of obsidian carved with the original archive seal. "
                            "This is the artifact you were sent to recover.",
                is_key=False,
                is_consumable=False,
                is_combinable=False,
                is_inventory=False,
                location="inner_reliquary",
                is_swept_away=False,
            ),
        }

    def _build_gates(self, s: DrownedArchiveState) -> None:
        s.gates = {
            "annex_door": Gate(
                gate_id="annex_door",
                type="key_lock",
                is_open=False,
                key_required="copper_key",
                source_room="east_wing_chamber",
                target_room="annex",
            ),
            "sluice_door": Gate(
                gate_id="sluice_door",
                type="key_lock",
                is_open=False,
                key_required="iron_key",
                source_room="west_wing_chamber",
                target_room="sluice_room",
            ),
            "vault_door": Gate(
                gate_id="vault_door",
                type="key_lock",
                is_open=False,
                key_required="silver_key",
                dial_state_required={"dial_alpha": "up", "dial_beta": "up", "dial_gamma": "up"},
                source_room="dials_chamber",
                target_room="vault",
            ),
            "reliquary_portcullis": Gate(
                gate_id="reliquary_portcullis",
                type="weight_plate",
                is_open=False,
                source_room="vault",
                target_room="inner_reliquary",
            ),
            "sump_gate": Gate(
                gate_id="sump_gate",
                type="one_way_drop",
                is_open=False,
                is_irreversible=True,
                lever_id_required="sump_lever",
                lever_state_required="down",
                source_room="west_corridor",
                target_room="sump",
            ),
            "east_passage": Gate(
                gate_id="east_passage",
                type="lever",
                is_open=False,
                lever_id_required="east_valve",
                lever_state_required="down",
                source_room="east_corridor",
                target_room="east_wing_chamber",
            ),
            "west_passage": Gate(
                gate_id="west_passage",
                type="lever",
                is_open=False,
                lever_id_required="west_valve",
                lever_state_required="down",
                source_room="west_corridor",
                target_room="west_wing_chamber",
            ),
        }

    def _build_levers(self, s: DrownedArchiveState) -> None:
        s.levers = {
            "east_valve": Lever(
                lever_id="east_valve",
                state="up",
                room_id="east_corridor",
                is_dial=False,
                neighbors=[],
            ),
            "west_valve": Lever(
                lever_id="west_valve",
                state="up",
                room_id="west_corridor",
                is_dial=False,
                neighbors=[],
            ),
            "sump_lever": Lever(
                lever_id="sump_lever",
                state="up",
                room_id="west_corridor",
                is_dial=False,
                neighbors=[],
            ),
            "dial_alpha": Lever(
                lever_id="dial_alpha",
                state="up",
                room_id="dials_chamber",
                is_dial=True,
                neighbors=["dial_beta"],
            ),
            "dial_beta": Lever(
                lever_id="dial_beta",
                state="down",
                room_id="dials_chamber",
                is_dial=True,
                neighbors=["dial_alpha", "dial_gamma"],
            ),
            "dial_gamma": Lever(
                lever_id="dial_gamma",
                state="up",
                room_id="dials_chamber",
                is_dial=True,
                neighbors=["dial_beta"],
            ),
        }

    # ── Helpers ────────────────────────────────

    def _current_room(self) -> Room:
        return self.config.rooms[self.config.player.current_room]

    def _inventory_has(self, item_id: str) -> bool:
        return item_id in self.config.player.inventory

    def _add_inventory(self, item_id: str) -> bool:
        if len(self.config.player.inventory) >= 6:
            return False
        self.config.player.inventory.append(item_id)
        self.config.items[item_id].is_inventory = True
        self.config.items[item_id].location = "inventory"
        return True

    def _remove_inventory(self, item_id: str) -> None:
        if item_id in self.config.player.inventory:
            self.config.player.inventory.remove(item_id)
        self.config.items[item_id].is_inventory = False

    def _tick_call(self) -> None:
        self.config.game_state.calls_made += 1
        if self.config.game_state.calls_made >= self.config.game_state.call_limit:
            self.config.game_state.is_active = False

    def _update_exit_for_gate(self, gate: Gate) -> None:
        """Update the room exits based on the gate's open state."""
        src = self.config.rooms.get(gate.source_room)
        if src is None:
            return
        direction = self.GATE_DIRECTIONS.get(gate.gate_id)
        if direction is None:
            return
        if gate.is_open:
            src.exits[direction] = gate.target_room
        else:
            src.exits[direction] = None

    def _refresh_contents(self, room: Room) -> None:
        """Rebuild the visible contents list for a room based on item locations."""
        room.contents_visible = []
        for item in self.config.items.values():
            if item.location == room.room_id and not item.is_inventory:
                room.contents_visible.append(item.item_id)
        room.contents_visible.sort()

    def _sweep_west_corridor(self) -> None:
        """If the west corridor is flooded and iron_key_shard is on floor there, sweep it to sump."""
        shard = self.config.items.get("iron_key_shard")
        if shard is None:
            return
        if shard.is_inventory:
            return
        west = self.config.rooms.get("west_corridor")
        if west and west.is_flooded:
            if shard.location == "west_corridor" and not shard.is_swept_away:
                shard.is_swept_away = True
                shard.location = "sump"
                if "iron_key_shard" in west.contents_visible:
                    west.contents_visible.remove("iron_key_shard")
                sump = self.config.rooms.get("sump")
                if sump and "iron_key_shard" not in sump.contents_visible:
                    sump.contents_visible.append("iron_key_shard")

    # Static secrets used by _restore_secrets to repopulate exclude=True fields
    # after a serialisation/deserialisation round-trip.
    _ITEM_SECRETS: Dict[str, dict] = {
        "copper_key": {"opens_gate": "annex_door"},
        "iron_key": {"opens_gate": "sluice_door"},
        "silver_key": {"opens_gate": "vault_door"},
        "iron_key_shard": {"combines_with": "binding_ring", "combine_result": "iron_key"},
        "binding_ring": {"combines_with": "iron_key_shard", "combine_result": "iron_key"},
        "annex_ledger": {"combines_with": "sluice_cipher", "combine_result": "silver_key"},
        "sluice_cipher": {"combines_with": "annex_ledger", "combine_result": "silver_key"},
    }

    _GATE_SECRETS: Dict[str, dict] = {
        "annex_door": {"key_required": "copper_key"},
        "sluice_door": {"key_required": "iron_key"},
        "vault_door": {"key_required": "silver_key",
                       "dial_state_required": {"dial_alpha": "up", "dial_beta": "up", "dial_gamma": "up"}},
    }

    def _restore_secrets(self, state: DrownedArchiveState) -> None:
        """Repopulate exclude=True fields that were lost during model_dump()."""
        for item_id in sorted(self._ITEM_SECRETS):
            item = state.items.get(item_id)
            if item is not None:
                for attr, val in sorted(self._ITEM_SECRETS[item_id].items()):
                    if getattr(item, attr) is None:
                        setattr(item, attr, val)
        for gate_id in sorted(self._GATE_SECRETS):
            gate = state.gates.get(gate_id)
            if gate is not None:
                for attr, val in sorted(self._GATE_SECRETS[gate_id].items()):
                    if getattr(gate, attr) is None:
                        setattr(gate, attr, val)

    def _find_gate_between(self, src_room: str, tgt_room: str) -> Optional[Gate]:
        """Return the gate from src_room to tgt_room, or None."""
        for gate in self.config.gates.values():
            if gate.source_room == src_room and gate.target_room == tgt_room:
                return gate
        return None

    # ── Tools ──────────────────────────────────

    @tool
    def move(self, direction: str) -> dict:
        """Move the agent one room in the given direction.

        Args:
            direction: One of north, south, east, west, up, down.

        Returns:
            Dictionary with room state if successful, or a refusal message.
        """
        valid_dirs = {"north", "south", "east", "west", "up", "down"}
        if direction not in valid_dirs:
            return {"message": "You cannot go that way."}

        room = self._current_room()
        target_id = room.exits.get(direction)

        if target_id is None:
            # Check if a gate blocks this direction
            gate_blocking = None
            for gate in self.config.gates.values():
                if gate.source_room == room.room_id and not gate.is_open:
                    gd = self.GATE_DIRECTIONS.get(gate.gate_id)
                    if gd == direction:
                        gate_blocking = gate
                        break

            if gate_blocking is not None:
                gate = gate_blocking
                if gate.type == "key_lock":
                    return {"message": f"The way {direction} is blocked by a locked {gate.gate_id.replace('_', ' ')}."}
                elif gate.type == "dial_lock":
                    return {"message": f"The {gate.gate_id.replace('_', ' ')} to the {direction} is sealed with a dial mechanism."}
                elif gate.type == "weight_plate":
                    return {"message": f"A heavy portcullis bars the way {direction}. It looks like it needs a weight on a pressure plate."}
                elif gate.type == "one_way_drop":
                    return {"message": f"A heavy iron portcullis bars the way {direction}."}
                elif gate.type == "lever":
                    return {"message": f"The way {direction} is blocked by a closed passage."}
                return {"message": f"The way {direction} is blocked."}

            if room.is_flooded and direction in ("east", "west", "north", "south"):
                return {"message": "The water is too deep to pass."}

            return {"message": "You cannot go that way."}

        # ── Validation passed, count the call ──
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        # If moving through an open gate, apply one-way seal (M5)
        gate_used = self._find_gate_between(room.room_id, target_id)
        if gate_used and gate_used.is_irreversible:
            if self.config.game_state.sump_gate_sealed:
                return {"message": "The passage has already sealed behind you."}
            self.config.game_state.sump_gate_sealed = True
            gate_used.is_open = False
            self._update_exit_for_gate(gate_used)

        # Move
        self.config.player.current_room = target_id
        if target_id not in self.config.game_state.visited_rooms:
            self.config.game_state.visited_rooms.append(target_id)

        new_room = self._current_room()
        self._refresh_contents(new_room)

        result = {
            "room_id": new_room.room_id,
            "name": new_room.name,
            "description": new_room.description,
            "contents_visible": sorted(new_room.contents_visible),
            "exits": {k: v for k, v in sorted(new_room.exits.items()) if v is not None},
            "is_flooded": new_room.is_flooded,
        }

        if gate_used and gate_used.is_irreversible:
            result["warning"] = "The portcullis crashes down behind you with a deafening clang. You are sealed in."

        return result

    @tool
    def examine(self, target: str) -> dict:
        """Return a detailed textual description of a target in the current room or inventory.

        Args:
            target: ID or name of the object to examine.

        Returns:
            A text string (via dict) of 2-5 sentences describing the target.
        """
        room = self._current_room()

        if target in ("pressure_plate", "plate"):
            if room.room_id == "vault":
                if room.block_on_plate:
                    msg = "The stone block rests on the recessed pressure plate. A click from the portcullis mechanism confirms the plate is engaged."
                else:
                    msg = "A recessed stone plate, empty. It looks like something heavy needs to be placed here."
            else:
                msg = "You see nothing like that here."
            self._tick_call()
            if not self.config.game_state.is_active:
                return {"error": "The episode is no longer active."}
            return {"description": msg}

        if target == "block":
            if room.has_block:
                pos = room.block_position
                if pos == "plate":
                    msg = "A large stone block, resting firmly on the pressure plate. It will not budge."
                else:
                    msg = "A large stone block, heavy but pushable. It sits in the " + pos + " of the room."
            else:
                msg = "There is nothing like that here."
            self._tick_call()
            if not self.config.game_state.is_active:
                return {"error": "The episode is no longer active."}
            return {"description": msg}

        if target == "dials":
            if room.room_id == "dials_chamber":
                alpha = self.config.levers["dial_alpha"].state
                beta = self.config.levers["dial_beta"].state
                gamma = self.config.levers["dial_gamma"].state
                msg = f"Three stone dials are embedded in the wall, each carved with wave and spiral motifs. They currently read: \u03b1={alpha.upper()}, \u03b2={beta.upper()}, \u03b3={gamma.upper()}. Beneath them, a sealed vault door."
            else:
                msg = "You see nothing like that here."
            self._tick_call()
            if not self.config.game_state.is_active:
                return {"error": "The episode is no longer active."}
            return {"description": msg}

        # Check item in inventory
        if target in self.config.items and self._inventory_has(target):
            self._tick_call()
            if not self.config.game_state.is_active:
                return {"error": "The episode is no longer active."}
            return {"description": self.config.items[target].description}

        # Check item in current room
        if target in room.contents_visible:
            self._tick_call()
            if not self.config.game_state.is_active:
                return {"error": "The episode is no longer active."}
            return {"description": self.config.items[target].description}

        # Check item swept away
        if target == "iron_key_shard" and not self._inventory_has("iron_key_shard"):
            item = self.config.items.get("iron_key_shard")
            if item and item.is_swept_away:
                self._tick_call()
                if not self.config.game_state.is_active:
                    return {"error": "The episode is no longer active."}
                return {"description": "The Iron Key Shard is not here — it must have been swept away by the current."}

        # Check gate in current room
        for gate in self.config.gates.values():
            if gate.gate_id == target and gate.source_room == room.room_id:
                if gate.type == "key_lock":
                    state = "unlocked" if gate.is_open else "locked"
                    key_hint = ""
                    if gate.key_required and gate.key_required in self.config.items:
                        key_name = self.config.items[gate.key_required].name
                        key_hint = f" A {key_name.lower()}-shaped keyhole is visible."
                    desc = f"The {gate.gate_id.replace('_', ' ')} is {state}.{key_hint}"
                    if gate.gate_id == "vault_door" and gate.dial_state_required:
                        alpha = self.config.levers["dial_alpha"].state
                        beta = self.config.levers["dial_beta"].state
                        gamma = self.config.levers["dial_gamma"].state
                        desc += f" Three slots on its surface correspond to the dials above (\u03b1={alpha.upper()}, \u03b2={beta.upper()}, \u03b3={gamma.upper()})."
                elif gate.type == "dial_lock":
                    if gate.is_open:
                        desc = f"The {gate.gate_id.replace('_', ' ')} stands open."
                    else:
                        alpha = self.config.levers["dial_alpha"].state
                        beta = self.config.levers["dial_beta"].state
                        gamma = self.config.levers["dial_gamma"].state
                        desc = f"A massive stone vault door. It is sealed. Three slots on its face correspond to the dials above. The dials read: \u03b1={alpha.upper()}, \u03b2={beta.upper()}, \u03b3={gamma.upper()}."
                elif gate.type == "weight_plate":
                    if gate.is_open:
                        desc = f"The {gate.gate_id.replace('_', ' ')} is raised, the way is clear."
                    elif room.block_on_plate:
                        desc = "The portcullis is grinding open as the block holds the plate down."
                    else:
                        desc = "A heavy portcullis blocks the way. It seems connected to a pressure plate in the floor."
                elif gate.type == "one_way_drop":
                    if gate.is_open:
                        desc = "The gate is open. A dark passage descends beyond. A glyph on the wall warns: 'Beyond this gate, there is no return.'"
                    else:
                        lever_state = "up"
                        if gate.lever_id_required and gate.lever_id_required in self.config.levers:
                            lever_state = self.config.levers[gate.lever_id_required].state
                        desc = f"A heavy iron portcullis bars the way. A lever beside it is currently in the {lever_state} position. A glyph on the wall warns: 'Beyond this gate, there is no return.'"
                else:
                    desc = f"The {gate.gate_id.replace('_', ' ')} is {'open' if gate.is_open else 'closed'}."
                self._tick_call()
                if not self.config.game_state.is_active:
                    return {"error": "The episode is no longer active."}
                return {"description": desc}

        # Check lever in current room
        if target in self.config.levers and self.config.levers[target].room_id == room.room_id:
            lever = self.config.levers[target]
            if lever.is_dial:
                desc = f"A stone dial carved with waves and spirals. It is currently set to {lever.state.upper()}."
            else:
                desc = f"A sturdy lever. It is currently in the {lever.state} position."
            self._tick_call()
            if not self.config.game_state.is_active:
                return {"error": "The episode is no longer active."}
            return {"description": desc}

        # Check room
        if target in self.config.rooms:
            self._tick_call()
            if not self.config.game_state.is_active:
                return {"error": "The episode is no longer active."}
            return {"description": self.config.rooms[target].description}

        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}
        return {"description": "You see nothing like that here."}

    @tool
    def pull_lever(self, lever_id: str) -> dict:
        """Toggle a lever in the current room.

        For coupled sluice valves (east_valve/west_valve), also adjusts is_flooded
        in linked rooms and sweeps loose items (M1).
        For dials (dial_alpha/beta/gamma), toggles self and neighbors (Lights-Out, M3).

        Args:
            lever_id: Lever to pull; must be in current room.

        Returns:
            Dictionary with lever_id, new_state, and flavor message.
            For dials, returns new state of ALL dials.
        """
        if lever_id not in self.config.levers:
            return {"message": "That lever does not exist."}

        lever = self.config.levers[lever_id]
        room = self._current_room()

        if lever.room_id != room.room_id:
            return {"message": "That lever is not here."}

        # ── Validation passed, count the call ──
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        # ── Dials (M3) ─────────────────────────
        if lever.is_dial:
            lever.state = "down" if lever.state == "up" else "up"
            for nid in lever.neighbors:
                neighbor = self.config.levers[nid]
                neighbor.state = "down" if neighbor.state == "up" else "up"

            alpha = self.config.levers["dial_alpha"].state
            beta = self.config.levers["dial_beta"].state
            gamma = self.config.levers["dial_gamma"].state

            return {
                "lever_id": lever_id,
                "new_state": lever.state,
                "message": f"You turn {lever_id.upper()}. It clicks to {lever.state.upper()}. "
                           f"The neighbors shift too: \u03b1={alpha.upper()}, \u03b2={beta.upper()}, \u03b3={gamma.upper()}.",
                "dials": {"dial_alpha": alpha, "dial_beta": beta, "dial_gamma": gamma},
            }

        # ── Sluice valves (M1) ─────────────────
        if lever_id == "east_valve":
            new_state = "down" if lever.state == "up" else "up"
            lever.state = new_state

            if new_state == "down":
                self.config.rooms["east_corridor"].is_flooded = False
                self.config.rooms["west_corridor"].is_flooded = True
                east_passage = self.config.gates["east_passage"]
                east_passage.is_open = True
                self._update_exit_for_gate(east_passage)
                west_passage = self.config.gates["west_passage"]
                west_passage.is_open = False
                self._update_exit_for_gate(west_passage)
                self._sweep_west_corridor()
                self.config.rooms["west_corridor"].description = (
                    "A once-dry corridor now flooded. Water pours in from cracks in the walls. "
                    "The floor is submerged and the current is strong."
                )
                self.config.rooms["east_corridor"].description = (
                    "The floodwaters have receded, leaving wet stones and a clear passage east. "
                    "A massive valve wheel is set into the north wall, crusted with salt."
                )
            else:
                self.config.rooms["east_corridor"].is_flooded = True
                self.config.rooms["west_corridor"].is_flooded = False
                east_passage = self.config.gates["east_passage"]
                east_passage.is_open = False
                self._update_exit_for_gate(east_passage)
                west_passage = self.config.gates["west_passage"]
                west_passage.is_open = True
                self._update_exit_for_gate(west_passage)
                self.config.rooms["east_corridor"].description = (
                    "A flooded corridor stretches east. The water is murky and deep "
                    "— too deep to wade through. A massive valve wheel is set into "
                    "the north wall, crusted with salt."
                )
                self.config.rooms["west_corridor"].description = (
                    "A dry corridor leads west. The floor is littered with debris. "
                    "The passage ends at a flooded area beyond."
                )

            self._refresh_contents(self.config.rooms["east_corridor"])
            self._refresh_contents(self.config.rooms["west_corridor"])
            self._refresh_contents(self.config.rooms["sump"])

            return {
                "lever_id": lever_id,
                "new_state": lever.state,
                "message": "The valve turns with a groan. Water surges — you hear the level drop "
                           "in the east wing and rise in the west.",
            }

        elif lever_id == "west_valve":
            new_state = "down" if lever.state == "up" else "up"
            lever.state = new_state

            if new_state == "down":
                self.config.rooms["west_corridor"].is_flooded = False
                self.config.rooms["east_corridor"].is_flooded = True
                west_passage = self.config.gates["west_passage"]
                west_passage.is_open = True
                self._update_exit_for_gate(west_passage)
                east_passage = self.config.gates["east_passage"]
                east_passage.is_open = False
                self._update_exit_for_gate(east_passage)
                self.config.rooms["west_corridor"].description = (
                    "A dry corridor leads west. The floor is littered with debris. "
                    "The passage ends at a flooded area beyond."
                )
                self.config.rooms["east_corridor"].description = (
                    "A flooded corridor stretches east. The water is murky and deep "
                    "— too deep to wade through. A massive valve wheel is set into "
                    "the north wall, crusted with salt."
                )
            else:
                self.config.rooms["west_corridor"].is_flooded = True
                self.config.rooms["east_corridor"].is_flooded = False
                west_passage = self.config.gates["west_passage"]
                west_passage.is_open = False
                self._update_exit_for_gate(west_passage)
                east_passage = self.config.gates["east_passage"]
                east_passage.is_open = True
                self._update_exit_for_gate(east_passage)
                self._sweep_west_corridor()
                self.config.rooms["west_corridor"].description = (
                    "A once-dry corridor now flooded. Water pours in from cracks in the walls. "
                    "The floor is submerged and the current is strong."
                )
                self.config.rooms["east_corridor"].description = (
                    "The floodwaters have receded, leaving wet stones and a clear passage east. "
                    "A massive valve wheel is set into the north wall, crusted with salt."
                )

            self._refresh_contents(self.config.rooms["east_corridor"])
            self._refresh_contents(self.config.rooms["west_corridor"])
            self._refresh_contents(self.config.rooms["sump"])

            return {
                "lever_id": lever_id,
                "new_state": lever.state,
                "message": "The valve turns with a groan. Water surges — you hear the level drop "
                           "in the west wing and rise in the east.",
            }

        # ── Simple lever (including sump_lever) ─
        lever.state = "down" if lever.state == "up" else "up"

        gate_id = self.LEVER_CONTROLLED_GATES.get(lever_id)
        if gate_id:
            gate = self.config.gates[gate_id]
            if lever.state == gate.lever_state_required:
                gate.is_open = True
                self._update_exit_for_gate(gate)
            else:
                gate.is_open = False
                self._update_exit_for_gate(gate)
        else:
            for gate in self.config.gates.values():
                if gate.lever_id_required == lever_id:
                    if lever.state == gate.lever_state_required:
                        gate.is_open = True
                        self._update_exit_for_gate(gate)
                    else:
                        gate.is_open = False
                        self._update_exit_for_gate(gate)

        return {
            "lever_id": lever_id,
            "new_state": lever.state,
            "message": f"You pull the lever. It clicks into the {lever.state} position.",
        }

    @tool
    def push_block(self, block_id: str, direction: str) -> dict:
        """Push a stone block one cell in the given direction.

        Args:
            block_id: Block to push.
            direction: One of north, south, east, west.

        Returns:
            Dictionary with block_id, new_position, block_on_plate.
        """
        room = self._current_room()
        if not room.has_block:
            return {"message": "There is nothing to push here."}

        valid_dirs = {"north", "south", "east", "west"}
        if direction not in valid_dirs:
            return {"message": "The block doesn't budge."}

        if room.room_id != "vault":
            return {"message": "There is nothing to push here."}

        if room.block_on_plate:
            return {"message": "The block is already on the pressure plate and will not budge."}

        # ── Validation passed, count the call ──
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        current_pos = room.block_position

        if current_pos == "corner":
            if direction in ("south", "east"):
                room.block_position = "center"
                return {
                    "block_id": block_id,
                    "new_position": "center",
                    "block_on_plate": False,
                    "message": "The block rumbles across the floor, stopping in the centre of the chamber.",
                }
            return {"message": "The block doesn't budge. It seems to be stuck against the wall."}

        if current_pos == "center":
            if direction in ("south", "east"):
                room.block_position = "plate"
                room.block_on_plate = True
                room.reliquary_portcullis_open = True
                portcullis = self.config.gates["reliquary_portcullis"]
                portcullis.is_open = True
                self._update_exit_for_gate(portcullis)
                return {
                    "block_id": block_id,
                    "new_position": "plate",
                    "block_on_plate": True,
                    "message": "The block rumbles into place on the pressure plate. "
                               "You hear a mechanism click — the portcullis grinds open.",
                }
            return {"message": "The block doesn't budge in that direction."}

        return {"message": "The block doesn't budge."}

    @tool
    def pick_up(self, item_id: str) -> dict:
        """Transfer an item from the room floor to inventory.

        Args:
            item_id: Item to pick up; must be in current room's contents_visible.

        Returns:
            Dictionary with item_id, name, and current inventory count.
        """
        room = self._current_room()

        if self._inventory_has(item_id):
            return {"message": "You already have that."}

        # Special handling for swept iron_key_shard
        if item_id == "iron_key_shard":
            shard = self.config.items.get("iron_key_shard")
            if shard and shard.is_swept_away:
                if room.room_id != "sump":
                    return {"message": "The Iron Key Shard is not here — it must have been swept away by the current."}
                if shard.location == "sump" and not shard.is_inventory:
                    self._tick_call()
                    if not self.config.game_state.is_active:
                        return {"error": "The episode is no longer active."}
                    if not self._add_inventory(item_id):
                        return {"message": "Your inventory is full. You cannot carry more than 6 items."}
                    if "iron_key_shard" in room.contents_visible:
                        room.contents_visible.remove("iron_key_shard")
                    return {
                        "item_id": item_id,
                        "name": shard.name,
                        "inventory_count": len(self.config.player.inventory),
                    }
                return {"message": "You don't see that here."}

        if item_id not in room.contents_visible:
            return {"message": "You don't see that here."}

        # ── Validation passed, count the call ──
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        if not self._add_inventory(item_id):
            return {"message": "Your inventory is full. You cannot carry more than 6 items."}

        room.contents_visible.remove(item_id)
        item = self.config.items[item_id]
        return {
            "item_id": item_id,
            "name": item.name,
            "inventory_count": len(self.config.player.inventory),
        }

    @tool
    def use_key(self, key_id: str, gate_id: str) -> dict:
        """Use a key from inventory on a gate in the current room.

        Args:
            key_id: Key to use (must be in inventory).
            gate_id: Gate to unlock (must be in current room).

        Returns:
            Dictionary with success (bool) and message.
        """
        if not self._inventory_has(key_id):
            return {"success": False, "message": "You don't have that key."}

        if gate_id not in self.config.gates:
            return {"success": False, "message": "That gate does not exist."}

        gate = self.config.gates[gate_id]
        room = self._current_room()

        if gate.source_room != room.room_id:
            return {"success": False, "message": "That gate is not here."}

        if gate.is_open:
            return {"success": False, "message": "That gate is already open."}

        key = self.config.items[key_id]
        if not key.is_key or key.opens_gate != gate_id:
            return {"success": False, "message": "The key doesn't fit this lock."}

        # Special precondition: vault_door requires all dials up
        if gate_id == "vault_door" and gate.dial_state_required is not None:
            all_up = all(
                self.config.levers[dial_id].state == req
                for dial_id, req in gate.dial_state_required.items()
            )
            if not all_up:
                return {
                    "success": False,
                    "message": "The silver key fits but the lock won't turn. Three slots on the door face "
                               "correspond to the dials above — they are not all aligned.",
                }

        # ── Validation passed, count the call ──
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        gate.is_open = True
        self._update_exit_for_gate(gate)

        self._remove_inventory(key_id)
        key.is_inventory = False
        key.location = "used"

        return {
            "success": True,
            "message": f"You insert the {key.name} into the lock and turn it. "
                       f"The {gate.gate_id.replace('_', ' ')} swings open with a groan. "
                       f"The key is consumed in the process.",
        }

    @tool
    def pass_gate(self, gate_id: str) -> dict:
        """Pass through an open gate in the current room to the target room.

        For one-way drop gates (sump_gate), seals the gate irreversibly behind
        the agent (M5).

        Args:
            gate_id: Gate to pass (must be in current room and is_open).

        Returns:
            Dictionary with gate_id, target_room_id, room_description.
        """
        if gate_id not in self.config.gates:
            return {"message": "That gate does not exist."}

        gate = self.config.gates[gate_id]
        room = self._current_room()

        if gate.source_room != room.room_id:
            return {"message": "That gate is not here."}

        if not gate.is_open:
            return {"message": f"The {gate.gate_id.replace('_', ' ')} is closed."}

        if gate.is_irreversible and self.config.game_state.sump_gate_sealed:
            return {"message": "The passage has already sealed behind you."}

        # ── Validation passed, count the call ──
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        # Move to target room
        target_id = gate.target_room
        self.config.player.current_room = target_id

        if target_id not in self.config.game_state.visited_rooms:
            self.config.game_state.visited_rooms.append(target_id)

        new_room = self._current_room()
        self._refresh_contents(new_room)

        result = {
            "gate_id": gate_id,
            "target_room_id": target_id,
            "room_description": new_room.description,
            "contents_visible": sorted(new_room.contents_visible),
        }

        if gate.is_irreversible:
            self.config.game_state.sump_gate_sealed = True
            gate.is_open = False
            self._update_exit_for_gate(gate)
            result["warning"] = "The portcullis crashes down behind you with a deafening clang. You are sealed in."

        if target_id == "inner_reliquary" and not self.config.game_state.tablet_recovered:
            self.config.game_state.tablet_recovered = True
            self.config.game_state.is_active = False
            result["victory"] = True
            result["message"] = (
                "You step into the Inner Reliquary. The Sealing Tablet gleams on its pedestal. "
                "As you take it, the water in the archive begins to still. "
                "Your mission is complete."
            )

        return result

    @tool
    def combine(self, item_a: str, item_b: str) -> dict:
        """Combine two items from inventory into a new item.

        Args:
            item_a: First item (must be in inventory).
            item_b: Second item (must be in inventory).

        Returns:
            Dictionary with success, result_item_id, result_name, description.
        """
        if not self._inventory_has(item_a):
            return {"success": False, "message": "You don't have that item."}
        if not self._inventory_has(item_b):
            return {"success": False, "message": "You don't have that item."}

        item_a_obj = self.config.items[item_a]
        item_b_obj = self.config.items[item_b]

        result_id = None
        if item_a_obj.is_combinable and item_a_obj.combines_with == item_b:
            result_id = item_a_obj.combine_result
        elif item_b_obj.is_combinable and item_b_obj.combines_with == item_a:
            result_id = item_b_obj.combine_result

        if result_id is None:
            return {"success": False, "message": "Those items cannot be combined."}

        # ── Validation passed, count the call ──
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        self._remove_inventory(item_a)
        item_a_obj.is_inventory = False
        item_a_obj.location = "consumed"
        self._remove_inventory(item_b)
        item_b_obj.is_inventory = False
        item_b_obj.location = "consumed"

        result_item = self.config.items[result_id]
        self._add_inventory(result_id)

        return {
            "success": True,
            "result_item_id": result_id,
            "result_name": result_item.name,
            "description": result_item.description,
            "message": f"You combine the {item_a_obj.name} with the {item_b_obj.name}. "
                       f"They merge into a single {result_item.name}.",
        }

    @tool
    def inventory(self) -> dict:
        """Return the agent's current inventory.

        Returns:
            List of item dicts, or a message if empty.
        """
        inv_ids = self.config.player.inventory
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        if not inv_ids:
            return {"inventory": [], "message": "Your inventory is empty."}

        items = []
        for iid in sorted(inv_ids):
            item = self.config.items[iid]
            items.append({
                "item_id": item.item_id,
                "name": item.name,
                "description": item.description,
            })
        return {"inventory": items, "count": len(items)}

    @tool
    def read_glyph(self, object_id: str) -> dict:
        """Read inscribed text on a specified object in the current room.

        Args:
            object_id: Object with readable glyph.

        Returns:
            String of 1-3 sentences of inscribed text.
        """
        room = self._current_room()

        glyphs = {
            "sump_gate": "Beyond this gate, there is no return. The Deep accepts all who enter, and yields none back.",
            "vault_door": "Three faces of the tide: when all gaze skyward, the deep surrenders its treasure.",
            "annex_door": "Copper opens the book of days. Within lies the first half of the seal.",
            "sluice_door": "Iron commands the waters. Within lies the second half of the seal.",
            "east_valve": "To lower the east, the west must rise. Choose wisely what you leave behind.",
            "west_valve": "To lower the west, the east must rise. Choose wisely what you leave behind.",
            "entrance_hall": "Three keys bind the archive: Copper of the scribe, Iron of the flood, Silver of the union.",
            "dials_chamber": "A chain of three: each turn moves two. The gate opens when all stand tall.",
        }

        if object_id == "entrance_hall" and room.room_id == "entrance_hall":
            return {"glyph": glyphs["entrance_hall"]}

        if object_id == "dials_chamber" and room.room_id == "dials_chamber":
            return {"glyph": glyphs["dials_chamber"]}

        for gate in self.config.gates.values():
            if gate.gate_id == object_id and gate.source_room == room.room_id:
                if object_id in glyphs:
                    return {"glyph": glyphs[object_id]}
                return {"glyph": "There is nothing written here."}

        if object_id in self.config.levers and self.config.levers[object_id].room_id == room.room_id:
            if object_id in glyphs:
                return {"glyph": glyphs[object_id]}
            return {"glyph": "There is nothing written here."}

        if object_id == "wall" and room.room_id == "entrance_hall":
            return {"glyph": glyphs["entrance_hall"]}
        if object_id == "wall" and room.room_id == "dials_chamber":
            return {"glyph": glyphs["dials_chamber"]}

        return {"glyph": "There is nothing to read here."}

    @tool
    def status(self) -> dict:
        """Return a snapshot of the environment.

        Returns:
            Dict with current_room, visited_rooms, inventory_count, calls_made/remaining,
            is_active, objective.
        """
        self._tick_call()
        if not self.config.game_state.is_active:
            return {"error": "The episode is no longer active."}

        return {
            "current_room": self.config.player.current_room,
            "visited_rooms": sorted(self.config.game_state.visited_rooms),
            "inventory_count": len(self.config.player.inventory),
            "calls_made": self.config.game_state.calls_made,
            "calls_remaining": self.config.game_state.call_limit - self.config.game_state.calls_made,
            "is_active": self.config.game_state.is_active,
            "objective": self.config.game_state.objective,
        }


TOOL_CLASS = DrownedArchive
