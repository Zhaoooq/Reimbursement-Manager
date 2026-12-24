"""Extend only the caption. Keep the standard resizable, taskbar-owned HWND."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QWidget

from reimbursement_manager.ui.workbench.title_bar import TitleBar

if TYPE_CHECKING:
    from reimbursement_manager.ui.workbench.dialog_title import DialogTitleBar

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCMOUSELEAVE = 0x02A2
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
TME_LEAVE, TME_NONCLIENT = 0x02, 0x10
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
HTTOP, HTTOPLEFT, HTTOPRIGHT = 12, 13, 14

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    for procedure in (user32.DefWindowProcW, user32.SendMessageW):
        procedure.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        procedure.restype = wintypes.LPARAM


class _TrackMouseEvent(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("window", wintypes.HWND),
        ("hover_time", wintypes.DWORD),
    ]


def extend_title_bar(window: QWidget) -> None:
    # The first NCCALCSIZE occurs before Qt dispatches nativeEvent to the widget.
    # Recalculate once with SWP_FRAMECHANGED without moving or activating it.
    client_size = window.size()
    hwnd = wintypes.HWND(window.winId())
    if not user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37):
        raise ctypes.WinError(ctypes.get_last_error())
    window.resize(client_size)


def _client_point(hwnd: wintypes.HWND, param: int) -> wintypes.POINT:
    # WM_NCHITTEST packs signed physical screen coordinates, including on
    # monitors to the left of the primary screen. Convert before DPI scaling.
    point = wintypes.POINT(ctypes.c_short(param).value, ctypes.c_short(param >> 16).value)
    user32.ScreenToClient(hwnd, ctypes.byref(point))
    return point


def hit_test(bar: TitleBar | DialogTitleBar, point: QPoint, maximized: bool) -> int | None:
    if not bar.rect().contains(point):
        return None  # System-managed side/bottom borders or the workbench body.
    if not maximized and point.y() < 5 and bar.window().minimumHeight() != bar.window().maximumHeight():
        if point.x() < 8:
            return HTTOPLEFT
        if point.x() >= bar.width() - 8:
            return HTTOPRIGHT
        return HTTOP
    control = bar.control_at(point)
    if isinstance(bar, TitleBar) and control is bar.maximize:
        return HTMAXBUTTON  # Windows 11 Snap Layouts.
    return HTCLIENT if control else HTCAPTION


def handle_message(bar: TitleBar | DialogTitleBar, address: int) -> int | None:
    msg = wintypes.MSG.from_address(address)
    if msg.message not in (WM_NCCALCSIZE, WM_NCHITTEST, WM_NCLBUTTONDOWN, WM_NCMOUSEMOVE,
                            WM_NCMOUSELEAVE, WM_MOUSEMOVE):
        return None
    hwnd = wintypes.HWND(msg.hWnd)
    if msg.message == WM_NCCALCSIZE and msg.wParam:
        rect = wintypes.RECT.from_address(msg.lParam)
        left, top = rect.left, rect.top
        user32.DefWindowProcW(hwnd, msg.message, msg.wParam, msg.lParam)
        # The maximized outer rectangle overhangs the work area by the resize
        # border. Retain that inset on top, as Windows does on the other sides.
        rect.top = top + (rect.left - left if user32.IsZoomed(hwnd) else 0)
        return 0
    if msg.message == WM_NCHITTEST:
        point = _client_point(hwnd, msg.lParam)
        scale = bar.devicePixelRatioF()
        local = QPoint(int(point.x // scale), int(point.y // scale))
        return hit_test(bar, local, bool(user32.IsZoomed(hwnd)))
    if not isinstance(bar, TitleBar):
        return None
    if msg.message in (WM_NCMOUSEMOVE, WM_NCMOUSELEAVE, WM_MOUSEMOVE):
        hovered = msg.message == WM_NCMOUSEMOVE and msg.wParam == HTMAXBUTTON
        if bar.maximize.native_hover != hovered:
            if hovered:
                track = _TrackMouseEvent(
                    ctypes.sizeof(_TrackMouseEvent), TME_LEAVE | TME_NONCLIENT, hwnd, 0
                )
                user32.TrackMouseEvent(ctypes.byref(track))
            bar.maximize.native_hover = hovered
            bar.maximize.update()
    if msg.message == WM_NCLBUTTONDOWN and msg.wParam == HTMAXBUTTON:
        # Let Qt capture the press so dragging off cancels it like the other
        # buttons. Only hover needs to be non-client for the Snap flyout.
        point = _client_point(hwnd, msg.lParam)
        user32.SendMessageW(hwnd, WM_LBUTTONDOWN, 1, (point.y << 16) | point.x)
        return 0
    return None
