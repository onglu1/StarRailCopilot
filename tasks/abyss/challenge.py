from module.logger import logger
from tasks.abyss.arena import AbyssArena
from tasks.abyss.assets.assets_abyss_arbitration import ARBITRATION_RETURN
from tasks.abyss.assets.assets_abyss_arena import (
    CHALLENGE_EXIT_SETTINGS, FINAL_OBJECTIVE_STAR, FINAL_RETURN_PAIR, FINAL_RETURN_SINGLE, NODE_RESULT_ACTIONS,
)
from tasks.abyss.assets.assets_abyss_stage import STAGE_ENTRY_FRAME
from tasks.abyss.budget import AbyssBattleTimeout, AbyssBudget, AbyssTimeout
from tasks.abyss.preparation import AbyssPreparation, socket_equipped
from tasks.abyss.ui import click_matched
from tasks.base.assets.assets_base_page import BACK, CLOSE, MAIN_GOTO_GUIDE, MAP_EXIT
from tasks.base.assets.assets_base_popup import POPUP_CANCEL, POPUP_CONFIRM
from tasks.base.page import page_guide, page_main


def handle_challenge_exit(ui, requested):
    """Confirm only a requested exit with the settings icon in the challenge dialog.

    Args:
        ui: Active login or challenge screen.
        requested: Whether this task opened the dialog from the arena.

    Returns:
        bool: True when the challenge exit dialog was recognized.

    Pages:
        in: challenge exit dialog
        out: challenge home, arena or closing dialog
    """
    if ui.match_template_luma(CHALLENGE_EXIT_SETTINGS) and ui.appear(POPUP_CANCEL):
        if requested:
            ui.appear_then_click(POPUP_CONFIRM, interval=2)
        else:
            click_matched(ui, POPUP_CANCEL)
        return True
    return False


def final_result(ui, actions):
    """Identify a final return control, including the two-button result with star objectives.

    Args:
        ui: Current challenge or login screen.
        actions: Possible final actions of this activity.

    Returns:
        ButtonWrapper | None: Recognized final return button, or None.
    """
    for action in actions:
        if ui.appear(action):
            if action != FINAL_RETURN_PAIR or ui.match_template_luma(FINAL_OBJECTIVE_STAR):
                return action
    return None


class AbyssChallenge(AbyssArena):
    BATTLE_SECONDS = 60 * 60
    final_actions = (FINAL_RETURN_SINGLE, FINAL_RETURN_PAIR, ARBITRATION_RETURN)

    def in_world(self):
        """Recognize the ordinary world using its positive chrome.

        Returns:
            bool: True when on page_main with the guide icon visible.
        """
        return (self.ui_page_appear(page_main)
                and self.appear(MAIN_GOTO_GUIDE))

    def settlement(self):
        """Identify the node or final action from the settlement panel and control layout.

        Returns:
            ButtonWrapper | None: Recognized settlement action button, or None.
        """
        action = final_result(self, self.final_actions)
        if action:
            return action
        if self.appear(NODE_RESULT_ACTIONS):
            return NODE_RESULT_ACTIONS
        return None

    def handle_start(self, rows):
        """Only start after verifying all portraits and equipped effects.

        Args:
            rows: Positively recognized team rows.

        Returns:
            bool: True when the stage entry button was clicked.
        """
        if not self.interval_is_reached(STAGE_ENTRY_FRAME, interval=3):
            return False
        for row in rows:
            if not row.portraits(self.device.image):
                return False
            if row.maze_buff and not socket_equipped(self.device.image, row.maze_buff):
                return False
        return self.appear_then_click(STAGE_ENTRY_FRAME, interval=3)

    def run_stage(self, scene, presets, budget):
        """Complete a challenge beginning on prep, arena, combat or settlement.

        Args:
            scene: Activity selected by the weekly task.
            presets: Saved team numbers in node order.
            budget: Remaining weekly time.

        Pages:
            in: team editor, arena, combat or settlement
            out: mode home or world
        """
        scene.start_selected(budget, lambda: scene.intro_appear()
                             or self.is_in_map_exit() or self.is_combat_executing())
        self.run_challenge(scene, budget, presets)

    def run_challenge(self, scene, budget, presets=()):
        """Fight the current stage. An in-progress challenge keeps its teams.

        Args:
            scene: Activity handling its own introductions and return screen.
            budget: Shared deadline across all nodes.
            presets: Empty for a manual run with the player's existing lineup.

        Pages:
            in: editor, arena, combat or settlement
            out: page_main
        """
        logger.hr(f'Abyss challenge ({scene.__class__.__name__})', level=2)
        self.interval_clear([STAGE_ENTRY_FRAME, NODE_RESULT_ACTIONS, *self.final_actions])
        prepared = False
        returning = False
        battle = None
        for _ in self.loop():
            if self.is_combat_executing():
                battle = battle or budget.limited(self.BATTLE_SECONDS)
                self.auto_battle(battle, self.settlement)
                continue
            budget.check()
            if returning and self.in_world():
                return
            if returning and scene.on_home():
                break
            action = self.settlement()
            if action:
                if click_matched(self, action, interval=3):
                    battle = None
                    returning = action in self.final_actions
                continue
            if scene.handle_intro():
                continue
            if self.is_in_map_exit():
                battle = None
                self.approach(scene, budget)
                continue
            if presets:
                rows = scene.team_rows()
                if len(rows) != len(presets):
                    continue
                if not prepared:
                    AbyssPreparation(scene, budget).prepare(presets)
                    prepared = True
                    continue
                self.handle_start(rows)
        if not scene.leave_mode():
            raise AbyssTimeout(f'Timed out leaving {scene.__class__.__name__}')

    def leave_stage(self, scene):
        """Leave an interrupted arena using its exit and the resulting confirmation.

        Args:
            scene: Activity whose editor or arena was interrupted.

        Pages:
            in: arena, intro or settlement
            out: world
        """
        logger.info(f'Leave interrupted stage: {scene.__class__.__name__}')
        self.interval_clear([CLOSE, MAP_EXIT, POPUP_CANCEL, POPUP_CONFIRM, *self.final_actions])
        scene.interval_clear([BACK, CLOSE, POPUP_CANCEL])
        cleanup = AbyssBudget.seconds(50)
        prep = AbyssPreparation(scene, cleanup)
        requested = False
        for _ in cleanup.frames(self, 50):
            if self.in_world():
                return
            if self.is_combat_executing():
                raise AbyssBattleTimeout('Cannot leave the arena during combat')
            if self.ui_page_appear(page_guide):
                return self.ui_ensure(page_main)
            if handle_challenge_exit(self, requested) or scene.handle_leave():
                continue
            if self.appear(STAGE_ENTRY_FRAME) or scene.team_rows() or prep.on_effect_page():
                return prep.leave()
            if scene.on_home() and self.appear_then_click(CLOSE, interval=2):
                continue
            result = self.settlement()
            if result in self.final_actions:
                click_matched(self, result)
                continue
            if scene.handle_intro():
                continue
            if self.is_in_map_exit(interval=2):
                self.device.click(MAP_EXIT)
                requested = True
                continue
