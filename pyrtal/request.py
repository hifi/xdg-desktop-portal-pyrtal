import logging
from typing import Callable

from dbus_fast.service import ServiceInterface, method

logger = logging.getLogger(__name__)


class XdpRequest(ServiceInterface):
    """An ongoing portal request, exported so xdg-desktop-portal can cancel it."""
    interface = "org.freedesktop.impl.portal.Request"

    def __init__(self, path: str, on_close: Callable[[], None]):
        super().__init__(self.interface)
        self.path = path
        self.closed = False
        self._on_close = on_close

    @method()
    def Close(self):
        logger.debug("Close(): path=%s", self.path)
        if self.closed:
            return
        self.closed = True
        self._on_close()
