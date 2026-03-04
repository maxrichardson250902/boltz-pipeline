# boltz-pipeline

File watcher that monitors a CopyParty folder for FASTA files,
runs Boltz predictions on the 3090 via SSH, and returns results.

Drop a `.fasta` file → get structure predictions back automatically.

## How it works

1. `watcher.py` monitors the inbox folder for `.fasta` / `.fa` / `.faa` files
2. New file detected → wakes 3090 via Wake-on-LAN
3. FASTA copied to 3090 over SSH
4. `boltz predict` runs on the GPU
5. Results rsync'd back into the results folder
6. 3090 idles and shuts itself down (via the idle-shutdown systemd service)

## Install

```bash
git clone https://github.com/yourname/boltz-pipeline ~/services/boltz-pipeline
cd ~/services/boltz-pipeline

# Install dependencies
pip3 install watchdog --break-system-packages
sudo apt install wakeonlan rsync openssh-client
```

### Configure watcher.py

Edit the `CONFIG` block at the top of `watcher.py`:

```python
CONFIG = {
    "inbox":        "/path/to/copyparty/inbox",
    "results":      "/path/to/copyparty/results",
    "logs":         "/home/max/boltz-pipeline/logs",
    "pc_mac":       "AA:BB:CC:DD:EE:FF",
    "pc_ip":        "192.168.1.XXX",
    "pc_user":      "max",
    ...
}
```

Or set environment variables instead (see `.env.example`).

### SSH key (passwordless access to 3090)

```bash
ssh-keygen -t ed25519 -f ~/.ssh/boltz_key -N ""
ssh-copy-id -i ~/.ssh/boltz_key max@192.168.1.XXX
```

### Create working directory on 3090

```bash
ssh max@192.168.1.XXX "mkdir -p ~/boltz-jobs"
```

### Install as systemd service (auto-start on boot)

```bash
# Edit boltz-watcher.service first — update User= and paths
sudo cp boltz-watcher.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable boltz-watcher
sudo systemctl start boltz-watcher
```

Check it's running:
```bash
sudo systemctl status boltz-watcher
journalctl -u boltz-watcher -f
```

## Manual submission

```bash
python3 submit.py /path/to/protein.fasta
```

## Results structure

```
results/
└── 20260304_142301_myprotein/
    ├── DONE.txt          ← appears when complete
    ├── ERROR.txt         ← appears if something failed
    └── predictions/
        └── myprotein/
            └── myprotein_model_0.cif
```

## Update

```bash
git pull
sudo systemctl restart boltz-watcher
```

## Note on Boltz PATH

Boltz must be accessible in non-interactive SSH sessions on the 3090.
If using conda, add this to `~/.bashrc` on the 3090:
```bash
source ~/miniconda3/etc/profile.d/conda.sh
conda activate boltz
```
