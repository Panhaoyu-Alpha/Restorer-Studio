"""Projection data, independent of how a plan is sent to Minecraft."""

import math
import re
from decimal import Decimal
from .nbt import Compound, NBTList, NBTError

CONTAINERS = {
    "chest",
    "trapped_chest",
    "barrel",
    "shulker_box",
    "hopper",
    "furnace",
    "smoker",
    "blast_furnace",
    "dispenser",
    "dropper",
    "brewing_stand",
    "crafter",
}


def inventory_unknown(t):
    return t.get("id", "").split(":")[-1] in CONTAINERS and "Items" not in t


def tile_at(tag, pos):
    result = Compound(tag, x=3, y=3, z=3)
    result.update(zip("xyz", pos))
    return result


def anchors(tag, out, transform):
    if tag.get("id", "").split(":")[-1] not in (
        "painting",
        "item_frame",
        "glow_item_frame",
        "leash_knot",
    ):
        return
    keys = ("TileX", "TileY", "TileZ")
    if all(k in tag for k in keys):
        out.update(zip(keys, transform(tuple(tag[k] for k in keys))))
    if "block_pos" in tag and len(tag["block_pos"]) == 3:
        pos = transform(tag["block_pos"])
        out["block_pos"] = NBTList(pos, 3) if tag.types["block_pos"] == 9 else list(pos)


def shifted(tag, delta):
    result = Compound(tag, Pos=9)
    anchors(tag, result, lambda p: tuple(x + d for x, d in zip(p, delta)))
    result["Pos"] = NBTList([v + d for v, d in zip(tag["Pos"], delta)], 6)
    if "Passengers" in tag:
        result["Passengers"] = NBTList(
            [shifted(t, delta) if "Pos" in t else t for t in tag["Passengers"]], 10
        )
    return result


def entity_at(tag, origin, transform, config):
    result = Compound(tag)
    anchors(tag, result, lambda p: transform(tuple(n + o for n, o in zip(p, origin))))
    if "Pos" in tag:
        pos = tag["Pos"]
        if (
            not isinstance(pos, list)
            or len(pos) != 3
            or not all(isinstance(n, (int, float)) and math.isfinite(n) for n in pos)
        ):
            raise NBTError("实体 Pos 无效")
        # Integer transforms operate on block centers, entities use continuous coordinates.
        point = transform(tuple(n + o - 0.5 for n, o in zip(pos, origin)))
        result["Pos"] = NBTList([n + 0.5 for n in point], 6)
        result.types["Pos"] = 9
    if config.rotation or config.mirror != "none":
        rot = tag.get("Rotation")
        if isinstance(rot, list) and len(rot) == 2:
            yaw, pitch = rot
            if config.mirror == "x":
                yaw = -yaw
            elif config.mirror == "z":
                yaw = 180 - yaw
            result["Rotation"] = NBTList(
                [(yaw + config.rotation + 180) % 360 - 180, pitch], 5
            )
        motion = tag.get("Motion")
        if isinstance(motion, list) and len(motion) == 3:
            x, y, z = motion
            if config.mirror == "x":
                x = -x
            if config.mirror == "z":
                z = -z
            for _ in range(config.rotation // 90):
                x, z = -z, x
            result["Motion"] = NBTList([x, y, z], 6)
        if "Facing" in tag and tag["Facing"] in (2, 3, 4, 5):
            facing = [2, 5, 3, 4].index(tag["Facing"])
            if config.mirror == "x":
                facing = -facing
            if config.mirror == "z":
                facing = 2 - facing
            result["Facing"] = [2, 5, 3, 4][(facing + config.rotation // 90) % 4]
    if "Passengers" in tag:
        result["Passengers"] = NBTList(
            [entity_at(t, origin, transform, config) for t in tag["Passengers"]], 10
        )
    return result


def spawn_data(tag):
    # Do not duplicate a live mob UUID or reuse a nested rider's absolute position.
    result = Compound(tag)
    for k in ("UUID", "UUIDMost", "UUIDLeast", "uuid", "Pos"):
        result.pop(k, None)
    if "Passengers" in result:
        result["Passengers"] = NBTList(
            [spawn_data(t) for t in result["Passengers"]], 10
        )
    return result


def quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def snbt(tag, kind=10):
    if kind == 10:
        return (
            "{"
            + ",".join(
                (k if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", k) else quote(k))
                + ":"
                + snbt(v, tag.types[k])
                for k, v in tag.items()
            )
            + "}"
        )
    if kind == 9:
        return "[" + ",".join(snbt(v, tag.item_type) for v in tag) + "]"
    if kind in (7, 11, 12):
        code, typ = {7: ("B", 1), 11: ("I", 3), 12: ("L", 4)}[kind]
        return "[" + code + ";" + ",".join(snbt(v, typ) for v in tag) + "]"
    if kind == 8:
        return quote(tag)
    return str(tag) + {1: "b", 2: "s", 3: "", 4: "L", 5: "f", 6: "d"}[kind]


def units(cmd):
    return len(cmd.encode("utf-16-le", "surrogatepass")) // 2


def unsafe(cmd):
    return len(cmd.splitlines()) != 1 or any(
        ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF or c in ("§", "\x7f") for c in cmd
    )


def stage(storage, path, tag, kind, limit):
    """Build a compound/list as typed values. Do not split inside quoted SNBT."""
    target = f"/data modify storage {storage} {path}"
    command = f"{target} set value {snbt(tag,kind)}"
    if units(command) <= limit or kind not in (9, 10):
        yield command
    elif kind == 10:
        yield f"{target} set value {{}}"
        for key, value in tag.items():
            yield from stage(
                storage, path + "." + quote(key), value, tag.types[key], limit
            )
    else:
        yield f"{target} set value []"
        for index, value in enumerate(tag):
            append = f"{target} append value {snbt(value,tag.item_type)}"
            if units(append) <= limit or tag.item_type not in (9, 10):
                yield append
            else:
                yield target + " append value " + ("[]" if tag.item_type == 9 else "{}")
                yield from stage(
                    storage, f"{path}[{index}]", value, tag.item_type, limit
                )


def tile_commands(pos, state, tag, mode, limit):
    coords = " ".join(map(str, pos))
    base = f"/setblock {coords} {state.command()}"
    data = Compound(tag)
    for k in ("id", "x", "y", "z"):
        data.pop(k, None)
    full = f"{base}{snbt(data)} {mode}"
    if units(full) <= limit or mode == "keep":
        return [full]
    # Do not split keep: a second command could overwrite a pre-existing chest.
    # Each top-level field is committed as a whole, including a full chest Items list.
    # Separate scratch storage per build location; remove our scratch key on success.
    storage = "lr_studio:buffer"
    path = "v_" + "_".join(map(str, pos)).replace("-", "n")
    cmds = [f"{base} replace"]
    for key, value in data.items():
        kind = data.types[key]
        prefix = f"/data modify block {coords} {quote(key)} set"
        direct = f"{prefix} value {snbt(value,kind)}"
        if units(direct) <= limit:
            cmds.append(direct)
        else:
            cmds.extend(stage(storage, path, value, kind, limit))
            cmds.append(f"{prefix} from storage {storage} {path}")
            cmds.append(f"/data remove storage {storage} {path}")
    # If a scalar is too large, keep one intact command for the function export.
    if any(units(c) > limit for c in cmds):
        return [full]
    return cmds


def summon(tag):
    name = tag.get("id", "")
    if not isinstance(name, str) or not re.fullmatch(
        r"(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+", name
    ):
        raise NBTError("实体缺少有效 id")
    pos = " ".join(format(Decimal(str(n)), "f") for n in tag["Pos"])
    data = spawn_data(tag)
    del data["id"]
    return f"/summon {name} {pos} {snbt(data)}"


def overview(plan):
    slots = sum(
        len(t.get("Items", []))
        for t in plan.tiles.values()
        if isinstance(t.get("Items"), list)
    )
    long = sum(
        units(c) > plan.config.command_limit
        for c in plan.commands
        if c.startswith(("/data ", "/summon ")) or "{" in c
    )
    bad = sum(
        unsafe(c)
        for c in plan.commands
        if c.startswith(("/data ", "/summon ")) or "{" in c
    )
    return dict(
        tiles=len(plan.tiles),
        entities=len(plan.entities),
        slots=slots,
        long=long,
        bad=bad,
        unknown=sum(inventory_unknown(t) for t in plan.tiles.values()),
        containers=sum("Items" in t for t in plan.tiles.values()),
        write_tiles=plan.config.write_tiles,
        write_entities=plan.config.write_entities,
    )


def inspect(plan):
    rows = []
    for p, t in plan.tiles.items():
        items = t.get("Items", [])
        label = (
            " · ".join(
                f"#{item.get('Slot','?')} {item.get('id','?')} × {item.get('count',item.get('Count',1))}"
                for item in items
                if isinstance(item, dict)
            )
            if isinstance(items, list)
            else ""
        )
        if inventory_unknown(t):
            label = (
                "有战利品表，尚未生成物品"
                if "LootTable" in t
                else "未提供 Items，无法确认是否为空"
            )
        elif "Items" in t and not items:
            label = "物品列表为空"
        rows.append(["方块实体", t.get("id", plan.blocks[p].name), p, label, snbt(t)])
    for t in plan.entities:
        rows.append(["实体", t.get("id", "?"), t["Pos"], "", snbt(t)])
    return rows
