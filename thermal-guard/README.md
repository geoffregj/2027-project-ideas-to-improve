# Thermal guard

Powers the machine off if the CPU stays at or above 90 °C for 120 seconds.

```bash
python3 thermal_guard.py --dry-run     # test first, never powers off
sudo python3 thermal_guard.py --limit 90 --seconds 120
```

## Start at boot (systemd)
```bash
sudo cp thermal_guard.py /usr/local/bin/
sudo cp thermal-guard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now thermal-guard
journalctl -u thermal-guard -f
```
