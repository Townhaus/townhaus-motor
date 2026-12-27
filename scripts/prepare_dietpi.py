#!/usr/bin/env python3
"""Configure the boot files on a freshly flashed DietPi card."""

import argparse
import getpass
import re
import shlex
import subprocess
from pathlib import Path


def set_assignments(text, settings):
    for name, value in settings.items():
        pattern = rf"^[ \t]*#?[ \t]*{re.escape(name)}=.*$"
        text, matches = re.subn(pattern, lambda _: f"{name}={value}", text, flags=re.M)
        if matches != 1:
            raise ValueError(f"Expected one {name} setting in the DietPi image")
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("boot", type=Path, help="mounted DietPi boot volume")
    parser.add_argument("--ssh-key", type=Path, required=True, help="SSH public key file")
    parser.add_argument("--hostname", default="bmw-recorder")
    parser.add_argument("--wifi-country", default="US")
    args = parser.parse_args()

    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", args.hostname):
        parser.error("--hostname must be a lowercase DNS label")
    if not re.fullmatch(r"[A-Z]{2}", args.wifi_country):
        parser.error("--wifi-country must be a two-letter uppercase country code")

    config_path = args.boot / "dietpi.txt"
    wifi_path = args.boot / "dietpi-wifi.txt"
    try:
        config = config_path.read_text(encoding="utf-8")
        wifi = wifi_path.read_text(encoding="utf-8")
        public_key = args.ssh_key.read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"(?:ssh-|ecdsa-|sk-)[^\s]+ [A-Za-z0-9+/=]+(?: [^\r\n]*)?", public_key):
            raise ValueError("--ssh-key must contain one OpenSSH public key")
        if subprocess.run(
            ["ssh-keygen", "-lf", str(args.ssh_key)], capture_output=True, check=False
        ).returncode:
            raise ValueError("ssh-keygen could not read the public key")

        ssid = input("2.4 GHz Wi-Fi SSID: ")
        wifi_key = getpass.getpass("Wi-Fi passphrase: ")
        console_password = getpass.getpass("New DietPi console password (16+ letters or digits): ")
        if not 1 <= len(ssid.encode("utf-8")) <= 32 or not ssid.isprintable():
            raise ValueError("SSID must contain 1 to 32 UTF-8 bytes of printable text")
        if not re.fullmatch(r"[ -~]{8,63}", wifi_key):
            raise ValueError("Wi-Fi passphrase must contain 8 to 63 printable ASCII characters")
        if not re.fullmatch(r"[A-Za-z0-9]{16,100}", console_password):
            raise ValueError("DietPi console password must contain 16 to 100 letters or digits")

        config = set_assignments(config, {
            "AUTO_SETUP_GLOBAL_PASSWORD": console_password,
            "AUTO_SETUP_NET_HOSTNAME": args.hostname,
            "AUTO_SETUP_NET_ETHERNET_ENABLED": "0",
            "AUTO_SETUP_NET_WIFI_ENABLED": "1",
            "AUTO_SETUP_NET_WIFI_COUNTRY_CODE": args.wifi_country,
            "AUTO_SETUP_NET_USESTATIC": "0",
            "AUTO_SETUP_AUTOMATED": "1",
            "AUTO_SETUP_APT_INSTALLS": "avahi-daemon",
            "AUTO_SETUP_SSH_SERVER_INDEX": "-1",
            "AUTO_SETUP_SSH_PUBKEY": public_key,
            "SOFTWARE_DISABLE_SSH_PASSWORD_LOGINS": "1",
            "CONFIG_SERIAL_CONSOLE_ENABLE": "0",
            "SURVEY_OPTED_IN": "0",
        })
        wifi = set_assignments(wifi, {
            "aWIFI_SSID[0]": shlex.quote(ssid),
            "aWIFI_KEY[0]": shlex.quote(wifi_key),
        })

        # Prepare both files before replacing either original on the boot volume.
        for path, contents in ((wifi_path, wifi), (config_path, config)):
            path.with_suffix(".tmp").write_text(contents, encoding="utf-8")
        for path in (wifi_path, config_path):
            path.with_suffix(".tmp").replace(path)
    except (OSError, ValueError, EOFError) as error:
        parser.error(str(error))

    print(f"Prepared DietPi boot files for {args.hostname}. Eject the card before booting the Pi.")


if __name__ == "__main__":
    main()
