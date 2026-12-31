import logging
from dbus_fast import Message, Variant
from dbus_fast.service import ServiceInterface, method, dbus_property
from dbus_fast.constants import MessageFlag, MessageType, PropertyAccess

from .request import XdpRequest
from .session import XdpSession
from .virtual_keyboard import VirtualKeyboard

logger = logging.getLogger(__name__)

DEVICE_KEYBOARD = 1

# Backend that shows the permission dialog
ACCESS_BUS_NAME = "org.freedesktop.impl.portal.desktop.gtk"
ACCESS_OBJECT_PATH = "/org/freedesktop/portal/desktop"
ACCESS_INTERFACE = "org.freedesktop.impl.portal.Access"

class RemoteDesktop(ServiceInterface):
    interface = "org.freedesktop.impl.portal.RemoteDesktop"

    def __init__(self, bus, layout: str = "us"):
        super().__init__(self.interface)
        self.bus = bus
        self._layout = layout
        self._vkbd = VirtualKeyboard()
        self._devices = DEVICE_KEYBOARD
        logger.info("Portal created with layout '%s'", layout)

    @dbus_property(access=PropertyAccess.READ)
    def version(self) -> 'u':
        return 1

    @dbus_property(access=PropertyAccess.READ)
    def AvailableDeviceTypes(self) -> 'u':
        return DEVICE_KEYBOARD

    @method()
    def CreateSession(self, handle: 'o', session_handle: 'o', app_id: 's', options: 'a{sv}') -> 'ua{sv}':
        logger.debug("CreateSession(handle=%s, session_handle=%s, app_id=%s, options=%s", handle, session_handle, app_id, options)
        session = XdpSession(self.bus, session_handle, app_id)
        self.bus.export(session_handle, session)
        return [0, {}]

    @method()
    def SelectDevices(self, handle: 'o', session_handle: 'o', app_id: 's', options: 'a{sv}') -> 'ua{sv}':
        logger.debug("SelectDevices(handle=%s, session_handle=%s, app_id=%s, options=%s)", handle, session_handle, app_id, options)
        types_variant = options.get('types')
        requested = types_variant.value if types_variant else DEVICE_KEYBOARD
        self._devices = requested & DEVICE_KEYBOARD
        return [0, {'devices': Variant('u', self._devices)}]

    async def _ask_user(self, handle: str, app_id: str, parent_window: str) -> bool:
        """Ask the user to allow keyboard input. Anything but an explicit allow is a denial."""
        name = app_id or "An unidentified application"
        try:
            reply = await self.bus.call(Message(
                destination=ACCESS_BUS_NAME,
                path=ACCESS_OBJECT_PATH,
                interface=ACCESS_INTERFACE,
                member="AccessDialog",
                signature="osssssa{sv}",
                body=[
                    handle,
                    app_id,
                    parent_window,
                    "Allow keyboard control?",
                    f"{name} wants to type into other windows.",
                    "It will be able to type into whichever window has focus.",
                    {
                        "grant_label": Variant("s", "Allow"),
                        "deny_label": Variant("s", "Deny"),
                    },
                ],
            ))
        except Exception:
            logger.exception("Permission dialog failed, denying keyboard input")
            return False

        if reply is None or reply.message_type != MessageType.METHOD_RETURN:
            logger.error("Permission dialog unavailable (is xdg-desktop-portal-gtk installed?), denying keyboard input: %s",
                         reply.error_name if reply else "no reply")
            return False

        return reply.body[0] == 0

    def _close_dialog(self, handle: str):
        """Close the permission dialog. The backend exports its request at the handle we gave it."""
        self.bus.send(Message(
            destination=ACCESS_BUS_NAME,
            path=handle,
            interface=XdpRequest.interface,
            member="Close",
            flags=MessageFlag.NO_REPLY_EXPECTED,
        ))

    @method()
    async def Start(self, handle: 'o', session_handle: 'o', app_id: 's', parent_window: 's', options: 'a{sv}') -> 'ua{sv}':
        logger.debug("Start(handle=%s, session_handle=%s, app_id=%s, parent_window=%s, options=%s)", handle, session_handle, app_id, parent_window, options)

        # Lets xdg-desktop-portal cancel while the dialog is open, e.g. if the application quits
        request = XdpRequest(handle, lambda: self._close_dialog(handle))
        self.bus.export(handle, request)
        try:
            allowed = await self._ask_user(handle, app_id, parent_window)
        finally:
            self.bus.unexport(handle, request.interface)

        if request.closed:
            logger.info("Request cancelled for app_id '%s'", app_id)
            return [2, {}]

        if not allowed:
            logger.info("Keyboard input not allowed for app_id '%s'", app_id)
            return [1, {}]

        if not self._vkbd.connect(self._layout):
            logger.error("Virtual keyboard unavailable, can't start remote desktop session")
            return [2, {}]

        return [0, {'devices': Variant('u', self._devices)}]

    @method()
    def NotifyPointerMotion(self, session_handle: 'o', options: 'a{sv}', dx: 'd', dy: 'd'):
        logger.debug("NotifyPointerMotion")

    @method()
    def NotifyPointerMotionAbsolute(self, session_handle: 'o', options: 'a{sv}', stream: 'u', x: 'd', y: 'd'):
        logger.debug("NotifyPointerMotionAbsolute")

    @method()
    def NotifyPointerButton(self, session_handle: 'o', options: 'a{sv}', button: 'i', state: 'u'):
        logger.debug("NotifyPointerButton")

    @method()
    def NotifyPointerAxis(self, session_handle: 'o', options: 'a{sv}', dx: 'd', dy: 'd'):
        logger.debug("NotifyPointerAxis")

    @method()
    def NotifyPointerAxisDiscrete(self, session_handle: 'o', options: 'a{sv}', axis: 'u', steps: 'i'):
        logger.debug("NotifyPointerAxisDiscrete")

    @method()
    def NotifyKeyboardKeycode(self, session_handle: 'o', options: 'a{sv}', keycode: 'i', state: 'u'):
        logger.debug("NotifyKeyboardKeycode")

    @method()
    def NotifyKeyboardKeysym(self, session_handle: 'o', options: 'a{sv}', keysym: 'i', state: 'u'):
        logger.debug("NotifyKeyboardKeysym(session_handle=%s, options=%s, keysym=%s, state=%s)", session_handle, options, keysym, state)
        self._vkbd.send_keysym(keysym & 0xFFFFFFFF, state)

    @method()
    def NotifyTouchDown(self, session_handle: 'o', options: 'a{sv}', stream: 'u', slot: 'u', x: 'd', y: 'd'):
        logger.debug("NotifyTouchDown")

    @method()
    def NotifyTouchMotion(self, session_handle: 'o', options: 'a{sv}', stream: 'u', slot: 'u', x: 'd', y: 'd'):
        logger.debug("NotifyTouchMotion")

    @method()
    def NotifyTouchUp(self, session_handle: 'o', options: 'a{sv}', slot: 'u'):
        logger.debug("NotifyTouchUp")
