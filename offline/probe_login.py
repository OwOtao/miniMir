import ctypes
import os
import subprocess
import time
from ctypes import wintypes

u = ctypes.windll.user32
HWND = wintypes.HWND
P = ctypes.WINFUNCTYPE(ctypes.c_bool, HWND, wintypes.LPARAM)
WM_SETTEXT = 12
BM_CLICK = 245

p = subprocess.Popen([os.path.abspath('game_offline.exe'), 'http://127.0.0.1:8080/'], cwd=os.getcwd())
time.sleep(3)
tops = []
def enum_top(h, _):
    n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
    if n.value == p.pid and u.IsWindowVisible(h): tops.append(h)
    return True
u.EnumWindows(P(enum_top), 0)
print('tops', [hex(x) for x in tops], flush=True)
for top in tops:
    controls = []
    def enum_child(h, _):
        n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
        if n.value != p.pid: return True
        cls = ctypes.create_unicode_buffer(80); title = ctypes.create_unicode_buffer(200)
        u.GetClassNameW(h, cls, 80); u.GetWindowTextW(h, title, 200)
        if u.IsWindowVisible(h) and cls.value in ('Edit', 'Button'):
            controls.append((h, cls.value, title.value, u.GetDlgCtrlID(h)))
        return True
    u.EnumChildWindows(top, P(enum_child), 0)
    edits = [x for x in controls if x[1] == 'Edit']
    # The login dialog uses stable control IDs even when the process locale
    # renders Chinese captions incorrectly in this probe.
    login_button = [x for x in controls if x[1] == 'Button' and x[3] == 160]
    print('controls', [(x[1], x[2], x[3]) for x in controls], flush=True)
    # IDs 190 and 180 are the account/password fields in this dialog.
    account = [x for x in edits if x[3] == 190]
    password = [x for x in edits if x[3] == 180]
    if account and password and login_button:
        u.SendMessageW(account[0][0], WM_SETTEXT, 0, 'jinggai')
        u.SendMessageW(password[0][0], WM_SETTEXT, 0, 'd8cc602d2606f1')
        u.SetForegroundWindow(top)
        u.SetFocus(login_button[0][0])
        u.PostMessageW(login_button[0][0], BM_CLICK, 0, 0)
        u.PostMessageW(login_button[0][0], 0x0100, 0x0D, 0)
        u.PostMessageW(login_button[0][0], 0x0101, 0x0D, 0)
        time.sleep(6)
    print('client_alive', p.poll() is None, flush=True)
    title = ctypes.create_unicode_buffer(200); u.GetWindowTextW(top, title, 200)
    print('top_title', repr(title.value), flush=True)
    # Enumerate the same process's windows again after the request so a
    # successful login that creates a new dialog is visible in the probe log.
    after = []
    def enum_after(h, _):
        n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
        if n.value == p.pid and u.IsWindowVisible(h):
            t = ctypes.create_unicode_buffer(200); u.GetWindowTextW(h, t, 200)
            after.append((hex(h), t.value))
        return True
    u.EnumWindows(P(enum_after), 0)
    print('windows_after', after, flush=True)
    for wh, _ in [(int(h, 16), t) for h, t in after]:
        child_text = []
        def enum_msg_child(h, _):
            n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
            if n.value != p.pid: return True
            c = ctypes.create_unicode_buffer(80); t = ctypes.create_unicode_buffer(400)
            u.GetClassNameW(h, c, 80); u.GetWindowTextW(h, t, 400)
            if t.value: child_text.append((c.value, t.value, u.GetDlgCtrlID(h)))
            return True
        u.EnumChildWindows(wh, P(enum_msg_child), 0)
        if child_text: print('window_children', hex(wh), child_text, flush=True)
    # Dismiss the first modal information box so the role creation controls
    # can be inspected in the same run.
    for h, _ in after:
        wh = int(h, 16)
        def enum_buttons(hh, _):
            n = wintypes.DWORD(); u.GetWindowThreadProcessId(hh, ctypes.byref(n))
            if n.value == p.pid and u.GetClassNameW(hh, ctypes.create_unicode_buffer(80), 80):
                if u.GetDlgCtrlID(hh) == 120:
                    u.PostMessageW(hh, BM_CLICK, 0, 0)
            return True
        u.EnumChildWindows(wh, P(enum_buttons), 0)
    time.sleep(1)
    all_after = []
    def enum_all(h, _):
        n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
        if n.value == p.pid:
            c = ctypes.create_unicode_buffer(100); t = ctypes.create_unicode_buffer(400)
            u.GetClassNameW(h, c, 100); u.GetWindowTextW(h, t, 400)
            all_after.append((hex(h), c.value, t.value, u.GetDlgCtrlID(h)))
        return True
    for h, _ in after:
        u.EnumChildWindows(int(h, 16), P(enum_all), 0)
    print('all_after', all_after, flush=True)
    # Try the default role creation path after login succeeds.  The role name
    # field is control ID 360 and the create button is ID 350.
    role_name = None; create_button = None
    for h, cls, title, cid in all_after:
        if cid == 360 and cls == 'Edit': role_name = int(h, 16)
        if cid == 350 and cls == 'Button': create_button = int(h, 16)
    if role_name and create_button:
        u.SendMessageW(role_name, WM_SETTEXT, 0, 'offlinehero')
        # Post asynchronously because BM_CLICK may open a modal message box
        # and otherwise block this probe before the request is logged.
        u.PostMessageW(create_button, BM_CLICK, 0, 0)
        time.sleep(4)
        print('role_create_clicked', flush=True)
        done = []
        def enum_done(h, _):
            n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
            if n.value == p.pid and u.IsWindowVisible(h):
                t = ctypes.create_unicode_buffer(200); u.GetWindowTextW(h, t, 200)
                done.append((hex(h), t.value))
            return True
        u.EnumWindows(P(enum_done), 0)
        print('windows_done', done, flush=True)
        for h, _ in done:
            wh = int(h, 16)
            def enum_done_buttons(hh, _):
                n = wintypes.DWORD(); u.GetWindowThreadProcessId(hh, ctypes.byref(n))
                if n.value == p.pid and u.GetDlgCtrlID(hh) == 120:
                    u.PostMessageW(hh, BM_CLICK, 0, 0)
                return True
            u.EnumChildWindows(wh, P(enum_done_buttons), 0)
        time.sleep(5)
        later = []
        def enum_later(h, _):
            n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
            if n.value == p.pid and u.IsWindowVisible(h):
                t = ctypes.create_unicode_buffer(200); u.GetWindowTextW(h, t, 200)
                later.append((hex(h), t.value))
            return True
        u.EnumWindows(P(enum_later), 0)
        print('windows_later', later, flush=True)
        post = []
        def enum_post(h, _):
            n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
            if n.value == p.pid and u.IsWindowVisible(h):
                c = ctypes.create_unicode_buffer(80); t = ctypes.create_unicode_buffer(200)
                u.GetClassNameW(h, c, 80); u.GetWindowTextW(h, t, 200)
                post.append((hex(h), c.value, t.value))
            return True
        u.EnumWindows(P(enum_post), 0)
        print('windows_post_role', post, flush=True)
        for h, _, title in post:
            wh = int(h, 16)
            def enum_post_buttons(hh, _):
                n = wintypes.DWORD(); u.GetWindowThreadProcessId(hh, ctypes.byref(n))
                if n.value == p.pid and u.GetDlgCtrlID(hh) in (110, 120):
                    u.PostMessageW(hh, BM_CLICK, 0, 0)
                return True
            u.EnumChildWindows(wh, P(enum_post_buttons), 0)
        time.sleep(5)
        after_click = []
        def enum_after_click(h, _):
            n = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(n))
            if n.value == p.pid and u.IsWindowVisible(h):
                c = ctypes.create_unicode_buffer(80); t = ctypes.create_unicode_buffer(200)
                u.GetClassNameW(h, c, 80); u.GetWindowTextW(h, t, 200)
                after_click.append((hex(h), c.value, t.value))
            return True
        u.EnumWindows(P(enum_after_click), 0)
        print('windows_after_role_message', after_click, flush=True)
if p.poll() is None:
    # The legacy GUI sometimes ignores WM_CLOSE; terminate the whole child
    # tree so repeated protocol probes do not leave hidden clients behind.
    subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
