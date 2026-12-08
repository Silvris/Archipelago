import logging
import math
from typing import Any, TYPE_CHECKING, TextIO

from BaseClasses import Tutorial, ItemClassification, MultiWorld
from Options import OptionError
from worlds.AutoWorld import World, WebWorld
from .boss import bosses
from .color import check_for_known_worlds
from .items import (item_table, item_names, MM11Item, filler_item_weights, robot_master_weapon_table,
                    stage_access_table, extra_item_table, lookup_item_to_id)
from .locations import (MM11Location, mm11_regions, MM11Region, lookup_location_to_id,
                        location_groups)
from .names import (wily_4_boss, charge_buster, block_man_stage, acid_man_stage, impact_man_stage, bounce_man_stage,
                    fuse_man_stage, tundra_man_stage, torch_man_stage, blast_man_stage, gear_medal)
from .options import MM11Options, Consumables
from .rules import set_rules, robot_masters, weapons_to_name
logger = logging.getLogger("Mega Man 11")

if TYPE_CHECKING:
    from .boss import Boss, DamageType

goal_map = {
    "Robot Masters": 1,
    "Weapons": 2,
    "Medals": 4,
}


class MM11WebWorld(WebWorld):
    theme = "partyTime"
    tutorials = [

        Tutorial(
           "Multiworld Setup Guide",
           "A guide to setting up the Mega Man 11 randomizer connected to an Archipelago Multiworld.",
           "English",
           "setup_en.md",
           "setup/en",
           ["Silvris"]
        )
    ]


class MM11World(World):
    """
    While reminiscing on his university days, Dr. Wily remembers a former project of his: the Double Gear System.
    Upon completing it, he captures 8 robots from Dr. Light's Lab and reprograms them. Reluctantly, Dr. Light
    installs the Double Gear into Mega Man to assist him against the rogue robots.
    """

    game = "Mega Man 11"
    options_dataclass = MM11Options
    options: MM11Options
    item_name_to_id = lookup_item_to_id
    location_name_to_id = lookup_location_to_id
    item_name_groups = item_names
    location_name_groups = location_groups
    web = MM11WebWorld()
    rom_name: bytearray
    ut_can_gen_without_yaml: bool = True

    def __init__(self, multiworld: MultiWorld, player: int):
        super().__init__(multiworld, player)
        self.bosses: dict[int, "Boss"] = bosses.copy()
        self.medal_goal: int = 0
        self.wily_3_weapons: dict[int, list[DamageType]] = {}
        self.wily_4_weapons: dict[int, list[DamageType]] = {}

    def generate_early(self) -> None:
        if (not self.options.speed_platforming
            and self.options.starting_robot_master.current_key in ("block_man", "torch_man")):
            if self.options.consumables and self.options.starting_robot_master == "block_man":
                # Only the end of Block Man needs the gear, we can allow it if there are locations in there
                # Torch wants it early though
                return
            robot_master_pool = [1, 2, 3, 4, 5, 7, ]
            if self.options.consumables:
                robot_master_pool.append(0)
            self.options.starting_robot_master.value = self.random.choice(robot_master_pool)
            logger.warning(
                f"Mega Man 11 ({self.player_name}): "
                f"Incompatible starting Robot Master, changing to "
                f"{self.options.starting_robot_master.current_key.replace('_', ' ').title()}")
        if "Medals" in self.options.wily_stage_unlock and not self.options.consumables:
            self.options.wily_stage_unlock.value.remove("Medals")
            if not self.options.wily_stage_unlock:
                raise OptionError(f"Mega Man 11 ({self.player_name}): "
                                  f"Attempted to have only Medals goal without consumables enabled.")
            else:
                logger.warning(f"Mega Man 11 ({self.player_name}): "
                               f"Attempted to have Medals goal without consumables enabled. Removing...")
        regen = getattr(self.multiworld, "re_gen_passthrough", None)
        if regen and self.game in regen:
            slot_data: dict[str, Any] = regen[self.game]
            self.options.wily_stage_unlock.value.clear()
            goal_int = slot_data.get("goal", 0)
            for key, val in goal_map.items():
                if goal_int & val:
                    self.options.wily_stage_unlock.value.add(key)
            self.options.rbm_requirement.value = slot_data.get("rbm_requirement", 8)
            self.options.weapon_requirement.value = slot_data.get("weapon_requirement", 8)
            self.options.wily_3_requirement.value = slot_data.get("wily_3_requirement", 8)
            self.medal_goal = slot_data.get("medal_goal", 0)
            self.wily_3_weapons = {int(key): value for key, value in slot_data["wily_3_weapons"].items()}
            self.wily_4_weapons = {int(key): value for key, value in slot_data["wily_4_weapons"].items()}
            for i, key in enumerate(
                    ["BlockManWeakness", "AcidManWeakness", "ImpactManWeakness", "BounceManWeakness", "FuseManWeakness",
                     "TundraManWeakness", "TorchManWeakness", "BlastManWeakness", "YellowDevilWeakness",
                     "MawverneWeakness", "WilyMachine1Weakness", "WilyMachine2Weakness"]):
                if key in slot_data:
                    self.bosses[i].set_damage({int(key): value for key, value in slot_data[key].items()})
            self.options.consumables.value = Consumables.option_all

    def create_regions(self) -> None:
        menu = MM11Region("Menu", self.player, self.multiworld)
        self.multiworld.regions.append(menu)
        location: MM11Location
        for name, region in mm11_regions.items():
            stage = MM11Region(name, self.player, self.multiworld)
            if not region.parent:
                menu.connect(stage, f"To {name}")
            else:
                old_stage = self.get_region(region.parent)
                old_stage.connect(stage, f"To {name}")
            stage.add_locations({loc: data.location_id for loc, data in region.locations.items()
                                 if (not data.energy or self.options.consumables.value in (Consumables.option_weapon_health, Consumables.option_all))
                                 and (not data.oneup_tank or self.options.consumables.value in (Consumables.option_1up_etank, Consumables.option_all))})
            self.multiworld.regions.append(stage)
        goal_location = self.get_location(wily_4_boss)
        goal_location.place_locked_item(MM11Item("Victory", ItemClassification.progression, None, self.player))
        self.multiworld.completion_condition[self.player] = lambda state: state.has("Victory", self.player)

    def create_item(self, name: str, force_non_progression: bool = False) -> MM11Item:
        item = item_table[name]
        classification = ItemClassification.filler
        if item.progression and not force_non_progression:
            classification = ItemClassification.progression
        if item.skip_balancing:
            classification |= ItemClassification.skip_balancing
        if item.deprio:
            classification |= ItemClassification.deprioritized
        if item.useful:
            classification |= ItemClassification.useful
        return MM11Item(name, classification, item.code, self.player)

    def get_filler_item_name(self) -> str:
        return self.random.choices(list(filler_item_weights.keys()),
                                   weights=list(filler_item_weights.values()))[0]

    def create_items(self) -> None:
        itempool = []
        # grab first robot master
        robot_master = self.item_id_to_name[0x0101 + self.options.starting_robot_master.value]
        self.multiworld.push_precollected(self.create_item(robot_master))
        itempool.extend([self.create_item(name) for name in stage_access_table.keys()
                         if name != robot_master])
        itempool.extend([self.create_item(name) for name in robot_master_weapon_table.keys()])
        itempool.extend([self.create_item(name) for name in extra_item_table.keys()])
        total_checks = 48
        if self.options.consumables in (Consumables.option_1up_etank,
                                        Consumables.option_all):
            total_checks += 21
        if self.options.consumables in (Consumables.option_weapon_health,
                                        Consumables.option_all):
            total_checks += 154
        remaining = total_checks - len(itempool)
        medal_count = min(remaining, self.options.total_medals.value
                                     if "Medals" in self.options.wily_stage_unlock else 0)
        unfilled = remaining - medal_count
        self.medal_goal = math.floor(medal_count * (self.options.medal_requirement.value / 100))
        itempool += [self.create_item(gear_medal) for _ in range(medal_count)]
        itempool.extend([self.create_item(name)
                         for name in self.random.choices(list(filler_item_weights.keys()),
                                                         weights=list(filler_item_weights.values()),
                                                         k=unfilled)])
        self.multiworld.itempool += itempool

    set_rules = set_rules

    def pre_output(self) -> None:
        check_for_known_worlds()

    def write_spoiler(self, spoiler_handle: TextIO) -> None:
        spoiler_handle.write(f"\n\nWeaknesses for {self.player_name}:\n")
        for boss in self.bosses.values():
            spoiler_handle.write(f"{boss.name}: {', '.join(x.name for x in boss.get_weaknesses(include_buster=True))}\n")
        spoiler_handle.write("\n")

    def fill_slot_data(self) -> dict[str, Any]:
        slot_data = self.options.as_dict("energy_link", "starting_robot_master", "speed_platforming",
                                         "consumables", "wily_3_requirement", "rbm_requirement", "weapon_requirement")
        goal_int = 0
        for goal in self.options.wily_stage_unlock:
            goal_int |= goal_map[goal]
        slot_data.update({
            "goal": goal_int,
            "medal_goal": self.medal_goal,
            "wily_3_weapons": self.wily_3_weapons,
            "wily_4_weapons": self.wily_4_weapons,
            "DeathLink": self.options.death_link.value,
        })
        if self.options.strict_weakness or self.options.random_weakness or self.options.plando_weakness:
            slot_data.update({
                "BlockManWeakness": self.bosses[0].damage,
                "AcidManWeakness": self.bosses[1].damage,
                "ImpactManWeakness": self.bosses[2].damage,
                "BounceManWeakness": self.bosses[3].damage,
                "FuseManWeakness": self.bosses[4].damage,
                "TundraManWeakness": self.bosses[5].damage,
                "TorchManWeakness": self.bosses[6].damage,
                "BlastManWeakness": self.bosses[7].damage,
                "YellowDevilWeakness": self.bosses[8].damage,
                "MawverneWeakness": self.bosses[9].damage,
                "WilyMachine1Weakness": self.bosses[10].damage,
                "WilyMachine2Weakness": self.bosses[11].damage,
            })
        return slot_data

    @staticmethod
    def interpret_slot_data(slot_data: dict[str, Any]) -> dict[str, Any]:
        # Let UT trigger regen
        return slot_data
