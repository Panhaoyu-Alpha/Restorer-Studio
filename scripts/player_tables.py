"""Read local ProtocolList and PlayerWire outputs using their CLI file prefix."""

import sys, re
from pathlib import Path

versions = ("26.1", "26.1.1", "26.1.2", "26.2", "26.3", "26.4", "26.4.1")
packets = {}
blocks = {}
play = set(
    "block_update chunk_batch_finished commands cookie_request disconnect entity_event keep_alive level_chunk_with_light login ping player_position player_rotation resource_pack_push start_configuration system_chat accept_teleportation chat_command chunk_batch_received client_tick_end cookie_response move_player_pos_rot player_loaded pong resource_pack transfer respawn use_item_on set_held_slot set_carried_item container_set_content container_set_slot set_player_inventory forget_level_chunk section_blocks_update block_changed_ack".split()
)
for v in versions:
    p = {}
    for state, d, n, i in re.findall(
        r"PKT (\w+) (\w+) (\w+) (\d+)", Path(sys.argv[1] + v).read_text()
    ):
        if state == "PLAY" and n not in play:
            continue
        p.setdefault(state[0] + d[0], {})[n] = int(i)
    packets[v] = p
    blocks[v] = {
        "minecraft:" + k: (int(b), int(i))
        for k, b, i in re.findall(
            r"REG (\w+) (\d+) (\d+)", Path(sys.argv[2] + v).read_text()
        )
        if int(i) > 0 and not k.endswith(("air", "_ore", "bedrock"))
    }
    assert len(blocks[v]) > 100 and len(p) == 6
with open("restorer/packet_ids.py", "w") as f:
    print(
        '"""Vanilla wire identifiers. Regenerate with scripts/player_tables.py."""',
        file=f,
    )
    for obj, key in ((packets, "TABLE"), (blocks, "CUBES")):
        print(key + "={}", file=f)
        for v, p in obj.items():
            old = next(a for a in versions if obj[a] == p)
            print(
                f'{key}["{v}"]=' + (repr(p) if old == v else f'{key}["{old}"]'), file=f
            )
with open("restorer/packet_ids.py","a") as f:
    f.write("""
from .snapshot_ids import PACKETS, BLOCKS, SESSION_UUID
HAS_SESSION = frozenset(SESSION_UUID) | {"26.2","26.3","26.4","26.4.1"}
TABLE.update(PACKETS)
CUBES.update(BLOCKS)
""")
