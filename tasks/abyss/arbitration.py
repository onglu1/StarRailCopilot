"""Anomaly Arbitration records in the Treasures Lightward guide."""
from dataclasses import dataclass
from enum import Enum, auto

import cv2

from module.base.utils import color_similar, crop, get_color, rgb2luma
from module.logger import logger
from module.ocr.ocr import DigitCounter
from tasks.abyss.assets import assets_abyss_arbitration as Board
from tasks.abyss.assets.assets_abyss_prep import PRESET_SELECTED, PRESET_TAB
from tasks.abyss.budget import AbyssTimeout
from tasks.abyss.challenge import AbyssChallenge
from tasks.abyss.preparation import AbyssPreparation, PresetError
from tasks.abyss.team import TeamLayout, region, team_matches
from tasks.abyss.ui import AbyssUI, click_matched
from tasks.base.assets.assets_base_page import BACK, CLOSE
from tasks.base.assets.assets_base_popup import POPUP_CANCEL
from tasks.base.page import page_main


class KnightState(Enum):
    CLEARED = auto()
    READY = auto()
    SKIP = auto()


KING_DIFFICULTY_TOLERANCE = 20
GOAL_MARKER_COVERAGE = 0.6


@dataclass(frozen=True)
class ArbitrationProgress:
    knights: tuple
    king: int

    def display(self):
        """Show the independent Knight and King totals."""
        return f'{sum(self.knights)}/9, {self.king}/3'

    def remaining_knights(self):
        """A recorded star proves a clear. Zero stars require the goal check."""
        return [index for index, score in enumerate(self.knights, 1) if score == 0]


def knight_record(image):
    """Return three star counts only after locating all nine star outlines.

    Args:
        image: Unlocked Anomaly Arbitration detail panel in the Guide.

    Returns:
        tuple[int, int, int] | None: Stars per Knight, or None when unclear.
    """
    Board.KNIGHT_STAR.clear_offset()
    icons = Board.KNIGHT_STAR.match_multi_template(image, similarity=0.79)
    if len(icons) != 9:
        return None
    lit = []
    for icon in sorted(icons, key=lambda button: button.area[0]):
        color = get_color(image, icon.area)
        if color_similar(color, Board.KNIGHT_STAR.color, threshold=22):
            lit.append(True)
        elif color_similar(color, Board.KNIGHT_STAR_EMPTY.color, threshold=16):
            lit.append(False)
        else:
            return None
    rows = [lit[i:i + 3] for i in range(0, 9, 3)]
    if all(row == sorted(row, reverse=True) for row in rows):
        return tuple(sum(row) for row in rows)
    return None


class AnomalyArbitration(AbyssUI):
    home = Board.ARBITRATION_HOME
    intro = Board.ARBITRATION_INTRO
    reward_gift = Board.ARBITRATION_GIFT
    reward_stage_count = 3
    storage = 'AnomalyArbitration'
    cards = (Board.KNIGHT_ONE, Board.KNIGHT_TWO, Board.KNIGHT_THREE)
    regular_editor = TeamLayout(
        Board.KNIGHT_LINEUP, (Board.KNIGHT_LINEUP, Board.KNIGHT_SECOND, Board.KNIGHT_THIRD),
        (Board.KNIGHT_MEMBER_1, Board.KNIGHT_MEMBER_2, Board.KNIGHT_MEMBER_3, Board.KNIGHT_MEMBER_4),
        Board.KNIGHT_FOCUS,
    )

    def run_weekly(self, budget, results):
        """Keep the last confirmed record even if a later attempt or claim times out.

        Args:
            budget: Remaining weekly task time.
            results: Records pending publication in the dashboard.
        """
        logger.hr(self.storage, level=2)
        budget.check()
        progress = self.visit(budget)
        if progress is None:
            return
        results[self.storage] = progress
        try:
            if progress.remaining_knights() or not progress.king:
                self.play_unfinished(budget, results)
            self.claim_rewards(budget)
        finally:
            if self.on_home():
                self.leave_mode()

    def intro_appear(self):
        """Recognize either the Knight or King stage introduction.

        Returns:
            bool: True when any Arbitration intro banner is visible.
        """
        return super().intro_appear() or self.appear(Board.KING_INTRO)

    def handle_intro(self):
        """Dismiss the recognized Knight or King introduction.

        Returns:
            bool: True when an intro overlay was clicked.
        """
        return (super().handle_intro()
                or self.appear_then_click(Board.KING_INTRO, interval=2))

    def handle_leave(self):
        """Leave Arbitration subpanels back toward the board or world.

        Returns:
            bool: True when an Arbitration subpanel or non-exit popup was handled.

        Pages:
            in: Arbitration team selection, effect panel or popup
            out: current panel or its parent
        """
        if self.appear(POPUP_CANCEL):
            click_matched(self, POPUP_CANCEL)
            return True
        if (self.appear(PRESET_SELECTED) or self.appear(PRESET_TAB)
                or self.appear(Board.ARBITRATION_TEAM) or self.appear(Board.KING_QUADRANT)):
            self.handle_back()
            return True
        return False

    def play_unfinished(self, budget, results):
        """Challenge only unfinished Knights; a King preset is independent of them.

        Args:
            budget: Shared deadline for all remaining stages.
            results: Dashboard entries to refresh after each attempt.
        """
        progress = results[self.storage]
        presets = (self.config.AbyssTeam_Team1Preset, self.config.AbyssTeam_Team2Preset,
                   self.config.AbyssTeam_Team3Preset)
        cleared = {index for index, stars in enumerate(progress.knights, 1) if stars}
        for index in progress.remaining_knights():
            preset = presets[index - 1]
            if not preset:
                continue
            for _ in range(self.config.Abyss_MaxRetry):
                budget.check()
                state = self.prepare_knight(index, preset, budget)
                if state is not KnightState.READY:
                    if state is KnightState.CLEARED:
                        cleared.add(index)
                    self.return_to_board(budget)
                    break
                progress = self.fight(budget)
                if progress is None:
                    progress = results[self.storage]
                    break
                results[self.storage] = progress
                if progress.knights[index - 1]:
                    cleared.add(index)
                    break
        if len(cleared) == len(self.cards) and not progress.king and self.config.AbyssTeam_KingPreset:
            if self.prepare_king(self.config.AbyssTeam_KingPreset, budget):
                progress = self.fight(budget)
                if progress:
                    results[self.storage] = progress
            else:
                self.return_to_board(budget)

    def king_normal(self):
        """Both difficulties use the same emblem shape, with different colors.

        Returns:
            bool: True when normal King detail page is displayed.
        """
        return (self.appear(Board.ARBITRATION_TEAM)
                and self.match_template_color(Board.KING_NORMAL, threshold=KING_DIFFICULTY_TOLERANCE))

    def knight_incomplete(self):
        """Require the neutral goal marker, not just a missing completion check.

        Returns:
            bool: True when the selected Knight shows an uncompleted goal marker.
        """
        if not self.appear(Board.ARBITRATION_TEAM) or not self.appear(Board.KNIGHT_CHANGE):
            return False
        area = Board.KNIGHT_CLEARED
        if self.appear(area):
            return False
        marker = rgb2luma(crop(self.device.image, area.area, copy=False))
        contours, _ = cv2.findContours(cv2.inRange(marker, 100, 255), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            _, _, width, height = cv2.boundingRect(contour)
            if min(width / area.width, height / area.height) >= GOAL_MARKER_COVERAGE:
                return True
        return False

    def prepare_knight(self, index, preset, budget):
        """Edit a single unrecorded row and reject changes to the other teams.

        Args:
            index: Knight number, starting at one.
            preset: Saved lineup for this Knight.
            budget: Remaining weekly task time.

        Returns:
            KnightState: Ready to fight, already cleared, or skipped.

        Pages:
            in: board
            out: selected Knight or an unconfirmed editor
        """
        logger.info(f'Prepare Knight {index} with preset {preset}')
        self.interval_clear([self.cards[index - 1], Board.KNIGHT_CHANGE, Board.ARBITRATION_STAGE])
        prep = AbyssPreparation(self, budget)
        for _ in budget.frames(self, 25):
            if self.appear(Board.KNIGHT_CLEARED) and self.appear(Board.ARBITRATION_TEAM):
                return KnightState.CLEARED
            rows = self.team_rows()
            if rows:
                break
            if self.on_home() and self.appear_then_click(self.cards[index - 1], interval=2):
                continue
            if self.knight_incomplete():
                click_matched(self, Board.KNIGHT_CHANGE)
        protected = {row.index: row.portraits(self.device.image) for row in rows if row.index != index}
        prep.focus(index)
        try:
            prep.assign(index, preset, [])
        except PresetError as error:
            logger.warning(str(error))
            return KnightState.SKIP
        for image in budget.frames(self, 24):
            if self.appear(POPUP_CANCEL):
                logger.warning('Unexpected confirmation popup while saving Knight lineup')
                return KnightState.SKIP
            if self.knight_incomplete():
                return KnightState.READY
            rows = self.team_rows()
            if rows:
                for row in rows:
                    saved = protected.get(row.index)
                    if saved and not team_matches(saved, row, image):
                        logger.warning('Preset overlaps another Knight, discarding the edit')
                        return KnightState.SKIP
                self.appear_then_click(Board.ARBITRATION_STAGE, interval=2)

    def return_to_board(self, budget):
        """Leave lineup selection without committing an edit.

        Args:
            budget: Deadline for returning to the board.

        Pages:
            in: Knight, King or team editor
            out: board
        """
        logger.info('Return to Anomaly Arbitration board')
        self.interval_clear([BACK, CLOSE, POPUP_CANCEL])
        for _ in budget.frames(self, 20):
            if self.on_home():
                return
            self.handle_leave()

    def select_king_team(self, preset, budget):
        """Select a King preset without imposing the Knight overlap restriction.

        Args:
            preset: Independent King lineup number.
            budget: Remaining weekly task time.

        Returns:
            bool: True when the King preset is applied and returned to King detail.

        Pages:
            in: normal King
            out: King after closing the preset drawer
        """
        logger.info(f'Select King preset {preset}')
        self.interval_clear([Board.KING_TEAM, BACK])
        prep = AbyssPreparation(self, budget)
        for _ in budget.frames(self, 20):
            if self.appear(POPUP_CANCEL):
                logger.warning('Unexpected confirmation popup while opening King team')
                return False
            if self.appear(PRESET_SELECTED) or self.appear(PRESET_TAB):
                break
            if self.king_normal():
                click_matched(self, region(Board.KING_TEAM, Board.KING_NORMAL))
        try:
            prep.select_preset(preset)
        except PresetError as error:
            logger.warning(str(error))
            return False
        for _ in budget.frames(self, 20):
            if self.appear(POPUP_CANCEL):
                logger.warning('Unexpected confirmation popup while saving King team')
                return False
            if self.king_normal():
                return True
            if self.appear(PRESET_SELECTED) or self.appear(PRESET_TAB):
                self.appear_then_click(BACK, interval=2)

    def prepare_king(self, preset, budget):
        """Choose a King team on normal difficulty and retain the equipped effect.

        Args:
            preset: Saved King lineup, independent of the Knights.
            budget: Remaining weekly task time.

        Returns:
            bool: True when normal King has the requested team and an equipped effect.

        Pages:
            in: board
            out: normal King with team and effect
        """
        logger.info(f'Prepare King with preset {preset}')
        self.interval_clear([Board.KING_CARD, Board.KING_SWITCH])
        for _ in budget.frames(self, 30):
            if self.king_normal():
                break
            if (self.interval_is_reached(Board.KING_SWITCH, interval=2)
                    and self.match_template_color(Board.KING_EXTREME, threshold=KING_DIFFICULTY_TOLERANCE)):
                self.appear_then_click(Board.KING_SWITCH, interval=2)
                continue
            if self.on_home() and self.appear_then_click(Board.KING_CARD, interval=2):
                continue

        if not self.select_king_team(preset, budget):
            return False

        self.interval_clear([Board.KING_QUADRANT_EMPTY, Board.KING_FIRST_PICK, Board.KING_EQUIP])
        chosen = False
        for _ in budget.frames(self, 30):
            if self.king_normal():
                chosen = False
                if self.image_color_count(Board.KING_EFFECT, color=(245, 245, 245), threshold=30, count=500):
                    return True
                self.appear_then_click(Board.KING_QUADRANT_EMPTY, interval=2)
                continue
            if self.appear(Board.KING_QUADRANT) and self.appear(Board.KING_EQUIP):
                if chosen:
                    if click_matched(self, Board.KING_EQUIP):
                        chosen = False
                elif self.appear_then_click(Board.KING_FIRST_PICK, interval=2):
                    chosen = True

    def fight(self, budget):
        """Start the selected challenge and refresh the board after the settlement.

        Args:
            budget: Shared deadline for entry, battle and return.

        Returns:
            ArbitrationProgress | None: Updated board progress, or None if cancelled.

        Pages:
            in: Knight or normal King with confirmed teams
            out: board
        """
        logger.info('Start Anomaly Arbitration fight')
        runner = AbyssChallenge(self.config, device=self.device)
        self.interval_clear(Board.ARBITRATION_STAGE)
        cancelled = False
        for _ in budget.frames(self, 45):
            if self.intro_appear() or self.is_in_map_exit() or runner.is_combat_executing():
                break
            if self.appear(POPUP_CANCEL):
                logger.warning('Unexpected confirmation popup while starting Arbitration fight')
                cancelled = True
                break
            if self.knight_incomplete() or self.king_normal():
                self.appear_then_click(Board.ARBITRATION_STAGE, interval=2)
        if cancelled:
            self.return_to_board(budget)
            return None
        runner.run_challenge(self, budget)
        return self.visit(budget)

    def visit(self, budget):
        """Read individual Knights on the Guide and the King counter on the board.

        Args:
            budget: Time left for navigation and reading both records.

        Returns:
            ArbitrationProgress | None: Recorded Knight and King stars, or None if locked.

        Pages:
            in: page_main
            out: board, or page_main for a locked challenge
        """
        logger.info('Visit Anomaly Arbitration')
        if not self.open_guide():
            raise AbyssTimeout('Treasures Lightward tab unavailable')
        self.interval_clear([Board.ARBITRATION_GO, Board.ARBITRATION_TAB])
        knights = None
        king = DigitCounter(Board.OCR_KING_STARS)
        for image in budget.frames(self, 35):
            if knights is not None and self.on_home() and self.appear(self.reward_gift):
                value, _, total = king.ocr_single_line(image)
                if total == 3 and value <= total:
                    progress = ArbitrationProgress(knights, value)
                    logger.attr(self.storage, progress.display())
                    return progress
                continue
            if self.appear(Board.ARBITRATION_LOCKED) and self.appear(Board.ARBITRATION_TAB):
                logger.info('Anomaly Arbitration is locked')
                break
            if self.appear(Board.ARBITRATION_GO):
                if self.interval_is_reached(Board.ARBITRATION_GO, interval=3):
                    record = knight_record(image)
                    if record is not None:
                        self.device.click(Board.ARBITRATION_GO)
                        self.interval_reset(Board.ARBITRATION_GO, interval=3)
                        knights = record
                continue
            if self.appear_then_click(Board.ARBITRATION_TAB, interval=2):
                continue
        self.ui_ensure(page_main)
        return None
