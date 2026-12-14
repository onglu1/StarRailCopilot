"""Recognize an interrupted Treasures Lightward challenge during login."""
from time import monotonic

from module.base.decorator import cached_property
from tasks.abyss.assets.assets_abyss_arena import CHALLENGE_DETAILS
from tasks.abyss.challenge import AbyssChallenge, final_result, handle_challenge_exit
from tasks.abyss.ui import click_matched
from tasks.apocalyptic_shadow.stage import lineup_warning
from tasks.base.assets.assets_base_page import BACK, CLOSE, MAIN_GOTO_GUIDE, MAP_EXIT
from tasks.base.assets.assets_base_popup import POPUP_CANCEL
from tasks.base.ui import UI


class AbyssRecoveryHandler(UI):
    _intro_until = 0
    _exit_until = 0

    @cached_property
    def abyss_scenes(self):
        """Reuse the per-activity click intervals across login frames."""
        from tasks.abyss.abyss import Abyss
        from tasks.abyss.arbitration import AnomalyArbitration

        modes = Abyss.activities
        if self.config.cross_get('Abyss.Abyss.AnomalyArbitration', default=False):
            modes += (AnomalyArbitration,)
        return [mode(self.config, device=self.device) for mode in modes]

    def handle_abyss_resume(self):
        """Handle one login frame before the arena can be mistaken for the world.

        Returns:
            bool: True if login must take a fresh screenshot.

        Pages:
            in: login or interrupted challenge
            out: page_main once recovery completes
        """
        if not self.config.cross_get('Abyss.Scheduler.Enable', default=False):
            return False
        if self.appear(MAIN_GOTO_GUIDE):
            self._intro_until = self._exit_until = 0
            return False

        now = monotonic()
        if handle_challenge_exit(self, now < self._exit_until):
            return True
        if lineup_warning(self):
            # Keep this dialog away from the generic confirm handler during cooldown.
            self._exit_until = 0
            click_matched(self, POPUP_CANCEL)
            return True
        # The exit icon can fade in before View Details.
        if self.is_in_map_exit() and (self.appear(CHALLENGE_DETAILS) or now < self._intro_until):
            if click_matched(self, MAP_EXIT):
                self._exit_until = now + 5
            return True
        button = final_result(self, AbyssChallenge.final_actions)
        if button:
            click_matched(self, button, interval=3)
            return True
        for scene in self.abyss_scenes:
            if scene.intro_appear():
                self._intro_until = now + 10
                scene.handle_intro()
                return True
            if scene.on_home():
                self.appear_then_click(CLOSE, interval=2)
                return True
            if scene.team_rows():
                self.appear_then_click(BACK, interval=2)
                return True
        return False
