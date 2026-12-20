from typing import Literal, Any
import threading

from bussdcc import Device
from bme280 import Reading, BME280 as _BME280
from typed_registers import SMBusRegisterBus

from ...bus.i2c.driver import I2CBus
from .config import BME280Config


class BME280(Device[BME280Config]):
    kind = "environmental"

    def __init__(self, *, id: str, config: BME280Config):
        super().__init__(id=id, config=config)

        self.device: _BME280 | None = None
        self.bus: I2CBus | None = None

    def _connect(self) -> None:
        if not self.ctx:
            raise RuntimeError("Device not attached")

        runtime = self.ctx.runtime
        bus = runtime.devices.get(self.config.bus_id)

        if not isinstance(bus, I2CBus):
            raise RuntimeError("BME280 requires an I2CBus")

        protocol: SMBusRegisterBus | None = bus.protocol()
        if protocol is None:
            raise RuntimeError("I2C bus not ready")

        self.bus = bus
        self.device = _BME280(protocol, self.config.addr)

        self.device.initialize()

    def _disconnect(self) -> None:
        self.device = None
        self.bus = None

    def read(self) -> Reading | None:
        reading = None
        return reading
