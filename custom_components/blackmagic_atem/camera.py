"""Camera control: what is offered per camera, and how values are converted.

The switcher passes camera control to Blackmagic cameras over the SDI return
(or HDMI on ATEM Mini models) and keeps the last value per camera id; it
echoes every value it sends, so entities follow changes from panels and
ATEM Software Control too. Values the switcher has not seen yet are unknown
until someone sets them. Category and parameter numbers follow Blackmagic's
camera control protocol.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from .atem.state import CAMERA_FIXED16, CAMERA_INT8, CAMERA_INT16, CAMERA_INT32, CAMERA_VOID

FIXED = 2048  # fixed-point values are value * 2048


@dataclass(frozen=True)
class CameraValue:
    """One adjustable camera value (one element of a camera control parameter)."""

    key: str
    name: str
    category: int
    parameter: int
    kind: int
    defaults: tuple[int, ...]  # all elements, used for those not known yet
    index: int = 0
    factor: float = 1.0  # shown value = raw * factor (or factor / raw when reciprocal)
    reciprocal: bool = False
    # Aperture value (fixed point) shown as an f-number: f = sqrt(2 ** value).
    fstop: bool = False
    minimum: float = 0.0
    maximum: float = 100.0
    step: float = 1.0
    unit: str | None = None
    icon: str | None = None
    box: bool = False
    enabled: bool = True
    shading: bool = False

    def to_display(self, raw: int) -> float | None:
        """Raw camera value to the value shown in Home Assistant."""
        if self.fstop:
            return round(math.sqrt(2 ** (raw / FIXED)), 1)
        if self.reciprocal:
            return round(self.factor / raw) if raw > 0 else None
        value = raw * self.factor
        return round(value, 2) if self.step < 1 else round(value)

    def to_raw(self, value: float) -> int:
        """Value from Home Assistant to the raw camera value (clamped to the data type)."""
        if self.fstop:
            raw = round(2 * math.log2(max(value, 1.0)) * FIXED)
        elif self.reciprocal:
            raw = round(self.factor / value)
        else:
            raw = round(value / self.factor)
        low, high = {
            CAMERA_INT8: (-128, 127),
            CAMERA_INT16: (-32768, 32767),
            CAMERA_FIXED16: (-32768, 32767),
            CAMERA_INT32: (1, 2**31 - 1),
        }[self.kind]
        return max(low, min(high, raw))


@dataclass(frozen=True)
class CameraAction:
    """A camera command without a value (auto focus, auto iris, ...)."""

    key: str
    name: str
    category: int
    parameter: int
    icon: str | None = None
    shading: bool = False
    kind: int = CAMERA_VOID


PERCENT = 100 / FIXED

CAMERA_VALUES: tuple[CameraValue, ...] = (
    CameraValue(
        # The f-stop the switcher keeps per camera (ATEM Software Control uses it too).
        "iris",
        "Iris",
        0,
        2,
        CAMERA_FIXED16,
        (11776,),
        fstop=True,
        minimum=1.0,
        maximum=32.0,
        step=0.1,
        icon="mdi:camera-iris",
    ),
    CameraValue(
        "focus",
        "Focus",
        0,
        0,
        CAMERA_FIXED16,
        (0,),
        factor=PERCENT,  # 0 = near, 100 = far (infinity); the lens decides the distance
        icon="mdi:image-filter-center-focus",
    ),
    CameraValue(
        "zoom",
        "Zoom",
        0,
        8,
        CAMERA_FIXED16,
        (0,),
        factor=PERCENT,
        unit="%",
        icon="mdi:magnify-plus-outline",
    ),
    CameraValue(
        "gain",
        "Gain",
        1,
        13,
        CAMERA_INT8,
        (0,),
        minimum=-12,
        maximum=36,
        step=2,
        unit="dB",
        icon="mdi:brightness-6",
    ),
    CameraValue(
        "white_balance",
        "White balance",
        1,
        2,
        CAMERA_INT16,
        (5600, 0),
        minimum=2500,
        maximum=10000,
        step=50,
        unit="K",
        icon="mdi:white-balance-sunny",
        box=True,
    ),
    CameraValue(
        "tint",
        "Tint",
        1,
        2,
        CAMERA_INT16,
        (5600, 0),
        index=1,
        minimum=-50,
        maximum=50,
        icon="mdi:palette",
    ),
    CameraValue(
        "shutter",
        "Shutter speed (1/x)",
        1,
        5,
        CAMERA_INT32,
        (20000,),
        factor=1e6,
        reciprocal=True,
        minimum=24,
        maximum=2000,
        icon="mdi:camera-timer",
        box=True,
    ),
    CameraValue(
        # Built-in ND filter, in stops (cameras with an ND wheel: clear, 2, 4, 6).
        # The switchers keep only the first element (the stop), so only that is sent.
        "nd_filter",
        "ND filter",
        1,
        16,
        CAMERA_FIXED16,
        (0,),
        factor=1 / FIXED,
        minimum=0,
        maximum=10,
        step=0.5,
        unit="stops",
        icon="mdi:sunglasses",
    ),
)

CAMERA_ACTIONS: tuple[CameraAction, ...] = (
    CameraAction("auto_focus", "Auto focus", 0, 1, icon="mdi:focus-auto"),
    CameraAction("auto_iris", "Auto iris", 0, 5, icon="mdi:camera-iris"),
    CameraAction("auto_white_balance", "Auto white balance", 1, 3, icon="mdi:white-balance-auto"),
    CameraAction("reset_shading", "Reset shading", 8, 7, icon="mdi:restore", shading=True),
)

# Detail (sharpening): select options and their values.
DETAIL_KEY = "detail"
DETAIL_PARAMETER = (1, 8)
DETAIL_OPTIONS = {"off": 0, "low": 1, "medium": 2, "high": 3}


def _shading() -> tuple[CameraValue, ...]:
    values = []
    for parameter, name, default, low, high in (
        (0, "Lift", 0, -2.0, 2.0),
        (1, "Gamma", 0, -4.0, 4.0),
        (2, "Gain", FIXED, 0.0, 16.0),
        (3, "Offset", 0, -8.0, 8.0),
    ):
        for index, channel in enumerate(("R", "G", "B", "Y")):
            values.append(
                CameraValue(
                    f"{name.lower()}_{channel.lower()}",
                    f"{name} {channel}",
                    8,
                    parameter,
                    CAMERA_FIXED16,
                    (default,) * 4,
                    index=index,
                    factor=1 / FIXED,
                    minimum=low,
                    maximum=high,
                    step=0.01,
                    icon="mdi:tune-vertical",
                    box=True,
                    # Luma (Y) is enabled, the color channels start disabled.
                    enabled=channel == "Y",
                    shading=True,
                )
            )
    values += [
        CameraValue(
            "contrast",
            "Contrast",
            8,
            4,
            CAMERA_FIXED16,
            (FIXED // 2, FIXED),
            index=1,
            factor=PERCENT,
            maximum=200,
            unit="%",
            icon="mdi:contrast-box",
            shading=True,
        ),
        CameraValue(
            "pivot",
            "Contrast pivot",
            8,
            4,
            CAMERA_FIXED16,
            (FIXED // 2, FIXED),
            factor=PERCENT,
            unit="%",
            icon="mdi:contrast-box",
            enabled=False,
            shading=True,
        ),
        CameraValue(
            "luma_mix",
            "Luma mix",
            8,
            5,
            CAMERA_FIXED16,
            (FIXED,),
            factor=PERCENT,
            unit="%",
            icon="mdi:tune",
            enabled=False,
            shading=True,
        ),
        CameraValue(
            "hue",
            "Hue",
            8,
            6,
            CAMERA_FIXED16,
            (0, FIXED),
            factor=180 / FIXED,
            minimum=-180,
            maximum=180,
            unit="°",
            icon="mdi:palette",
            shading=True,
        ),
        CameraValue(
            "saturation",
            "Saturation",
            8,
            6,
            CAMERA_FIXED16,
            (0, FIXED),
            index=1,
            factor=PERCENT,
            maximum=200,
            unit="%",
            icon="mdi:palette",
            shading=True,
        ),
    ]
    return tuple(values)


CAMERA_VALUES += _shading()


def merge_values(
    reported: tuple[int, ...] | None, size: int, given: dict[int, int]
) -> tuple[list[int], list[int]]:
    """All elements of a parameter from what the caller gave plus what the switcher reported.

    Never guesses: returns the elements and the indexes still unknown. A parameter is
    only sent when nothing is unknown, so a camera never jumps to a value nobody chose.
    """
    known = reported or ()
    values: list[int] = []
    missing: list[int] = []
    for index in range(size):
        if index in given:
            values.append(given[index])
        elif index < len(known):
            values.append(known[index])
        else:
            missing.append(index)
    return values, missing
