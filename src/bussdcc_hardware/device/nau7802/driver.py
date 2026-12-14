from dataclasses import dataclass
from typing import Literal, Any
import threading

from bussdcc import Device
from nau7802 import NAU7802 as _NAU7802
from typed_registers import SMBusRegisterBus

from ...bus.i2c.driver import I2CBus
from .config import NAU7802Config

Channel = Literal[1, 2]


@dataclass(frozen=True, slots=True)
class WeightMeasurement:
    raw: int
    grams: float | None


class NAU7802(Device[NAU7802Config]):
    kind = "adc"

    MAX_CONSECUTIVE_FAILURES = 3

    ADC_MAX = 8388607
    ADC_MIN = -8388608

    GAIN_MAP = {
        1: 0,
        2: 1,
        4: 2,
        8: 3,
        16: 4,
        32: 5,
        64: 6,
        128: 7,
    }

    CRS_MAP = {
        10: 0,
        20: 1,
        40: 2,
        80: 3,
        320: 7,
    }

    def __init__(self, *, id: str, config: NAU7802Config):
        super().__init__(id=id, config=config)

        self._lock = threading.RLock()
        self._current_channel: Channel | None = None

        self._failures_since_recovery = 0

        # runtime tare offsets
        self._tare: dict[Channel, int] = {1: 0, 2: 0}

        self.device: _NAU7802 | None = None
        self.bus: I2CBus | None = None

    def _maybe_recover(self) -> None:
        if self._failures_since_recovery < self.MAX_CONSECUTIVE_FAILURES:
            return

        self._failures_since_recovery = 0
        self._reconnect()

    # ---------------------------------------------------------
    # lifecycle
    # ---------------------------------------------------------

    def _connect(self) -> None:
        if self.ctx is None:
            raise RuntimeError("Device not attached")

        runtime = self.ctx.runtime
        bus = runtime.devices.get(self.config.bus_id)

        if not isinstance(bus, I2CBus):
            raise RuntimeError("NAU7802 requires an I2CBus")

        protocol: SMBusRegisterBus | None = bus.protocol()
        if protocol is None:
            raise RuntimeError("I2C bus not ready")

        with self._lock:
            self._current_channel = None
            self.device = None
            self.bus = None

            device = _NAU7802(protocol, self.config.addr)

            device.initialize()
            device.set_gain(self.GAIN_MAP[self.config.gain])
            device.set_crs(self.CRS_MAP[self.config.sample_rate])

            self.device = device
            self.bus = bus

    def _disconnect(self) -> None:
        with self._lock:
            self.device = None
            self.bus = None
            self._current_channel = None

    # ---------------------------------------------------------
    # hardware helpers
    # ---------------------------------------------------------

    def _wait_ready(self) -> None:
        if self.ctx is None:
            raise RuntimeError("Device not attached")

        if self.device is None:
            raise RuntimeError("ADC not connected")

        timeout = self.ctx.clock.monotonic() + 0.2

        while not self.device.cycle_ready:
            if self.ctx.clock.monotonic() >= timeout:
                raise TimeoutError("ADC conversion timeout")

            self.ctx.clock.sleep(0.001)

    def _switch_channel(self, channel: Channel) -> None:
        if self.device is None:
            raise RuntimeError("ADC not connected")

        if self._current_channel == channel:
            return

        self._current_channel = None
        self.device.set_channel(channel)

        # discard unstable readings after channel switch
        for _ in range(self.config.discard_samples):
            self._wait_ready()
            _ = self.device.adco.value

        self._current_channel = channel

    # ---------------------------------------------------------
    # raw reading
    # ---------------------------------------------------------

    def read_raw(self, channel: Channel) -> int | None:
        if not self.attached:
            return None

        with self._lock:
            if self.device is None:
                if not self._reconnect():
                    return None

            device = self.device
            if device is None:
                return None

            samples = max(1, self.config.samples)
            total = 0

            try:
                self._switch_channel(channel)

                for _ in range(samples):
                    self._wait_ready()
                    total += device.adco.value

            except Exception as e:
                self._current_channel = None
                self.report_failure("read_raw", e)
                self.set_offline()

                self._failures_since_recovery += 1
                self._maybe_recover()
                return None

            raw = int(total / samples)

            # detect ADC saturation
            if raw >= self.ADC_MAX or raw <= self.ADC_MIN:
                self.report_failure("read_raw", "ADC saturation")
                self.set_online()
                return raw

            self._failures_since_recovery = 0
            self.report_success()
            self.set_online()

            return raw

    # ---------------------------------------------------------
    # calibrated reading
    # ---------------------------------------------------------

    def read(self, channel: Channel) -> WeightMeasurement | None:
        raw = self.read_raw(channel)
        if raw is None:
            return None

        ch = self.config.channels.get(channel)
        if ch is None:
            return WeightMeasurement(raw=raw, grams=None)

        cal = ch.calibration

        grams = (raw - self._tare[channel] - cal.offset) * cal.scale

        return WeightMeasurement(raw=raw, grams=float(grams))

    # ---------------------------------------------------------
    # runtime operations
    # ---------------------------------------------------------

    def tare(self, channel: Channel) -> None:
        raw = self.read_raw(channel)
        if raw is not None:
            self._tare[channel] = raw

    def clear_tare(self, channel: Channel) -> None:
        self._tare[channel] = 0

    # ---------------------------------------------------------
    # diagnostics
    # ---------------------------------------------------------

    def status(self) -> dict[str, Any]:
        return {
            "device": self.id,
            "channel": self._current_channel,
            "tare": self._tare,
            "samples": self.config.samples,
        }
