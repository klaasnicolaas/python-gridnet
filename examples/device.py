"""Asynchronous Python client for a NET2GRID device."""

import argparse
import asyncio

from gridnet import Device, GridNet


async def main(host: str) -> None:
    """Show the SmartBridge model and versions."""
    async with GridNet(host=host) as gridnet:
        device: Device = await gridnet.device()
        print(f"Model: {device.model}")
        print(f"Firmware version: {device.firmware}")
        print(f"Hardware version: {device.hardware}")
        print(f"Manufacturer: {device.manufacturer}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("host", help="SmartBridge hostname or IP address")
    asyncio.run(main(parser.parse_args().host))
