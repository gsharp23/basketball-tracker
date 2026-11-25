"""Reconnect Ubuntu's link to the Google Drive letter (/mnt/g) after Google Drive for desktop restarted.

    python src/remount_drive.py            check /mnt/g; if it is dead ("No such device"), remount it
    python src/remount_drive.py --check    only check; exit code 0 = healthy, 1 = dead or missing

Remounting needs root. This never asks for a password: it uses "sudo -n", which works only when the narrow
sudoers rule in docs/drive_mount.md is installed, and otherwise stops with the one command to run instead.
From Windows no password is needed at all (see docs/drive_mount.md).
"""
import argparse
import os
import subprocess
import sys

MOUNT_POINT = "/mnt/g"
LETTER = "G:"
FOLDER = os.path.join(MOUNT_POINT, "My Drive", "Hoops Tracker")
UMOUNT = ["/usr/bin/umount", "-l", MOUNT_POINT]
MOUNT = ["/usr/bin/mount", "-t", "drvfs", LETTER, MOUNT_POINT]
WINDOWS_COMMAND = f'wsl.exe -d Ubuntu -u root -e sh -c "umount -l {MOUNT_POINT}; mount -t drvfs {LETTER} {MOUNT_POINT}"'


def healthy():
    """(True, words) when the Hoops Tracker folder in Drive can be listed, else (False, why)."""
    try:
        os.listdir(FOLDER)
        return True, f"Drive is connected: {FOLDER}"
    except OSError as why:
        if getattr(why, "errno", None) == 19:
            return False, f"{MOUNT_POINT} lost its link to {LETTER} (No such device)."
        return False, f"{FOLDER} cannot be read: {why.strerror or why}."


def remount():
    """Remount with sudo -n. Returns (ok, words)."""
    for command in (UMOUNT, MOUNT):
        result = subprocess.run(["sudo", "-n", *command], capture_output=True, text=True)
        if result.returncode != 0 and command is MOUNT:
            words = (result.stderr or "").strip()
            if "password" in words.lower():
                return False, ("Remounting needs the sudoers rule from docs/drive_mount.md, which is not installed. "
                               f"Run this in Windows PowerShell instead (no password):  {WINDOWS_COMMAND}")
            return False, f"The remount did not work: {words or 'no reason given'}"
    ok, words = healthy()
    return ok, ("Drive reconnected. " + words) if ok else ("Remounted, but still not readable: " + words)


def main():
    parser = argparse.ArgumentParser(description="Check and reconnect Ubuntu's Google Drive link (/mnt/g).")
    parser.add_argument("--check", action="store_true", help="only check, do not remount")
    args = parser.parse_args()
    ok, words = healthy()
    if ok or args.check:
        print(words)
        return 0 if ok else 1
    print(words + " Reconnecting...")
    ok, words = remount()
    print(words)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
