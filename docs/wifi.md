# SmartBridge Wi-Fi setup and recovery

Use [the CLI](cli.md) on a trusted network. The SmartBridge receives credentials over **unencrypted local HTTP**. If your bridge is already on your network, skip to [changing Wi-Fi](#wi-fi).

## Set up a new SmartBridge

Install `gridnet[cli]` while you still have internet access. Run `gridnet setup` in an interactive terminal. The installed wizard works offline. From a source checkout, run `uv sync --locked --extra cli` while online, then `uv run --offline --no-sync gridnet setup`.

1. Plug the bridge into the meter's P1 port. Follow your model's instructions to join the bridge's access point (AP). Your computer may temporarily lose internet access. Confirm when connected.
2. Check the displayed model and address. Choose a **2.4 GHz** home network from the scan results or enter 0 to type a hidden SSID. If the bridge does not support scanning, the wizard offers manual entry. A provider authentication error stops setup. Use your provider's setup process in that case.
3. Confirm the bridge and target network only if you trust the connection. Credentials travel over **unencrypted local HTTP**. Enter the password at the hidden prompt. The wizard rechecks the bridge identity and AP mode before sending a single join request.
4. Switch your computer back to the target Wi-Fi. The wizard waits at the address prompt. Enter the bridge's address from your router's DHCP lease list or type `discover` for a fresh search bounded by `--timeout`. Confirm the suggested address or enter one manually.
5. The wizard verifies the same device ID, client mode and exact SSID. It then reads the meter once and reports measurement access separately. If your provider requires LAN authentication for readings, the verified Wi-Fi connection still counts as a successful setup.

A join acknowledgement only confirms that the bridge accepted the request. If the reply is lost, the wizard uses the same read-only verification and never resends credentials. Skipping verification or an inconclusive check leaves the outcome unverified (exit 1). Interrupting verification (exit 130) does not undo the join. [Check the connection before retrying](#recover-access).

To inspect the AP without scanning for home networks or joining one, use `gridnet setup --check`. JSON and non-interactive runs also stop after identification.

```bash
gridnet setup --check
gridnet --json setup
gridnet setup --check --interface LOCAL_IPV4
gridnet setup --check --host BRIDGE_ADDRESS
```

If several adapters are available, replace `LOCAL_IPV4` with **your computer's IPv4 address** on the bridge Wi-Fi. Setup uses bounded mDNS discovery and checks the selected interface's on-link gateway when available on macOS or Linux. Other platforms use mDNS. If no bridge is found or multiple bridges respond, supply the known **bridge address** with `--host` to skip browsing and gateway detection. A hostname must resolve to one IPv4 address on a directly connected private network.

For a bridge already in client mode, use [Wi-Fi commands](#wi-fi). Unknown modes stop setup. See the [AP evidence and limitations](lan-api.md#first-setup-via-the-smartbridge-access-point). First-time setup has been tested with simulated interfaces and responses only.

## Wi-Fi

Run `gridnet --host ADDRESS wifi status` for the bridge's current mode, network names, IP address and raw join status. Use `gridnet --host ADDRESS wifi scan` to ask the bridge to list nearby networks, signal strength and encryption. Both support `--json`. Their output can contain private network names and addresses.

On a trusted network, run `gridnet --host ADDRESS wifi connect`. Choose a numbered result or enter 0 to type a network name. Duplicate names are listed separately, but the bridge selects the radio by SSID. For a hidden network or to skip scanning, use `wifi connect --ssid "Network name"`.

Check the bridge and SSID before confirming. The password prompt hides input and accepts an empty password for an open network. The bridge receives credentials over **unencrypted local HTTP**. Changes require an interactive terminal and cannot run with `--json`. Use `wifi disconnect` to return to access point mode or `wifi wps` to start pairing. Both require confirmation.

An [accepted join](https://docs.net2grid.com/lan-api/wlan/wlan-join) starts an attempt. The CLI checks the original address once. Verification requires the same device ID, client mode and the exact SSID. A lost response never triggers a second write.

## Recover access

| What happened | What to do |
| --- | --- |
| The address changed | Join the target network on your computer. At the address prompt, type `discover` or enter the bridge address from your router. Discovery suggests an address only for a unique identity match. Confirm the address for one more check. |
| The join is unverified | Run `gridnet --host ADDRESS wifi status` and check the mode and network name before retrying. If the address now belongs to another device, look up the correct lease before trying again. |
| Discovery finds several matches or none | Verify the lease in the router. Guest isolation, multicast filtering or a VPN can hide the bridge. Use the manual address prompt on the same LAN. |
| The bridge returned to access point mode | Check the exact 2.4 GHz network name and password. Connect your computer to the bridge's access point using the setup instructions for your model. Run `gridnet setup --check` to confirm AP mode. Check the network name and password before restarting `gridnet setup`. |
| The bridge is unreachable | Check power, the router's lease list and whether your computer can reach the same LAN. Guest isolation or a VPN can interfere. Try `gridnet --host ADDRESS info` first, then `validate`. After a reboot, allow time for the bridge to reconnect. |
| The bridge responds but measurements fail | Run `gridnet --host ADDRESS diagnose`. For `authentication_required`, [contact your provider](python.md#troubleshooting-lan-authentication). For `unavailable`, check the meter connection and try again later. |

Before sharing command output, remove addresses, network names and any identifiers. Never share Wi-Fi credentials or raw WLAN responses.
