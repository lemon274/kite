"""What Kite asks of Windows itself."""

import ctypes
import socket
import struct
import threading
import time
from ctypes import POINTER, Structure, byref, c_byte, c_int, c_longlong, c_size_t, c_ulonglong, c_void_p, c_wchar, c_wchar_p, sizeof, windll
from ctypes.wintypes import BOOL, DWORD, HANDLE, HWND, LPCWSTR, LPVOID, UINT, ULONG

kernel, iphlp = ctypes.WinDLL("kernel32", use_last_error=True), windll.iphlpapi
kernel.OpenProcess.restype, kernel.OpenProcess.argtypes = HANDLE, [DWORD, BOOL, DWORD]
kernel.CloseHandle.argtypes = [HANDLE]
kernel.GetCurrentProcess.restype = HANDLE
kernel.CreateJobObjectW.restype, kernel.CreateJobObjectW.argtypes = HANDLE, [LPVOID, LPCWSTR]
kernel.SetInformationJobObject.argtypes = [HANDLE, c_int, LPVOID, DWORD]
kernel.TerminateJobObject.argtypes = [HANDLE, UINT]
kernel.QueryInformationJobObject.argtypes = [HANDLE, c_int, LPVOID, DWORD, LPVOID]
kernel.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
kernel.QueryFullProcessImageNameW.argtypes = [HANDLE, DWORD, c_wchar_p, POINTER(DWORD)]
kernel.CreateFileW.restype, kernel.CreateFileW.argtypes = HANDLE, [LPCWSTR, DWORD, DWORD, LPVOID, DWORD, DWORD, HANDLE]
kernel.GetFileInformationByHandleEx.argtypes = [HANDLE, c_int, LPVOID, DWORD]
kernel.K32GetProcessMemoryInfo.argtypes = [HANDLE, LPVOID, DWORD]
kernel.ProcessIdToSessionId.argtypes = [DWORD, POINTER(DWORD)]


# ------------------------------------------------------------------ programs

class _Limits(Structure):     # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("times", c_longlong * 2), ("flags", DWORD), ("least", c_size_t), ("most", c_size_t), ("active", DWORD), ("affinity", c_size_t),
                ("priority", DWORD), ("scheduling", DWORD), ("io", c_ulonglong * 6), ("memory", c_size_t * 4)]


class Job:
    """Programs that end together: when this is closed, or when Kite is gone, however that happens."""

    def __init__(self, leave=False):
        """With `leave` a program in it can start one that stays, if it says so."""
        self.handle = kernel.CreateJobObjectW(None, None)
        limits = _Limits(flags=0x2000 | (0x800 if leave else 0))            # KILL_ON_JOB_CLOSE, BREAKAWAY_OK
        kernel.SetInformationJobObject(self.handle, 9, byref(limits), sizeof(limits))

    def add(self, pid=None):
        """A program and all that it starts from now on; this one without a pid."""
        if pid is None:
            return bool(kernel.AssignProcessToJobObject(self.handle, kernel.GetCurrentProcess()))
        if not (one := kernel.OpenProcess(0x0101, False, pid)):       # SET_QUOTA, TERMINATE
            return False
        try:
            return bool(kernel.AssignProcessToJobObject(self.handle, one))
        finally:
            kernel.CloseHandle(one)

    def pids(self):
        """All that runs in it now."""
        room = (c_size_t * 512)()                 # two DWORDs with how many there are, and then the numbers
        if not self.handle or not kernel.QueryInformationJobObject(self.handle, 3, byref(room), sizeof(room), None):
            return set()
        return set(room[1:1 + (room[0] >> 32)])

    def end(self, seconds=10):
        """Ends all of it, and returns when it is gone and has given its memory back."""
        kernel.TerminateJobObject(self.handle, 1)
        until = time.monotonic() + seconds
        while self.pids() and time.monotonic() < until:
            time.sleep(0.02)
        self.close()

    def close(self):
        if self.handle:
            kernel.CloseHandle(self.handle)
            self.handle = None


def path_of(pid):
    if not (one := kernel.OpenProcess(0x1000, False, pid)):           # QUERY_LIMITED_INFORMATION
        return ""
    try:
        text, size = ctypes.create_unicode_buffer(1024), DWORD(1024)
        return text.value if kernel.QueryFullProcessImageNameW(one, 0, text, byref(size)) else ""
    finally:
        kernel.CloseHandle(one)


def changed(path):
    """When the file, its name or its place last changed, in nanoseconds since 1970."""
    times = (c_longlong * 5)()       # made, read, written, changed, and what kind of file it is
    file = kernel.CreateFileW(str(path), 0x80, 7, None, 3, 0, None)       # only to read about it
    if file == HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.GetFileInformationByHandleEx(file, 0, times, ctypes.sizeof(times)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(file)
    return (times[3] - 116444736000000000) * 100


def session(pid=None):
    """Which signed-in user a program belongs to, as a number."""
    found = DWORD()
    return found.value if kernel.ProcessIdToSessionId(kernel.GetCurrentProcessId() if pid is None else pid, byref(found)) else None


def no_crash_windows():
    """For this program and all it starts: Windows neither asks about a crash nor keeps a report of it."""
    kernel.SetErrorMode(0x0001 | 0x0002 | 0x8000)


# --------------------------------------------------------------- connections

def _connections():
    """(state, local address, local port, other address, other port, pid) of each."""
    size = DWORD(0)
    iphlp.GetExtendedTcpTable(None, byref(size), False, socket.AF_INET, 5, 0)
    for _ in range(5):
        size.value += 4096        # there may be more of them by now
        table = ctypes.create_string_buffer(size.value)
        if iphlp.GetExtendedTcpTable(table, byref(size), False, socket.AF_INET, 5, 0) == 0:
            break
    else:
        return
    for at in range(struct.unpack_from("<I", table)[0]):
        state, here, port, there, other, pid = struct.unpack_from("<I4sI4sII", table, 4 + 24 * at)
        yield state, socket.inet_ntoa(here), socket.ntohs(port & 0xFFFF), socket.inet_ntoa(there), socket.ntohs(other & 0xFFFF), pid


def asker(peer, port):
    """The program at the other end of a connection to `port` of this PC, or nothing."""
    return next((pid for _, here, own, _, other, pid in _connections() if (here, own) == tuple(peer[:2]) and other == port), None)


def listener(port):
    return next((pid for state, _, own, _, _, pid in _connections() if state == 2 and own == port), None)


# -------------------------------------------------------------------- memory

class _Memory(Structure):     # MEMORYSTATUSEX
    _fields_ = [("size", DWORD), ("load", DWORD), ("total", c_ulonglong), ("free", c_ulonglong), ("more", c_ulonglong * 5)]


class _Used(Structure):       # PROCESS_MEMORY_COUNTERS
    _fields_ = [("size", DWORD), ("faults", DWORD), ("most", c_size_t), ("now", c_size_t), ("more", c_size_t * 6)]


def free_memory():
    found = _Memory(size=sizeof(_Memory))
    return found.free if kernel.GlobalMemoryStatusEx(byref(found)) else 0


def all_memory():
    found = _Memory(size=sizeof(_Memory))
    return found.total if kernel.GlobalMemoryStatusEx(byref(found)) else 0


def held_memory(pids):
    """What these programs have of it at this moment. Windows doesn't count any of that as free."""
    total = 0
    for pid in pids:
        if one := kernel.OpenProcess(0x1000, False, pid):             # QUERY_LIMITED_INFORMATION
            found = _Used(size=sizeof(_Used))
            if kernel.K32GetProcessMemoryInfo(one, byref(found), sizeof(found)):
                total += found.now
            kernel.CloseHandle(one)
    return total


class _Counted(Structure):    # PDH_FMT_COUNTERVALUE_ITEM_W
    _fields_ = [("name", c_wchar_p), ("status", DWORD), ("value", c_longlong)]


def card_memory():
    """pid -> bytes of the card, as Task Manager counts them; nothing where
    Windows doesn't count. NVIDIA's own tool can't tell on Windows."""
    query, counter, found = HANDLE(), HANDLE(), {}
    try:
        pdh = windll.pdh
        if pdh.PdhOpenQueryW(None, c_size_t(0), byref(query)):
            return found
    except (OSError, AttributeError):
        return found
    try:
        if pdh.PdhAddEnglishCounterW(query, r"\GPU Process Memory(*)\Dedicated Usage", c_size_t(0), byref(counter)) or pdh.PdhCollectQueryData(query):
            return found
        size, count = DWORD(0), DWORD(0)
        pdh.PdhGetFormattedCounterArrayW(counter, 0x400, byref(size), byref(count), None)
        if not size.value:
            return found
        room = ctypes.create_string_buffer(size.value)
        if pdh.PdhGetFormattedCounterArrayW(counter, 0x400, byref(size), byref(count), room):
            return found
        for one in ctypes.cast(room, POINTER(_Counted * count.value)).contents:
            parts = (one.name or "").split("_")         # pid_1234_luid_0x…
            if one.status in (0, 1) and len(parts) > 1 and parts[1].isdigit():
                found[int(parts[1])] = found.get(int(parts[1]), 0) + one.value
        return found
    finally:
        pdh.PdhCloseQuery(query)


# --------------------------------------------------------------------- sleep

_HEARD = ctypes.WINFUNCTYPE(ULONG, LPVOID, ULONG, LPVOID)


class _Subscribe(Structure):  # DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS
    _fields_ = [("callback", _HEARD), ("context", c_void_p)]


class Sleep:
    """Calls `before` when the PC goes to sleep, which waits until it returns, and `after` when it wakes up."""

    def __init__(self, before, after):
        def heard(_, what, __):
            if what == 4:                 # PBT_APMSUSPEND
                before()
            elif what in (7, 18):         # PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC
                after()
            return 0

        self.keep, self.handle = _Subscribe(_HEARD(heard), None), HANDLE()
        try:
            self.works = windll.powrprof.PowerRegisterSuspendResumeNotification(2, byref(self.keep), byref(self.handle)) == 0
        except (OSError, AttributeError):
            self.works = False

    def close(self):
        if self.works:
            windll.powrprof.PowerUnregisterSuspendResumeNotification(self.handle)
            self.works = False


# ----------------------------------------------------------- the user's screen

class _Guid(Structure):
    _fields_ = [("a", DWORD), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", c_byte * 8)]

    @classmethod
    def of(cls, text):
        import uuid
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class _Icon(Structure):       # NOTIFYICONDATAW
    _fields_ = [("size", DWORD), ("window", HWND), ("id", UINT), ("flags", UINT), ("message", UINT), ("icon", HANDLE), ("tip", c_wchar * 128), ("state", DWORD), ("mask", DWORD),
                ("info", c_wchar * 256), ("version", UINT), ("title", c_wchar * 64), ("kind", DWORD), ("guid", _Guid), ("large", HANDLE)]


def notify(title, text, icon):
    """A message in the corner of the screen."""
    def show():
        user, shell = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")
        user.CreateWindowExW.restype, user.CreateWindowExW.argtypes = HWND, [DWORD, LPCWSTR, LPCWSTR, DWORD, c_int, c_int, c_int, c_int, HWND, HANDLE, HANDLE, LPVOID]
        user.LoadImageW.restype, user.LoadImageW.argtypes = HANDLE, [HANDLE, LPCWSTR, UINT, c_int, c_int, UINT]
        user.DestroyWindow.argtypes = [HWND]
        window = user.CreateWindowExW(0, "STATIC", "Kite", 0, 0, 0, 0, 0, None, None, None, None)
        picture = user.LoadImageW(None, str(icon), 1, 0, 0, 0x10 | 0x40)      # IMAGE_ICON; from a file, usual size
        one = _Icon(size=sizeof(_Icon), window=window, id=1, flags=0x2 | 0x4 | 0x10, icon=picture, tip="Kite", info=text[:255], title=title[:63], kind=0x4, large=picture)
        shell.Shell_NotifyIconW(0, byref(one))
        time.sleep(12)
        shell.Shell_NotifyIconW(2, byref(one))
        user.DestroyWindow(window)
    threading.Thread(target=show, daemon=True).start()


class _Execute(Structure):    # SHELLEXECUTEINFOW
    _fields_ = [("size", DWORD), ("mask", ULONG), ("window", HWND), ("verb", LPCWSTR), ("file", LPCWSTR), ("words", LPCWSTR), ("folder", LPCWSTR), ("show", c_int), ("instance", HANDLE),
                ("ids", LPVOID), ("kind", LPCWSTR), ("key", HANDLE), ("hot", DWORD), ("icon", HANDLE), ("process", HANDLE)]


def as_admin(program, words, seconds=90):
    """Runs one command with Windows asking the user first. Whether it was done."""
    one = _Execute(size=sizeof(_Execute), mask=0x40 | 0x400, verb="runas", file=program, words=words, show=0)
    if not ctypes.WinDLL("shell32").ShellExecuteExW(byref(one)) or not one.process:
        return False
    kernel.WaitForSingleObject.argtypes = [HANDLE, DWORD]
    done = kernel.WaitForSingleObject(one.process, seconds * 1000) == 0
    kernel.CloseHandle(one.process)
    return done


def to_front():
    """Lets the Kite window that is already open, or a question of Windows, come to the front."""
    ctypes.WinDLL("user32").AllowSetForegroundWindow(DWORD(0xFFFFFFFF))


def named(name="Kite"):
    """So the taskbar shows Kite, and not Python."""
    ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(c_wchar_p(name))


class _Value(Structure):      # PROPVARIANT
    _fields_ = [("kind", ctypes.c_ushort), ("pad", ctypes.c_ushort * 3), ("text", c_wchar_p), ("more", c_void_p)]


class _Key(Structure):        # PROPERTYKEY
    _fields_ = [("guid", _Guid), ("id", DWORD)]


def shortcut(path, program, words, icon, about, name="Kite"):
    """An entry for the Start menu."""
    ole = ctypes.WinDLL("ole32")
    ole.CoInitialize(None)

    def call(one, at, *values, kinds=()):
        table = ctypes.cast(one, POINTER(POINTER(c_void_p))).contents
        result = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *kinds)(table[at])(one, *values)
        if result < 0:
            raise OSError(f"Windows couldn't make the shortcut ({result & 0xFFFFFFFF:#x}).")

    def other(one, guid):
        found = c_void_p()
        call(one, 0, byref(_Guid.of(guid)), byref(found), kinds=(c_void_p, c_void_p))
        return found

    link = c_void_p()
    if ole.CoCreateInstance(byref(_Guid.of("00021401-0000-0000-c000-000000000046")), None, 1, byref(_Guid.of("000214f9-0000-0000-c000-000000000046")), byref(link)) < 0:
        raise OSError("Windows couldn't make the shortcut.")
    for at, text in ((20, program), (11, words), (7, about)):
        call(link, at, str(text), kinds=(c_wchar_p,))
    call(link, 17, str(icon), 0, kinds=(c_wchar_p, c_int))
    facts = other(link, "886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
    call(facts, 6, byref(_Key(_Guid.of("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), 5)), byref(_Value(kind=31, text=name)), kinds=(c_void_p, c_void_p))
    call(facts, 7)
    file = other(link, "0000010b-0000-0000-c000-000000000046")
    call(file, 6, str(path), True, kinds=(c_wchar_p, BOOL))
    for one in (file, facts, link):
        ctypes.WINFUNCTYPE(ULONG, c_void_p)(ctypes.cast(one, POINTER(POINTER(c_void_p))).contents[2])(one)
