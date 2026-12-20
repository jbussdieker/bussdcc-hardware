from bussdcc.device.definition import DeviceDefinition

from .config import BME280Config
from .driver import BME280

definition = DeviceDefinition(
    config_class=BME280Config,
    driver_class=BME280,
)
