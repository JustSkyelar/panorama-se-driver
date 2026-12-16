"""USB printer class 07/01/02. One outstanding read per session."""
import sys
import time
from contextlib import ExitStack, contextmanager

VID, PID = 0x391A, 0x1061


@contextmanager
def usb_errors():
    try:
        import usb1
    except ImportError as error:
        raise OSError("Install the libusb1 Python package and system libusb-1.0") from error
    try:
        yield usb1
    except usb1.USBErrorAccess as error:
        raise PermissionError("USB access denied. Check the udev rule and login session.") from error
    except usb1.USBError as error:
        raise OSError(f"libusb: {error}") from error


def devices() -> list[str]:
    if sys.platform == "win32":
        import ctypes as c
        from uuid import UUID
        cm = c.WinDLL("cfgmgr32")
        guid = UUID("28d78fad-5a12-11d1-ae5b-0000f803a8c2").bytes_le
        size = c.c_ulong()
        if cm.CM_Get_Device_Interface_List_SizeW(c.byref(size), guid, None, 0):
            raise OSError("Cannot enumerate Windows USB printer interfaces")
        buf = c.create_unicode_buffer(size.value)
        if cm.CM_Get_Device_Interface_ListW(guid, None, buf, size, 0):
            raise OSError("USB device list changed, please retry")
        return [s for s in buf[:].split("\0")
                if s.lower().startswith(r"\\?\usb#vid_391a&pid_1061#")]
    if not sys.platform.startswith("linux"):
        raise OSError("Only Windows and Linux are supported")
    with usb_errors() as usb1, usb1.USBContext() as ctx:
        return [f"{d.getBusNumber()}:{d.getDeviceAddress()}"
                for d in ctx.getDeviceIterator(skip_on_error=True)
                if (d.getVendorID(), d.getProductID()) == (VID, PID)]


@contextmanager
def connect():
    found = devices()
    if len(found) != 1:
        raise OSError(f"Expected one TRYX 391a:1061 device, found {len(found)}")
    backend = windows if sys.platform == "win32" else linux
    with backend(found[0]) as io:
        yield io


@contextmanager
def windows(path):
    import ctypes as c
    from ctypes import wintypes as w

    class Overlap(c.Structure):
        _fields_ = [("internal", c.c_size_t), ("high", c.c_size_t),
                    ("offset", c.c_uint64), ("event", w.HANDLE)]

    k = c.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = k.CreateEventW.restype = w.HANDLE
    with ExitStack() as stack:
        handle = w.HANDLE(k.CreateFileW(path, 0xc0000000, 0, None, 3, 0x40000000, None))
        if handle.value == w.HANDLE(-1).value:
            raise c.WinError(c.get_last_error())
        stack.callback(k.CloseHandle, handle)

        class Operation:
            def __init__(self):
                event = w.HANDLE(k.CreateEventW(None, True, False, None))
                if not event:
                    raise c.WinError(c.get_last_error())
                stack.callback(k.CloseHandle, event)
                self.ov = Overlap(event=event.value)
                self.pending = False
                stack.callback(self.cancel)

            def start(self, data=None):
                self.buf = c.create_string_buffer(65536 if data is None else data)
                call = k.ReadFile if data is None else k.WriteFile
                length = len(self.buf) if data is None else len(data)
                self.ov = Overlap(event=self.ov.event)
                self.pending = True
                if not call(handle, self.buf, length, None, c.byref(self.ov)):
                    if c.get_last_error() != 997:  # ERROR_IO_PENDING
                        self.pending = False
                        raise c.WinError(c.get_last_error())

            def cancel(self):
                if self.pending:
                    k.CancelIoEx(handle, c.byref(self.ov))
                    k.GetOverlappedResult(handle, c.byref(self.ov), c.byref(w.DWORD()), True)

            def finish(self, timeout):
                until = time.monotonic() + timeout
                while True:
                    status = k.WaitForSingleObject(w.HANDLE(self.ov.event), 50)
                    if status == 0:
                        break
                    if status != 258:  # WAIT_TIMEOUT
                        raise c.WinError(c.get_last_error())
                    if time.monotonic() >= until:
                        raise TimeoutError("USB transfer timed out")
                count = w.DWORD()
                if not k.GetOverlappedResult(handle, c.byref(self.ov), c.byref(count), False):
                    raise c.WinError(c.get_last_error())
                self.pending = False
                return count.value

        reader, writer = Operation(), Operation()

        def send(data):
            writer.start(data)
            if writer.finish(15) != len(data):
                raise OSError("Incomplete USB write")

        def receive(timeout):
            count = reader.finish(timeout)
            result = reader.buf[:count]
            reader.start()
            return result

        reader.start()
        yield send, receive


@contextmanager
def linux(location):
    with usb_errors() as usb1, usb1.USBContext() as ctx, ExitStack() as stack:
        dev = next((d for d in ctx.getDeviceIterator(skip_on_error=True)
                    if (d.getVendorID(), d.getProductID()) == (VID, PID)
                    and f"{d.getBusNumber()}:{d.getDeviceAddress()}" == location), None)
        if dev is None:
            raise OSError("Display disconnected")
        handle = dev.open()
        stack.callback(handle.close)
        settings = [s for s in dev.iterSettings()
                    if (s.getClass(), s.getSubClass(), s.getProtocol()) == (7, 1, 2)
                    and s.getAlternateSetting() == 0]
        if len(settings) != 1:
            raise OSError("No unique bidirectional USB printer interface")
        interface = settings[0].getNumber()
        endpoints = [e.getAddress() for e in settings[0]
                     if e.getAttributes() & 3 == 2]
        if len(endpoints) != 2 or not (min(endpoints) < 128 <= max(endpoints)):
            raise OSError("Missing USB bulk endpoints")
        if handle.kernelDriverActive(interface):
            handle.detachKernelDriver(interface)
            stack.callback(handle.attachKernelDriver, interface)
        handle.claimInterface(interface)
        stack.callback(handle.releaseInterface, interface)
        read = handle.getTransfer()
        read.setBulk(max(endpoints), 65536, callback=lambda t: None)

        def send(data):
            if handle.bulkWrite(min(endpoints), data, timeout=15000) != len(data):
                raise OSError("Incomplete USB write")

        def receive(timeout):
            deadline = time.monotonic() + timeout
            while read.isSubmitted():
                if time.monotonic() >= deadline:
                    raise TimeoutError("USB transfer timed out")
                ctx.handleEventsTimeout(0.05)
            if read.getStatus() != usb1.TRANSFER_COMPLETED:
                raise OSError(f"USB read failed with status {read.getStatus()}")
            data = bytes(read.getBuffer()[:read.getActualLength()])
            read.submit()
            return data

        try:
            read.submit()
            yield send, receive
        finally:
            if read.isSubmitted():
                try:
                    read.cancel()
                except usb1.USBErrorNotFound:
                    pass
                while read.isSubmitted():
                    ctx.handleEventsTimeout(0.05)
            read.close()
