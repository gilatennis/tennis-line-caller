"""Program state machine — replaces boolean flag soup."""

from enum import Enum, auto


class AppState(Enum):
    INIT = auto()
    DISCOVERING = auto()
    STREAMING = auto()
    STOPPED = auto()
    QUIT = auto()
