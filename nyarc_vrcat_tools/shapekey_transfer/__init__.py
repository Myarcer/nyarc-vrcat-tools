# Shape Key Transfer: copy shape keys from one mesh to others with Surface Deform or Robust Transfer.

from ..common import register_classes, unregister_classes
from .ops import CLASSES as OPERATORS
from .ops import register_handlers, unregister_handlers
from .panel import SHAPEKEY_UL_selection_list
from .panel import draw_ui as draw_ui
from .props import cancel_timers

_CLASSES = (*OPERATORS, SHAPEKEY_UL_selection_list)


def register() -> None:
    register_classes(_CLASSES)
    register_handlers()


def unregister() -> None:
    unregister_handlers()
    # A waiting timer would run addon code after the addon is gone.
    cancel_timers()
    unregister_classes(_CLASSES)
