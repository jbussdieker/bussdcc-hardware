import threading

from bussdcc import Device
from bme280 import Reading, BME280 as _BME280
from typed_registers import SMBusRegisterBus

from ...bus.i2c.driver import I2CBus
from .config import BME280Config


class BME280(Device[BME280Config]):
    kind = "environmental"

    MAX_CONSECUTIVE_FAILURES = 3

    def __init__(self, *, id: str, config: BME280Config):
        super().__init__(id=id, config=config)

        self._lock = threading.RLock()
        self._failures_since_recovery = 0

        self.device: _BME280 | None = None
        self.bus: I2CBus | None = None

    def _maybe_recover(self) -> None:
        if self._failures_since_recovery < self.MAX_CONSECUTIVE_FAILURES:
            return

        self._failures_since_recovery = 0
        self._reconnect()

    def _connect(self) -> None:
        if self.ctx is None:
            raise RuntimeError("Device not attached")

        runtime = self.ctx.runtime
        bus = runtime.devices.get(self.config.bus_id)

        if not isinstance(bus, I2CBus):
            raise RuntimeError("BME280 requires an I2CBus")

        protocol: SMBusRegisterBus | None = bus.protocol()
        if protocol is None:
            raise RuntimeError("I2C bus not ready")

        with self._lock:
            self.device = None
            self.bus = None

            device = _BME280(protocol, self.config.addr)
            device.initialize()

            self.device = device
            self.bus = bus

    def _disconnect(self) -> None:
        with self._lock:
            self.device = None
            self.bus = None

    def read(self) -> Reading | None:
        if not self.attached:
            return None

        with self._lock:
            if self.device is None:
                if not self._reconnect():
                    return None

            device = self.device
            if device is None:
                return None

            try:
                reading = device.read()
            except Exception as e:
                self.report_failure("read", e)
                self.set_offline()

                self._failures_since_recovery += 1
                self._maybe_recover()
                return None

            self._failures_since_recovery = 0
            self.report_success()
            self.set_online()

            return reading
