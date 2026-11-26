import ctypes
from ctypes import wintypes
import win32gui
import win32process
import win32ui
import win32con
import psutil
import numpy as np
import cv2
from pathlib import Path

user32 = ctypes.windll.user32
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

target_hwnd = None
target_info = None


def _attach_interactive_desktop():
    hwinsta = user32.OpenWindowStationW('winsta0', False, 0x037F)
    if hwinsta:
        user32.SetProcessWindowStation(hwinsta)
    hdesk = user32.OpenDesktopW('default', 0, False, 0x01FF)
    if hdesk:
        user32.SetThreadDesktop(hdesk)

def enum_cb(hwnd, lparam):
    global target_hwnd, target_info
    if user32.IsWindowVisible(hwnd):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            p = psutil.Process(pid.value)
            pname = p.name()
        except Exception:
            pname = ""

        if "winrr" in pname.lower():
            length = user32.GetWindowTextLengthW(hwnd)
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value

            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            crect = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(crect))

            w = crect.right - crect.left
            h = crect.bottom - crect.top
            if w > 200 and h > 200:
                target_hwnd = hwnd
                target_info = {
                    'hwnd': hwnd,
                    'pid': pid.value,
                    'name': pname,
                    'title': title,
                    'window_rect': (rect.left, rect.top, rect.right, rect.bottom),
                    'client_rect': (crect.left, crect.top, crect.right, crect.bottom),
                    'client_size': (w, h),
                }
    return True

# Method 1: PrintWindow with PW_RENDERFULLCONTENT (flag 2)
def test_print_window(hwnd, width, height, flag=2):
    try:
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        save_bitmap = win32ui.CreateBitmap()
        save_bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(save_bitmap)

        ret = user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), flag)
        bmpinfo = save_bitmap.GetInfo()
        bmpstr = save_bitmap.GetBitmapBits(True)
        img = np.frombuffer(bmpstr, dtype=np.uint8).reshape((bmpinfo['bmHeight'], bmpinfo['bmWidth'], 4))

        win32gui.DeleteObject(save_bitmap.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)

        return ret, cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    except Exception as e:
        return 0, str(e)


# Method 2: BitBlt from GetDC(hwnd)
def test_getdc_bitblt(hwnd, width, height):
    try:
        hwnd_dc = win32gui.GetDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        save_bitmap = win32ui.CreateBitmap()
        save_bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(save_bitmap)

        save_dc.BitBlt((0, 0), (width, height), mfc_dc, (0, 0), win32con.SRCCOPY)
        bmpinfo = save_bitmap.GetInfo()
        bmpstr = save_bitmap.GetBitmapBits(True)
        img = np.frombuffer(bmpstr, dtype=np.uint8).reshape((bmpinfo['bmHeight'], bmpinfo['bmWidth'], 4))

        win32gui.DeleteObject(save_bitmap.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)

        return True, cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    except Exception as e:
        return False, str(e)


def main() -> int:
    global target_hwnd, target_info
    _attach_interactive_desktop()
    cb = WNDENUMPROC(enum_cb)
    user32.EnumWindows(cb, 0)

    print("Target Info:", target_info)

    if not target_hwnd:
        print("WinRR.exe window not found!")
        return 1

    w, h = target_info['client_size']
    debug_dir = Path(__file__).resolve().parent.parent / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)

    ret1, img1 = test_print_window(target_hwnd, w, h, flag=2)
    print("PrintWindow(2) success:", ret1)
    if ret1 and isinstance(img1, np.ndarray):
        cv2.imwrite(str(debug_dir / "capture_printwindow_2.png"), img1)
        print("Saved capture_printwindow_2.png, shape:", img1.shape, "mean:", np.mean(img1))

    ret0, img0 = test_print_window(target_hwnd, w, h, flag=0)
    print("PrintWindow(0) success:", ret0)
    if ret0 and isinstance(img0, np.ndarray):
        cv2.imwrite(str(debug_dir / "capture_printwindow_0.png"), img0)
        print("Saved capture_printwindow_0.png, shape:", img0.shape, "mean:", np.mean(img0))

    ret_bb, img_bb = test_getdc_bitblt(target_hwnd, w, h)
    print("BitBlt from GetDC success:", ret_bb)
    if ret_bb and isinstance(img_bb, np.ndarray):
        cv2.imwrite(str(debug_dir / "capture_bitblt.png"), img_bb)
        print("Saved capture_bitblt.png, shape:", img_bb.shape, "mean:", np.mean(img_bb))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
