#!/usr/bin/env python3
"""Verify the standalone FaxIt pack and, optionally, resolve paths against the game workspace."""

import argparse
import csv
import re
from pathlib import Path

import yaml


TASK = "/Script/KAPI.KAPIDeliveryTask"
DEPENDENCY = "/Game/FactoryGame/AvailabilityDependencies/BP_SchematicPurchasedDependency.BP_SchematicPurchasedDependency_C"
TASK_DEPENDENCY = "/Script/KPrivateCodeLib.KPCLDeliveryTaskCompletedDependency"
POINT_REWARD = "/KPrivateCodeLib/Rewards/BP_DeliveryKModsPointReward.BP_DeliveryKModsPointReward_C"
UNLOCK_REWARD = "/KPrivateCodeLib/Rewards/BP_DeliveryUnlockReward.BP_DeliveryUnlockReward_C"
RECIPE_UNLOCK = "/Game/FactoryGame/Unlocks/BP_UnlockRecipe.BP_UnlockRecipe_C"
SHOP_UNLOCKS = {
    f"/KPrivateCodeLib/Unlocks/{name}.{name}_C"
    for name in ("BP_FaxitCapaUnlock", "BP_FaxitSpeedUnlock", "BP_DeliverQueueSlot", "BP_DeliverPoolSlotUnlock")
}
COUPON = "/KLib/Assets/Parts/Coupon/Desc_KModsCoupon.Desc_KModsCoupon_C"
MASKS = {1: (0, -1), 2: (-1, 0), 4: (1, 0), 8: (0, 1),
         16: (-1, -1), 32: (1, -1), 64: (-1, 1), 128: (1, 1)}
TABS = ("FaxIt", "Alien", "Upgrade Shop", "Tier 3 to 4", "Tier 5 to 6", "Tier 7 to 8", "Tier 9")
CONTRACTS = {"Data Cable Contract", "Kerr Crystal Contract", "Photonic Processor Contract"}
REPEATS = {"Network Supply", "Loop Research", "Sphere Research", *(f"{title} Supply" for title in TABS[3:])}
GATES = {
    "Schematic_3-1": 3, "Schematic_3-4": 3, "Schematic_4-1": 4, "Schematic_5-1": 5, "Schematic_5-2": 6,
    "Schematic_7-1": 7, "Schematic_7-1-1": 7, "Schematic_7-4-1": 7, "Schematic_7-5": 7,
    "Schematic_8-2": 8, "Schematic_8-4": 8, "Schematic_9-1": 9, "Schematic_9-2": 9, "Schematic_9-4": 9,
    "Research_Quartz_1_1": 3, "Research_Alien_ActiveSAM": 3, "Research_Alien_SAMFluctuator": 6,
}
MACHINES = {"Build_ConstructorMk1": 1, "Build_AssemblerMk1": 2, "Build_ManufacturerMk1": 6}
VANILLA_PARTS_BY_TIER = {
    0: ("Cement", "IronIngot", "IronPlate", "IronPlateReinforced", "Wire"),
    2: ("CopperSheet", "ModularFrame", "Rotor"),
    3: ("QuartzCrystal", "SAMIngot", "SpaceElevatorPart_2", "SteelPipe", "SteelPlate"),
    4: ("Motor", "SpaceElevatorPart_3", "Stator", "SteelPlateReinforced"),
    5: ("CircuitBoard", "Plastic", "Rubber"),
    6: ("CircuitBoardHighSpeed", "Computer", "CrystalOscillator", "HighSpeedConnector", "ModularFrameHeavy",
        "SAMFluctuator", "SpaceElevatorPart_4"),
    7: ("AluminumCasing", "AluminumPlate", "ComputerSuper", "ModularFrameLightweight"),
    8: ("CoolingSystem", "ModularFrameFused", "MotorLightweight"),
    9: ("FicsiteMesh", "QuantumOscillator", "SingularityCell", "SpaceElevatorPart_12", "TemporalProcessor", "TimeCrystal"),
}
VANILLA_TIERS = {f"Desc_{part}_C": tier for tier, parts in VANILLA_PARTS_BY_TIER.items() for part in parts}
PATH = re.compile(r"/(?:Game|Script|KDataForge|KAPI|KLib|KPrivateCodeLib|KUI)/[\w/+-]+\.[\w+-]+")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_pack(directory):
    documents = {}
    for path in sorted(directory.rglob("*.yml")):
        for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            require(isinstance(document, dict), f"{path}: expected a document")
            kind = "pack" if path.name == "pack.yml" else document.get("type")
            documents.setdefault(kind, []).append(document)
    return documents


def operations(entry):
    rows = entry["properties"]
    values = {row["path"]: row["value"] for row in rows}
    require(len(values) == len(rows) and all(row.get("op", "set") == "set" for row in rows),
            "Expected unique set operations")
    return values


def name(text):
    require(all(text.get(key) for key in ("ns", "key", "source")), f"Missing localized text: {text}")
    return text["source"]


def generated(identity, asset=False):
    folder = "GenAssets" if asset else "Gen"
    return f"/KDataForge/{folder}/FaxitReborn.Gen_FaxitReborn_{identity}"


def entry_list(documents, kind, key):
    return [entry for document in documents[kind] for entry in document[key]]


def pack_enabled(manifest, installed):
    conditions = manifest["conditions"]
    require(manifest.get("conditionBehavior", "AND") == "AND" and "conditionBehaivor" not in manifest,
            "Expected AND pack conditions")
    for item in conditions:
        require(set(item) <= {"hasMod", "ifNotMatch"} and isinstance(item["hasMod"], list), "Unexpected pack condition")
    return manifest["enabled"] and all(
        all(mod in installed for mod in row["hasMod"]) != row.get("ifNotMatch", False) for row in conditions
    )


def references(value):
    if isinstance(value, str) and value.startswith("/"):
        require(PATH.fullmatch(value), f"Invalid object path: {value}")
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from references(child)
    elif isinstance(value, list):
        for child in value:
            yield from references(child)


def verify_paths(paths, workspace):
    catalog = workspace / "AI/UserDefinitions/RAG/Game/Data/Catalog"
    local_vanilla = set()
    source_tiers = {}
    for table in sorted(catalog.glob("*.csv")):
        if not table.name.startswith(("items", "schematics", "recipes", "buildables")):
            continue
        data = table.read_text(encoding="utf-8-sig")
        local_vanilla.update(PATH.findall(data))
        if table.name.startswith("schematics"):
            with table.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    source_tiers[row["class"].removesuffix("_C")] = int(row["tier"])
    ini_catalog = workspace / "AI/UserDefinitions/RAG/Game/Engine/Catalog"
    for table in sorted(ini_catalog.glob("ini-settings-*.csv")):
        local_vanilla.update(PATH.findall(table.read_text(encoding="utf-8-sig")))
    for gate, tier in GATES.items():
        if gate.startswith("Schematic_"):
            require(source_tiers[gate] == tier, f"Vanilla milestone tier changed for {gate}")
    for ref in sorted(paths):
        package, _, export = ref.rpartition(".")
        mount, _, suffix = package[1:].partition("/")
        if mount == "KDataForge" and suffix.startswith(("Gen/", "GenAssets/")):
            continue
        if mount == "Script":
            short = export.removeprefix("FG") if suffix == "FactoryGame" else export
            sources = [workspace / "Mods/GameFeatures" / suffix / "Source", workspace / "Source" / suffix]
            exists = any(next(source.rglob(f"{export}.h"), None) or next(source.rglob(f"{short}.h"), None)
                         for source in sources if source.is_dir())
        else:
            require(export.removesuffix("_C") == package.rsplit("/", 1)[-1], f"Wrong export in {ref}")
            content = (workspace / "Content" if mount == "Game" else
                       workspace / "Mods/GameFeatures" / mount / "Content")
            exists = (content / f"{suffix}.uasset").is_file() or ref in local_vanilla
        require(exists, f"No local evidence for {ref}")


def verify_pack(documents, workspace=None):
    require(set(documents) == {"pack", "category", "cdo", "dataasset", "curve", "recipe", "schematic"},
            "Unexpected or legacy DataForge document")
    manifest, = documents["pack"]
    installed = {"KAPI", "KLib", "KPrivateCodeLib", "KDataForge"}
    require(pack_enabled(manifest, installed) and not pack_enabled(manifest, installed | {"SatisfactoryPlus"}),
            "Pack gate failed")
    require(all(not pack_enabled(manifest, installed - {mod}) for mod in installed), "Missing required plugin gate")
    categories = entry_list(documents, "category", "categories")
    category_names = {generated(entry["id"]): name(entry["name"]) for entry in categories}
    require(tuple(category_names.values()) == TABS and all(row["categoryType"] == "delivery" for row in categories),
            "Expected seven Delivery categories in their authored order")
    curves = entry_list(documents, "curve", "curves")
    curve_values = {generated(row["id"], True): row["keys"] for row in curves}
    recipes = entry_list(documents, "recipe", "recipes")
    part_recipes = {generated(row["id"]): operations(row) for row in recipes if "id" in row}
    building_recipes = {row["class"]: operations(row)["mIngredients"] for row in recipes if "class" in row}
    require(len(part_recipes) == 9 and len(building_recipes) == 30, "Expected 9 part and 30 building recipes")
    patches = {}
    for row in entry_list(documents, "cdo", "patches"):
        patch = patches.setdefault(row["target"], {})
        values = operations(row)
        require(patch.keys().isdisjoint(values), f"Duplicate patch for {row['target']}")
        patch.update(values)
    coupon_defaults = next(value for path, value in patches.items() if "BP_KModsCouponSubsystem." in path)
    require(coupon_defaults == {"mCouponStartPrice": 1000, "mCouponPriceFactor": 0, "mFirstGroupCouponPrice": 0,
                               "mMinimumCouponPrice": 1000}, "Coupon price is not flat at 1,000 points")
    byte_defaults = next(value for path, value in patches.items() if "BP_KPCLFaxitSubsystem." in path)
    require(byte_defaults == {"mBaseByteLimit": 200, "mByteLimit": 200}, "Start must allow 200 bytes per network")
    nexus_defaults = next(value for path, value in patches.items() if "Build_CS_Core." in path)
    require(nexus_defaults == {"bProtectStockOnByteLimitReduction": True}, "Saved Nexus stock protection must be enabled")
    require(all("mFaxitBytes" not in patch for patch in patches.values()), "Blade sizes must come from KLib")
    shop = next(key for key, title in category_names.items() if title == "Upgrade Shop")
    require(patches[shop]["mCostExemptItems"] == [COUPON], "Shop prices must be exempt from world scaling")
    schematics = entry_list(documents, "schematic", "schematics")
    require(len(schematics) == 1 and schematics[0]["class"].endswith("Schematic_3-4_C")
            and schematics[0]["unlocks"][0]["class"].endswith("BP_DeliveryTaskUnlock_C"), "Delivery must start at Tier 3")

    nodes = {}
    cells = {}
    names = set()
    all_unlocks = {}
    byte_upgrades = []
    for entry in entry_list(documents, "dataasset", "assets"):
        asset = generated(entry["id"], True)
        require(entry["class"] == TASK and asset not in nodes, f"Invalid or duplicate task {asset}")
        data = operations(entry)
        title = name(data["mName"])
        name(data["mDescription"])
        require(title not in names and bool(data["mIcon"]), f"Duplicate title or missing icon: {title}")
        names.add(title)
        category = category_names[patches[asset]["mCategory"]]
        coordinate = (data["mCoordinate"]["X"], data["mCoordinate"]["Y"])
        require(coordinate not in cells, f"Overlapping tasks at {coordinate}")
        cells[coordinate] = asset
        dependencies = entry["dependencies"]
        require(dependencies[0]["class"] == DEPENDENCY, f"{title}: missing milestone gate")
        gate = operations(dependencies[0])
        require(gate["mRequireAllSchematicsToBePurchased"] is True, f"{title}: gates must be AND")
        tier = max(GATES[ref.rsplit("/", 1)[-1].split(".")[0]] for ref in gate["mSchematics"])
        cross_parents = []
        for dependency in dependencies[1:]:
            require(dependency["class"] == TASK_DEPENDENCY, f"{title}: unexpected dependency type")
            needed = operations(dependency)
            require(needed["bRequireAllTasksCompleted"] is True and needed["mTasks"], f"{title}: invalid task gates")
            cross_parents.extend(needed["mTasks"])

        cap = data.get("mMaxTasks", 1)
        want_cap = 10 if title in CONTRACTS else -1 if title in REPEATS else 1
        require(cap == want_cap and bool(data.get("bIsEndless")) == (cap != 1), f"{title}: wrong repeat limit")
        if cap != 1:
            require(data["mMaxPoolItems"] == 0 and curve_values[data["mAmountMultiplierCurve"]][0]["value"] == 1,
                    f"{title}: repeat pool changes cost or omits items")
            maximum = curve_values[data["mAbsolutMaxItemAmount"]["RF_SOLID"]][0]["value"]
            costs = []
            for element in data["mPoolElements"]:
                lower = element["mAmountRange"]["LowerBound"]
                upper = element["mAmountRange"]["UpperBound"]
                require(element["bAlwaysRequired"] and element["mRequiredTas"] == -1 and element["mAmountStep"] == 1
                        and lower["Type"] == "Inclusive" and upper["Type"] == "Exclusive"
                        and upper["Value"] == lower["Value"] + 1 and maximum >= lower["Value"],
                        f"{title}: repeat cost must be exact at all completions")
                costs.append({"ItemClass": element["mItem"], "Amount": lower["Value"]})
        else:
            costs = data["mCosts"]
        require(costs and all(row["Amount"] > 0 for row in costs), f"{title}: missing or invalid costs")
        payments = []
        grants = []
        for reward in entry["rewards"]:
            value = operations(reward)
            if reward["class"] == POINT_REWARD:
                require(value["mRequiredCompletion"] == value["mGrowthPerCompletion"] == value["mMaxGrowth"] == 0
                        and value["mBasePoints"] > 0 and value["mBasePoints"] % 1000 == 0, f"{title}: invalid point grant")
                payments.append(value["mBasePoints"] // 1000)
            else:
                require(reward["class"] == UNLOCK_REWARD and value["mRequiredCompletion"] == 1,
                        f"{title}: unexpected reward")
                for unlock in reward["unlocks"]:
                    values = operations(unlock)
                    if unlock["class"] == RECIPE_UNLOCK:
                        grants.extend(values["mRecipes"])
                    else:
                        require(category == "Upgrade Shop" and unlock["class"] in SHOP_UNLOCKS and values["mAmount"] > 0
                                and values.get("mCapacityType", "Network") in {"Network", "ByteLimit"},
                                f"{title}: invalid capacity upgrade")
                        if values.get("mCapacityType") == "ByteLimit":
                            byte_upgrades.append((coordinate[0], title, values["mAmount"], costs[0]["Amount"]))
        if category == "Upgrade Shop":
            require(not payments and len(costs) == 1 and costs[0]["ItemClass"] == COUPON and not grants,
                    f"{title}: shop takes only KMods Coupons and grants only upgrades")
        else:
            require(len(payments) == 1 and all(row["ItemClass"] != COUPON for row in costs), f"{title}: invalid reward")
        for grant in grants:
            require(grant in building_recipes or grant in part_recipes, f"{title}: missing recipe {grant}")
            require(grant not in all_unlocks, f"{title}: duplicate recipe grant {grant}")
            all_unlocks[grant] = asset
        mask = data["mParentTask"]
        require(isinstance(mask, int) and 0 <= mask <= 255, f"{title}: invalid parent mask")
        nodes[asset] = (title, category, coordinate, mask, tier, cap, costs, payments, cross_parents)

    require(set(all_unlocks) == building_recipes.keys() | part_recipes.keys(), "Recipes must all be granted")
    total_bytes = byte_defaults["mBaseByteLimit"]
    byte_steps = []
    for _, title, increment, price in sorted(byte_upgrades):
        total_bytes += increment
        require(title == f"Byte Limit {total_bytes} bytes", f"{title}: Byte Limit label disagrees with grant")
        byte_steps.append((total_bytes, price))
    require(byte_steps == [(400, 1), (700, 2), (1200, 3), (1700, 4), (2500, 5), (3500, 6), (4800, 8), (6500, 10)],
            "Byte Limit steps or coupon prices changed")
    require(len(nodes) == 107 and CONTRACTS | REPEATS <= names, "Wrong task or contract count")
    require(sum(cap * sum(payments) for _, _, _, _, _, cap, _, payments, _ in nodes.values() if cap > 0) == 240,
            "Finite deliveries must award 240 coupons")
    require(sum(costs[0]["Amount"] for _, category, _, _, _, _, costs, _, _ in nodes.values()
                if category == "Upgrade Shop") == 192, "Upgrades must cost 192 coupons")
    scopes = {key: 0 for key in TABS}
    parents = {}
    diagonals = set()
    for asset, (title, category, (x, y), mask, tier, _, _, _, extra) in nodes.items():
        adjacent = []
        for bit, (dx, dy) in MASKS.items():
            if mask & bit:
                point = (x + dx, y + dy)
                require(point in cells and nodes[cells[point]][1] == category, f"{title}: missing adjacent parent")
                adjacent.append(cells[point])
                if dx and dy:
                    square = (min(x, point[0]), min(y, point[1]))
                    require((*square, -dx * dy) not in diagonals, f"{title}: crossing edges")
                    diagonals.add((*square, dx * dy))
        if not adjacent:
            scopes[category] += 1
        parents[asset] = set(adjacent + extra)
        require(all(parent in nodes and nodes[parent][4] <= tier for parent in parents[asset]),
                f"{title}: parent missing or gated later than child")
    require(tuple(scopes.values()) == (1, 1, 7, 1, 1, 1, 1), f"Wrong number of tree roots: {scopes}")

    reachable = set()
    ingredients = {row["mProduct"][0]["ItemClass"]: (key, row) for key, row in part_recipes.items()}

    def item_available(item, known, tier, visiting=frozenset()):
        if item not in ingredients:
            return item == COUPON or VANILLA_TIERS[item.rsplit(".", 1)[-1]] <= tier
        recipe, data = ingredients[item]
        require(item not in visiting, f"Recipe cycle at {item}")
        machine = data["mProducedIn"][0].rsplit("/", 1)[-1].partition(".")[0]
        return MACHINES[machine] <= tier and all_unlocks[recipe] in known and all(
            item_available(row["ItemClass"], known, tier, visiting | {item}) for row in data["mIngredients"]
        )

    while True:
        ready = {
            asset for asset, (_, _, _, _, tier, _, costs, _, _) in nodes.items()
            if asset not in reachable and parents[asset] <= reachable
            and all(item_available(row["ItemClass"], reachable, tier) for row in costs)
        }
        if not ready:
            break
        reachable |= ready
    require(reachable == nodes.keys(), f"Cycle or tier reachability failure: {[nodes[key][0] for key in nodes.keys() - reachable]}")
    for recipe, costs in building_recipes.items():
        owner = all_unlocks[recipe]
        require(all(item_available(row["ItemClass"], reachable, nodes[owner][4]) for row in costs),
                f"Construction recipe has a late ingredient: {recipe}")
    foundation = generated("Task_Reborn_FaxItFoundation", asset=True)
    require(foundation in nodes, "Missing FaxIT foundation contract")
    initial = {"Recipe_CS_Core", "Recipe_CS_Cable", "Recipe_CS_PoleStand"}
    require(all(
        all_unlocks[recipe] == foundation and all(item_available(row["ItemClass"], {foundation}, 3) for row in costs)
        for recipe, costs in building_recipes.items() if recipe.split(".")[0].rsplit("/", 1)[-1] in initial
    ) and initial <= {path.split(".")[0].rsplit("/", 1)[-1] for path in building_recipes},
        "The first network needs later unlocks")
    paths = set(references(documents))
    generated_paths = category_names.keys() | nodes.keys() | curve_values.keys() | part_recipes.keys()
    require(all(ref in generated_paths for ref in paths if ref.startswith("/KDataForge/Gen")),
            "Unknown generated reference")
    if workspace is not None:
        verify_paths(paths, workspace)
    return len(nodes), len(paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[1] / "DataForge")
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args()
    try:
        nodes, paths = verify_pack(load_pack(args.data), args.workspace)
    except (ValueError, KeyError, OSError, TypeError, yaml.YAMLError) as error:
        raise SystemExit(f"FaxIt validation failed: {error}") from error
    path_info = f", {paths} references resolved offline" if args.workspace else ""
    print(f"FaxIt validation passed: {nodes} nodes, 240 earned / 192 spent, 3 ten-completion contracts, 7 endless nodes{path_info}")


if __name__ == "__main__":
    main()
