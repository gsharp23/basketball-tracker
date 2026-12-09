# When Ubuntu loses the Google Drive letter (/mnt/g: "No such device")

*This page is for the copy that runs inside Ubuntu (WSL). The Windows copy (C:\HoopsTracker) uses the Drive
folder directly, as Google Drive for desktop shows it (G:\My Drive\Hoops Tracker): nothing is mounted, and
none of this applies to it.*

Google Drive for desktop sometimes restarts. Windows still has G:, but Ubuntu's link to it (/mnt/g) dies, and
the dashboard says Drive is not connected. Remounting needs root. Three ways, easiest first.

## 1. From Windows, no password (works today)

WSL lets Windows run a command as Ubuntu's root user without a password (the Hoops Tracker shortcut already
does this for the data drive). In Windows PowerShell:

    wsl.exe -d Ubuntu -u root -e sh -c "umount -l /mnt/g; mount -t drvfs G: /mnt/g"

## 2. From Ubuntu with a narrow sudoers rule (optional, one-time set-up)

This lets user gshar run exactly these two commands with sudo and no password; nothing else changes.
Run once in the Ubuntu terminal (it asks for your password this one time):

    printf '%s\n' 'gshar ALL=(root) NOPASSWD: /usr/bin/umount -l /mnt/g, /usr/bin/mount -t drvfs G\: /mnt/g' | sudo tee /etc/sudoers.d/hoops-drive >/dev/null
    sudo chmod 0440 /etc/sudoers.d/hoops-drive
    sudo visudo -cf /etc/sudoers.d/hoops-drive

(The colon in `G\:` must be escaped in sudoers.) Check it: `sudo -n -l | grep mnt/g`. Then, any time:

    python src/remount_drive.py            # checks /mnt/g and remounts only if it is dead
    python src/remount_drive.py --check    # check only

To remove the rule: `sudo rm /etc/sudoers.d/hoops-drive`.

## 3. The old way

    sudo umount -l /mnt/g && sudo mount -t drvfs G: /mnt/g     (asks for your password)

Not done yet (needs Claude Code time, which hit its limit): a one-click "Reconnect Drive" button on the
dashboard's Drive card that runs src/remount_drive.py when the sudoers rule is installed.
