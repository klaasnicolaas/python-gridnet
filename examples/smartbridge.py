"""Asynchronous Python client for a NET2GRID device."""

import argparse
import asyncio

from gridnet import GridNet, SmartBridge


async def main(host: str) -> None:
    """Show current power and energy totals."""
    async with GridNet(host=host) as gridnet:
        smartbridge: SmartBridge = await gridnet.smartbridge()
        print(f"Power flow: {smartbridge.power_flow} W")
        print(f"Energy consumption: {smartbridge.energy_consumption_total} kWh")
        print(f"Energy production: {smartbridge.energy_production_total} kWh")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("host", help="SmartBridge hostname or IP address")
    asyncio.run(main(parser.parse_args().host))
