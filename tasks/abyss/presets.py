"""Read numbered presets even when the player has renamed every team."""
from dataclasses import dataclass

import numpy as np

from module.base.button import ClickButton
from module.base.utils import color_similar, crop, get_color
from module.ui.scroll import Scroll
from tasks.abyss.assets.assets_abyss_editor import (
    PRESET_ACTIVE, PRESET_EMPTY_SEAT, PRESET_MEMBER_1, PRESET_MEMBER_2, PRESET_MEMBER_3, PRESET_MEMBER_4,
    PRESET_ROW, PRESET_ROW_DIM, PRESET_SCROLL,
)
from tasks.abyss.team import region, similarity

MEMBERS = (PRESET_MEMBER_1, PRESET_MEMBER_2, PRESET_MEMBER_3, PRESET_MEMBER_4)
PRESET_MATCH = 0.90


@dataclass(eq=False)
class PresetRow:
    """A visible preset, including empty slots that still occupy a list position."""

    members: tuple
    button: ClickButton
    active: bool
    has_vacancy: bool


def preset_rows(image):
    """Find each visible card and read its four faces and active badge.

    Args:
        image: Current editor screenshot in RGB order.

    Returns:
        list[PresetRow]: Visible preset cards ordered from top to bottom.
    """
    PRESET_ROW.clear_offset()
    PRESET_ROW_DIM.clear_offset()
    anchors = PRESET_ROW.match_multi_template(image)
    anchors.extend(PRESET_ROW_DIM.match_multi_template(image))
    rows = []
    last = None
    for anchor in sorted(anchors, key=lambda b: b.area[1]):
        # Normal and dim templates can both match the same marker.
        y = anchor.area[1]
        if last is not None and y - last < PRESET_ROW.height:
            continue
        last = y
        PRESET_ROW.load_offset(np.subtract(anchor.area[:2], PRESET_ROW.area[:2]))
        seats = [region(member, PRESET_ROW) for member in MEMBERS]
        # A scrolled-out card can still expose its bottom border above the
        # first usable portrait row. Do not number or tap the tab bar.
        if seats[0].area[1] < PRESET_SCROLL.area[1] or seats[0].area[3] > PRESET_SCROLL.area[3]:
            continue
        members = tuple(crop(image, seat.area) for seat in seats)
        badge = region(PRESET_ACTIVE, PRESET_ROW)
        active = color_similar(get_color(image, badge.area), PRESET_ACTIVE.color, threshold=35)
        # Keep an incomplete card in the list so the next preset retains its number.
        strip = region(PRESET_EMPTY_SEAT, PRESET_ROW)
        empty = PRESET_EMPTY_SEAT.match_template_luma(crop(image, strip.area, copy=False), direct_match=True)
        rows.append(PresetRow(members, seats[0], active, empty))
    return rows


def shared_member(first, second):
    """Recognize a common face across two preset cards with different lighting.

    Args:
        first: Member crops from the first preset.
        second: Member crops from the second preset.

    Returns:
        bool: True when any character portrait appears in both presets.
    """
    return any(similarity(a, b) >= PRESET_MATCH for a in first for b in second)


def same_preset(first, second):
    """Verify all four faces when numbering rows across a page boundary.

    Args:
        first: Previously numbered preset row.
        second: Current visible preset row.

    Returns:
        bool: True when all four seats match.
    """
    return all(similarity(a, b) >= PRESET_MATCH
               for a, b in zip(first.members, second.members))


def after_scroll(previous, visible):
    """Assign ordinals only when overlapping rows give one unambiguous offset.

    Args:
        previous: Rows and ordinals from the preceding page.
        visible: Rows on the current page.

    Returns:
        dict[int, PresetRow]: Numbered visible rows, or an empty dict if ambiguous.
    """
    offsets = set()
    for index, row in enumerate(visible):
        for ordinal, old in previous.items():
            if same_preset(row, old):
                offsets.add(ordinal - index)
    if len(offsets) == 1:
        return dict(enumerate(visible, offsets.pop()))
    return {}


class PresetScroll(Scroll):
    """Bound stock scrolling even when the thumb stays visible but cannot move."""

    def __init__(self, budget):
        super().__init__(PRESET_SCROLL, color=(183, 180, 192), name='PresetScroll')
        self.budget = budget
        self.deadline = None

    def set(self, position, main, **kwargs):
        """Stop a stalled drag without changing the framework's scroll timers.

        Args:
            position: Fraction of the track to reach.
            main: Editor displaying the preset drawer.
            **kwargs: Scroll options for the current gesture.

        Returns:
            int: Number of drags performed.
        """
        self.deadline = self.budget.limited(6)
        try:
            return super().set(position, main, **kwargs)
        finally:
            self.deadline = None

    def cal_position(self, main):
        """Check the movement deadline whenever the scroll controller reads a new frame.

        Args:
            main: Editor displaying the preset drawer.

        Returns:
            float: Current normalized scroll position.

        Raises:
            AbyssTimeout: If scrolling stalls or the run budget expires.
        """
        if self.deadline is not None:
            self.deadline.check()
        return super().cal_position(main)
