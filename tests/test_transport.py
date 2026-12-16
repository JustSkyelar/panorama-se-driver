"""USB contract tests. No host USB permissions or attached hardware needed."""
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from panorama_se import transport


class UsbError(Exception):
    pass


class TransportTests(unittest.TestCase):
    def setUp(self):
        usb = self.usb = MagicMock()
        usb.USBError = UsbError
        usb.USBErrorAccess = type("Access", (UsbError,), {})
        usb.USBErrorNotFound = type("NotFound", (UsbError,), {})
        usb.TRANSFER_COMPLETED = 0
        self.enterContext(patch.dict(sys.modules, usb1=usb))
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.ctx = usb.USBContext.return_value.__enter__.return_value
        self.dev = Mock()
        self.ctx.getDeviceIterator.return_value = [self.dev]
        self.dev.getVendorID.return_value = 0x391A
        self.dev.getProductID.return_value = 0x1061
        self.dev.getBusNumber.return_value = 2
        self.dev.getDeviceAddress.return_value = 5
        setting = self.setting = MagicMock()
        setting.getClass.return_value = 7
        setting.getSubClass.return_value = 1
        setting.getProtocol.return_value = 2
        setting.getAlternateSetting.return_value = 0
        setting.getNumber.return_value = 3
        self.dev.iterSettings.return_value = [setting]
        endpoints = [Mock(), Mock()]
        for endpoint, address in zip(endpoints, (0x82, 0x01)):
            endpoint.getAttributes.return_value = 2
            endpoint.getAddress.return_value = address
        setting.__iter__.return_value = endpoints
        self.handle = self.dev.open.return_value
        self.transfer = self.handle.getTransfer.return_value
        self.transfer.isSubmitted.return_value = False

    def test_roundtrip_and_detach_cleanup(self):
        self.handle.bulkWrite.return_value = 4
        self.transfer.getStatus.return_value = 0
        self.transfer.getBuffer.return_value = b"abc-extra"
        self.transfer.getActualLength.return_value = 3
        self.transfer.isSubmitted.side_effect = [True, False, True, False]
        with transport.connect() as (send, receive):
            self.assertEqual(self.transfer.setBulk.call_args.args, (0x82, 65536))
            self.transfer.submit.assert_called_once()
            send(b"data")
            self.handle.bulkWrite.assert_called_once_with(1, b"data", timeout=15000)
            self.assertEqual(receive(1), b"abc")
            self.assertEqual(self.transfer.submit.call_count, 2)
        self.transfer.cancel.assert_called_once()
        self.transfer.close.assert_called_once()
        self.handle.detachKernelDriver.assert_called_once_with(3)
        self.handle.releaseInterface.assert_called_once_with(3)
        self.handle.attachKernelDriver.assert_called_once_with(3)
        self.handle.close.assert_called_once()

    def test_claim_failure_reattaches_driver(self):
        self.handle.claimInterface.side_effect = self.usb.USBErrorAccess()
        with self.assertRaises(PermissionError), transport.connect():
            self.fail("unexpected connection")
        self.handle.attachKernelDriver.assert_called_once_with(3)
        self.handle.releaseInterface.assert_not_called()

    def test_wrong_interface(self):
        self.setting.getProtocol.return_value = 1
        with self.assertRaises(OSError), transport.connect():
            self.fail("unexpected connection")
        self.handle.detachKernelDriver.assert_not_called()

    def test_partial_write_fails_without_retry(self):
        self.handle.kernelDriverActive.return_value = False
        self.handle.bulkWrite.return_value = 1
        with transport.connect() as (send, _):
            with self.assertRaises(OSError):
                send(b"abc")
        self.handle.bulkWrite.assert_called_once()
        self.handle.attachKernelDriver.assert_not_called()

    def test_ambiguous_or_wrong_product(self):
        self.ctx.getDeviceIterator.return_value = [self.dev, self.dev]
        with self.assertRaises(OSError), transport.connect():
            self.fail("unexpected connection")
        self.dev.getProductID.return_value = 0x1021
        self.assertEqual(transport.devices(), [])
        self.dev.open.assert_not_called()
