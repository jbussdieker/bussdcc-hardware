from pathlib import Path

from bussdcc import Device

from ...bus.w1.driver import W1Bus

from .config import DS18B20Config


class DS18B20(Device[DS18B20Config]):
    kind = "temperature"

    def __init__(self, *, id: str, config: DS18B20Config):
        super().__init__(id=id, config=config)
        self._device_path: Path | None = None

    def _connect(self) -> None:
        if self.ctx is None:
            raise RuntimeError("Device not attached")

        bus = self.ctx.runtime.devices.get(self.config.bus_id)
        if not isinstance(bus, W1Bus):
            raise RuntimeError("Failed to find W1Bus")

        self._device_path = bus.device_path(self.config.device_id)

        if not self._device_path.exists():
            raise RuntimeError("Failed to find device")

    def _disconnect(self) -> None:
        self._device_path = None

    def read(self) -> float | None:
        if not self.attached:
            return None

        if self._device_path is None:
            if not self._reconnect():
                return None

        if self._device_path is None:
            return None

        temp_file = self._device_path / "temperature"

        try:
            value = temp_file.read_text().strip()
            temp = float(value) / 1000
        except (OSError, ValueError) as e:
            self.report_failure("read", e)
            self.set_offline()
            return None

        self.report_success()
        self.set_online()

        return temp
