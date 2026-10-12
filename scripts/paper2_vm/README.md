# Paper 2 collection VM

The long-running Paper 2 measurements (Base Sepolia observers, about 7 days;
availability monitor, 6 weeks) ran on one small Google Compute Engine VM so
that no laptop had to stay awake. This folder is how that VM was set up.

| File | Purpose |
|---|---|
| `setup.sh` | on the VM: Python environment with the pinned packages, directories |
| `meridian-base.service`, `meridian-monitor.service` | the two jobs under systemd: restart on failure or reboot, resume where they stopped |
| `meridian-backup.service`, `meridian-backup.timer` | hourly copy of `results/paper2/raw` and the logs to a Cloud Storage bucket |
| `install.sh` | on the VM: fills in user, paths and bucket, installs and starts the units |

Jobs: `python -m experiments.measure.collect run-base` and `run-monitor`
(counts, URLs and intervals from the locked registration and amendment 1).
Credentials: only the Base Sepolia test-wallet key, at `~/.meridian/base_sepolia_test.key`
(mode 600), referenced by `~/.meridian/env`; it is never in the repository.

Health check from another machine:

```bash
gcloud compute ssh <vm> --zone <zone> --command \
  'cd ~/meridian && .venv/bin/python -m experiments.measure.collect status && cat results/paper2/logs/*.heartbeat.json'
```
