# Townhaus Motor

Townhaus Motor is a local-first trip recorder for a BMW wagon. The initial hardware is an original Raspberry Pi Zero W, a Beitian BE-880 GNSS receiver, and a Vgate vLinker BM+ Bluetooth OBD adapter. See the [engineering spec](townhaus-motor-spec.md) for the recorder and homelab design.

The [printable enclosure](enclosure/README.md) holds the Pi and BE-880 together with the antenna facing up. Print the fit pieces before the full case.

## Explore recorded rides on your Mac

Install the local map library once, then start the viewer with the downloaded logs.

```sh
npm ci --prefix viewer
python3 viewer/serve.py ~/Downloads/drive-*.jsonl
```

Open [the local viewer](http://127.0.0.1:8765/). The ride selector follows the order of the file arguments and opens the last one by default. Click the timeline or a raw reading to locate that time on the route. Filter the table by sensor or search the original records. Missing OBD values appear as gaps in the charts and as `null` in the table.

The server listens only on the Mac's loopback address and serves only the named files. The route works offline. **Show streets** requests OpenStreetMap tiles for the visible area after confirmation. Stop the server with Ctrl+C.

GPS distance integrates RMC speed over time and skips gaps longer than four seconds. Moving time counts intervals above 1 km/h. Vehicle readings show the last available value for each sensor.

## Automatic uploads to Townhaus

The Beelink service runs behind Caddy at `https://motor.home.arpa/`. It uses the existing internal Caddy CA and an AdGuard DNS rewrite. The viewer username is `motor`. The private password lives in `~/.config/townhaus-motor/viewer.password` on the deployment Mac.

Open **All rides** to compare completed recordings by date, duration, GPS distance and OBD readings. **Delete** moves a recording to `rides/.trash/` on the server. Use **Trash** to restore it. The Pi retains its original log and upload receipt.

The recorder sends 256 KiB chunks over HTTPS while the Pi is online. It resumes from the acknowledged byte offset and publishes the file only after the recorder releases its lock and both copies have the same SHA-256 digest. Interrupted files can be uploaded on the next boot. A `.synced` receipt stays next to the original file. The background uploader never holds up shutdown.

To install the uploader, put the device's `upload.key` and the Caddy root certificate `ca.crt` in `~/.config/townhaus-motor/` on the control machine. Run the pairing deployment with the Pi online and idle.

```sh
ansible-playbook -i ansible/inventory.ini ansible/provision.yml --tags pairing
```

The service reads the files from `/etc/townhaus-motor/` on the Pi. Check progress with `journalctl -u townhaus-pairing`. To import completed logs from a Mac, run `python3 scripts/sync_rides.py --config ~/.config/townhaus-motor ~/Downloads/drive-*.jsonl`.

The [Beelink Compose service](viewer/compose.yaml) expects `app/` containing the viewer files and Leaflet assets, a writable `rides/` directory and a private `auth.json` with SHA-256 hashes of the complete Basic and Bearer authorization headers under `viewer` and `upload`. Keep credentials and ride files outside Git.

## Prepare the microSD card

Flash the DietPi **Raspberry Pi 1/Zero (1) ARMv6** image. In Raspberry Pi Imager, choose **Use custom** and select `DietPi_RPi1-ARMv6-Trixie.img.xz`. Select the microSD card by capacity and skip Imager's OS customization. Remount the boot volume and run this from the project directory on your Mac. Use the volume name shown under `/Volumes` and the public key you use for SSH.

```sh
python3 scripts/prepare_dietpi.py "/Volumes/NO NAME" --ssh-key ~/.ssh/id_ed25519.pub
```

The script prompts for the 2.4 GHz Wi-Fi SSID, WPA passphrase, and a password for local console access. It writes the credentials to the card, so keep the boot files off Git. The defaults are `bmw-recorder` and Wi-Fi country `US`. Override them with `--hostname` and `--wifi-country`. See the [DietPi images](https://dietpi.com/docs/hardware/#raspberry-pi) and [first-boot automation docs](https://dietpi.com/docs/usage/#how-to-do-an-automatic-base-installation-at-first-boot-dietpi-automation).

Eject the card, boot the Pi on bench power, and let DietPi finish initial setup with internet access. It can reboot during setup. The bootstrap installs Avahi for `bmw-recorder.local` at the end of first boot. If the hostname is unavailable, use the DHCP address for the first SSH login. If the image starts setup on first login, leave that session open until it finishes.

For **Raspberry Pi OS Lite 32-bit**, set the hostname, user, home Wi-Fi and SSH public key in Raspberry Pi Imager. Set `ansible_user` in the inventory to the user created in Imager. Pass `-K` if that user's `sudo` prompts for a password. [Raspberry Pi Imager documentation](https://www.raspberrypi.com/documentation/computers/imager.html)

## Provision over SSH

```sh
cp -n ansible/inventory.ini.example ansible/inventory.ini
# Edit ansible_host if the Pi uses another hostname or if you need its DHCP address.
ansible-playbook -i ansible/inventory.ini ansible/provision.yml
```

The playbook installs Python serial support and BlueZ, enables the GPIO UART with the serial console disabled, and enables onboard Bluetooth. Run it a second time to check that a fresh configuration makes no further changes. Reboot the Pi to apply the firmware and kernel settings, then run the separate hardware checks.

```sh
ansible -i ansible/inventory.ini vehicle_recorder -b -m ansible.builtin.reboot
ansible-playbook -i ansible/inventory.ini ansible/provision.yml --tags verify
```

## Check the peripherals

- **BE-880.** Power down before wiring. Connect `V` to Pi physical pin 2 (5 V) and `G` to pin 6 (ground). Connect `T` to physical pin 10 (GPIO15/RX) once its 3.3 V compatibility is confirmed or through a suitable level shifter. On the Pi, run `python3 -m serial.tools.miniterm /dev/serial0 115200`. If the data is garbled, try `38400`, which some kits document as the default. Look for readable NMEA outdoors, then check for a valid fix. Exit miniterm with `Ctrl+]`. [Beitian BE-880 specifications](https://www.beitian.com/en/sys-pd/515.html) · [Board pinout and kit defaults](https://manuals.plus/ae/1005005352164522)
- **vLinker BM+.** With the BMW awake and BimmerLink disconnected, run `bluetoothctl --timeout 15 scan on` on the Pi. Look for `vLinker BM-Android` or the iOS BLE advertisement. Discovery is the first check. Pairing, read-only PID polling, and sleep testing follow on the car. [Vgate BM+ documentation](https://www.vgatemall.com/products-detail/i-15/)

## Pair the vLinker BM+ and capture a drive

### Pair and record from your phone

The Pi runs a local control page at `http://bmw-recorder.local:8080/`. Use it on trusted home Wi-Fi. To get the private link on your Mac, run this once and open it on your phone. Keep the link private. The key after the `#` grants access to recording, downloads, Bluetooth setup and shutdown.

```sh
ssh root@bmw-recorder.local 'printf "http://bmw-recorder.local:8080/#"; cat /var/lib/townhaus-pairing/token; echo'
```

1. Park within range of home Wi-Fi. Plug in the BM+, switch on the ignition, disconnect BimmerLink and power up the Pi.
2. Open **Bluetooth setup**, tap **Scan for vLinker**, then tap your adapter. The page handles the default PIN, checks the Bluetooth bond and looks up the serial channel. If the adapter was already paired, it skips pairing.
3. With the engine running while parked, tap **Check engine RPM**. This takes one reading and closes the connection.

4. After pairing and on each boot, the Pi checks for the saved adapter. With no saved adapter, **Start GPS-only drive** records the route alone. Recording continues outside Wi-Fi range.
5. Once parked at home, reopen the page while the Pi has power. Tap **Download last drive** after the ride saves. **Stop and save** ends the session early and disables automatic resumption until you start again or restart the service.
6. To power off, tap **Shut down Pi** and confirm. This stops and saves an active drive before requesting poweroff. Wait for the green LED to go out before unplugging. To boot again, cycle power. Download before shutting down if you want the file immediately.

The Pi saves the address and channel in `/var/lib/townhaus-pairing/adapter.json` and the drive files under `/var/lib/townhaus-pairing/drives/`. Each drive gets a new file. The phone page shows the latest one. Stop automatic recording before using the SSH workflow so the two recorders don't compete for the sensors.

### Automatic trips and parking

While parked with the ignition on, tap **Test BMW odometer** on the main phone page. During recording, wait for an RPM reading first. The recorder sends one read-only `22 30 16` request on its existing connection. To test the body controller too, park, tap **Stop and save**, then **Test both BMW mileage queries**. The second request targets FEM_BODY at address 40 with the candidate identifier `22 17 00`. The page shows the raw responses. Tap **Start drive** to resume recording. Compare the unverified result with the dashboard before and after a drive. The test expects a three-byte kilometer value after `62 30 16`. It does not add a mileage reading to the trip log.

On boot the Pi tries the paired vLinker for up to 30 seconds. A valid OBD capability response selects **car mode** and starts a log. Without a reply it stays awake in **home mode**, with no automatic shutdown or empty desk logs. GPS movement starts a log and retries OBD. A successful reply then switches to car mode. Bluetooth loss alone never triggers shutdown. The phone page displays the current mode.

The recorder closes the log after 90 seconds without engine RPM, vehicle speed or sustained GPS movement. A timeout or three consecutive missing RPM replies pauses OBD polling. Two consecutive valid GPS speed reports at or above 3 knots (about 3.5 mph) trigger a reconnect and open a new log if parked. A garage without GPS reception can delay resumption. An abrupt power cut can still interrupt a log before the timer expires.

The default keeps the Pi awake while parked so it can detect the next departure on battery power. For an outlet that reliably cycles off and on, set `PARKED_POWEROFF_SECONDS` in a systemd override for `townhaus-pairing.service` to a positive number of seconds **after the ride saves**. For example, 30 requests shutdown after about two minutes of inactivity. A halted Pi needs a power cycle to restart. Leave the value at 0 on a battery.

To redeploy just the page on an already provisioned Pi, run `ansible-playbook -i ansible/inventory.ini ansible/provision.yml --tags pairing`.

### 1. Pair over SSH while parked (alternative)

Park within range of home Wi-Fi. Plug in the BM+, switch the ignition on, disconnect BimmerLink on your phone, and power up the Pi. From your Mac, connect to the Pi and start BlueZ's interactive Bluetooth tool.

```sh
ssh root@bmw-recorder.local
bluetoothctl
```

At the `bluetoothctl` prompt, run these commands one at a time to scan for Bluetooth Classic devices.

```text
power on
agent KeyboardDisplay
default-agent
scan bredr
```

Wait for `vLinker BM-Android` or `vLinker BM`. Copy its Bluetooth address and replace `AA:BB:CC:DD:EE:FF` throughout this guide. Enter `1234` if prompted for a PIN. Pair once, then reuse the address for future drives. [Vgate pairing instructions](https://www.vgatemall.com/products-detail/i-15/) · [BlueZ command reference](https://manpages.debian.org/trixie/bluez/bluetoothctl.1.en.html)

```text
pair AA:BB:CC:DD:EE:FF
info AA:BB:CC:DD:EE:FF
scan off
quit
```

Check for `Paired: yes` and a `Serial Port` service in the `info` output. If you only see `vLinker BM-iOS` or the Serial Port service is missing, save the output for troubleshooting. The script needs Bluetooth Classic SPP for OBD. For GPS alone, skip pairing and omit both OBD options below.

### 2. Find the channel and start recording

Back at the Pi shell, look for the RFCOMM `Channel` under `Serial Port`. Use that number in place of the example channel `1`. [BlueZ SDP tool reference](https://manpages.debian.org/bookworm/bluez/sdptool.1.en.html)

```sh
sdptool search --bdaddr AA:BB:CC:DD:EE:FF SP
```

The capture script is already installed at `/root/capture_drive.py` on the DietPi recorder. For a fresh installation, copy it from the project directory on your Mac before connecting over SSH.

```sh
ssh root@bmw-recorder.local 'cat > ~/capture_drive.py' < scripts/capture_drive.py
```

On Raspberry Pi OS, substitute your SSH user and use `sudo` for `systemd-run` and `systemctl stop`. Read the capture file with `sudo cat` because the service creates it with root-only permissions.

Start the capture while parked with the engine running and the receiver in view of the sky. Close miniterm first so the recorder has exclusive use of the GNSS port. Add `--baud 38400` if that is what worked in the bench test.

```sh
systemd-run --unit=townhaus-drive --collect /usr/bin/python3 "$HOME/capture_drive.py" \
  /var/tmp/townhaus-drive-01.jsonl --obd-address AA:BB:CC:DD:EE:FF --channel 1
tail -f /var/tmp/townhaus-drive-01.jsonl
```

Before leaving, look for a `gps` row with `"fix_valid": true` and an `obd` row with a plausible idle `engine_rpm` value. Press **Ctrl+C** to stop watching the log. The service keeps recording after SSH disconnects and the Pi leaves home Wi-Fi.

The file stores timestamped RMC/GGA sentences and supported OBD readings. The `supported_pids` event lists the readings the car advertises. In addition to RPM, speed, coolant and oil temperatures, fuel level and control-module voltage, the recorder checks engine runtime (1F, seconds), ambient temperature (46, °C), odometer (A6, km), and engine fuel rate (5E, L/h or 9D, g/s). The recorder logs sensor errors and keeps the other stream running. Use a new filename for each attempt.

Per-wheel tire pressure, 12 V battery state of charge, service mileage remaining and dashboard miles to empty need BMW-specific diagnostics. Check iDrive and the available live values in BimmerLink to identify what this car exposes. [BMW F31 vehicle electronics and power management](https://bmwrepairguide.com/virtual-library/technical-training/ST1301-F31-Complete-Vehicle.pdf) · [BimmerLink live data](https://bimmerlink.app/)

### 3. Save the drive

Once safely parked at home, run these commands from your Mac while the Pi still has power. If the outlet cuts power first, copy the file after the next boot. An abrupt cutoff can lose the last few seconds or leave an incomplete final line.

```sh
ssh root@bmw-recorder.local 'systemctl stop townhaus-drive.service'
ssh root@bmw-recorder.local 'cat /var/tmp/townhaus-drive-01.jsonl' > ~/Downloads/townhaus-drive-01.jsonl
```

The capture contains location history. Keep it out of Git.
