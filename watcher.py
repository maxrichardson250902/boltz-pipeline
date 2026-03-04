#!/usr/bin/env python3
"""
boltz-pipeline: watches a folder for FASTA files, runs Boltz on the 3090, returns results.

Setup:
  1. Edit CONFIG below with your actual values
  2. Run: pip3 install watchdog --break-system-packages
  3. Set up passwordless SSH to your 3090: ssh-copy-id user@3090-ip
  4. Install wakeonlan: sudo apt install wakeonlan
  5. Copy this file to ~/boltz-pipeline/watcher.py
  6. Install the systemd service (see boltz-watcher.service)
"""

import time
import subprocess
import shutil
import logging
import socket
from pathlib import Path
from datetime import datetime
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

# ── CONFIG ────────────────────────────────────────────────────────────────────

CONFIG = {
    # Folder to watch for incoming FASTA files (must be accessible via CopyParty)
    "inbox":        "/path/to/copyparty/inbox",

    # Folder where results will appear (must be accessible via CopyParty)
    "results":      "/path/to/copyparty/results",

    # Folder for logs and job state
    "logs":         "/home/max/boltz-pipeline/logs",

    # 3090 PC details
    "pc_mac":       "AA:BB:CC:DD:EE:FF",   # MAC address for Wake-on-LAN
    "pc_ip":        "192.168.1.XXX",        # Local IP of 3090 PC
    "pc_user":      "max",                  # SSH username on 3090
    "pc_ssh_port":  22,

    # Boltz settings on the 3090
    "boltz_workdir": "/home/max/boltz-jobs", # Working directory on 3090

    # How long to wait for 3090 to boot (seconds)
    "boot_timeout": 120,

    # How long to wait for Boltz job (seconds) — 30 min default
    "job_timeout":  1800,
}

# ── Logging ───────────────────────────────────────────────────────────────────

Path(CONFIG["logs"]).mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(f"{CONFIG['logs']}/pipeline.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

# ── Helpers ───────────────────────────────────────────────────────────────────

def wake_pc():
    """Send WoL magic packet to the 3090."""
    log.info(f"Sending Wake-on-LAN to {CONFIG['pc_mac']}...")
    subprocess.run(["wakeonlan", CONFIG["pc_mac"]], check=True)

def wait_for_ssh(timeout=120):
    """Poll until SSH port is open on the 3090."""
    log.info(f"Waiting for {CONFIG['pc_ip']} to come online...")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((CONFIG["pc_ip"], CONFIG["pc_ssh_port"]), timeout=3):
                log.info("3090 is online.")
                return True
        except (OSError, ConnectionRefusedError):
            time.sleep(5)
    return False

def ssh(cmd, check=True):
    """Run a command on the 3090 via SSH."""
    full = [
        "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", "ConnectTimeout=10",
        "-p", str(CONFIG["pc_ssh_port"]),
        f"{CONFIG['pc_user']}@{CONFIG['pc_ip']}",
        cmd
    ]
    log.info(f"SSH: {cmd}")
    return subprocess.run(full, capture_output=True, text=True, check=check)

def scp_to(local, remote):
    """Copy a file to the 3090."""
    cmd = [
        "scp", "-P", str(CONFIG["pc_ssh_port"]),
        "-o", "StrictHostKeyChecking=no",
        str(local),
        f"{CONFIG['pc_user']}@{CONFIG['pc_ip']}:{remote}"
    ]
    subprocess.run(cmd, check=True)

def rsync_from(remote_dir, local_dir):
    """Sync results from 3090 back to the server."""
    cmd = [
        "rsync", "-avz",
        "-e", f"ssh -p {CONFIG['pc_ssh_port']} -o StrictHostKeyChecking=no",
        f"{CONFIG['pc_user']}@{CONFIG['pc_ip']}:{remote_dir}/",
        str(local_dir) + "/"
    ]
    subprocess.run(cmd, check=True)

# ── Pipeline ──────────────────────────────────────────────────────────────────

def run_pipeline(fasta_path: Path):
    """Full pipeline: wake → transfer → predict → retrieve → notify."""
    job_id   = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + fasta_path.stem
    results  = Path(CONFIG["results"]) / job_id
    remote   = f"{CONFIG['boltz_workdir']}/{job_id}"
    results.mkdir(parents=True, exist_ok=True)

    log.info(f"=== Starting job {job_id} for {fasta_path.name} ===")

    try:
        # 1. Wake the 3090
        wake_pc()
        if not wait_for_ssh(CONFIG["boot_timeout"]):
            raise TimeoutError("3090 did not come online in time")

        # Give SSH daemon a moment to fully settle
        time.sleep(5)

        # 2. Set up remote job directory
        ssh(f"mkdir -p {remote}")

        # 3. Copy FASTA to 3090
        log.info("Copying FASTA to 3090...")
        scp_to(fasta_path, f"{remote}/{fasta_path.name}")

        # 4. Run Boltz
        log.info("Running Boltz prediction...")
        boltz_cmd = (
            f"cd {remote} && "
            f"boltz predict {fasta_path.name} "
            f"--out_dir {remote}/output "
            f"--accelerator gpu "
            f"--devices 1"
        )
        result = ssh(boltz_cmd)
        if result.returncode != 0:
            raise RuntimeError(f"Boltz failed:\n{result.stderr}")
        log.info("Boltz prediction complete.")

        # 5. Sync results back
        log.info("Retrieving results...")
        rsync_from(f"{remote}/output", results)

        # 6. Write a simple status file so user knows it's done
        (results / "DONE.txt").write_text(
            f"Job: {job_id}\n"
            f"Input: {fasta_path.name}\n"
            f"Completed: {datetime.now().isoformat()}\n"
        )

        # 7. Clean up remote job dir
        ssh(f"rm -rf {remote}", check=False)

        log.info(f"=== Job {job_id} complete. Results at: {results} ===")

    except Exception as e:
        log.error(f"Pipeline failed for {fasta_path.name}: {e}")
        (results / "ERROR.txt").write_text(str(e))

    finally:
        # Move processed FASTA out of inbox to avoid re-triggering
        done_dir = Path(CONFIG["inbox"]) / ".processed"
        done_dir.mkdir(exist_ok=True)
        try:
            shutil.move(str(fasta_path), done_dir / fasta_path.name)
        except Exception:
            pass

# ── File watcher ──────────────────────────────────────────────────────────────

FASTA_EXTENSIONS = {".fasta", ".fa", ".faa"}

class FastaHandler(FileSystemEventHandler):
    def on_created(self, event):
        if event.is_directory:
            return
        path = Path(event.src_path)
        if path.suffix.lower() in FASTA_EXTENSIONS:
            # Brief wait to ensure file is fully written
            time.sleep(2)
            log.info(f"New FASTA detected: {path.name}")
            run_pipeline(path)

# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    inbox = Path(CONFIG["inbox"])
    inbox.mkdir(parents=True, exist_ok=True)
    Path(CONFIG["results"]).mkdir(parents=True, exist_ok=True)

    log.info(f"Boltz pipeline watcher started.")
    log.info(f"Watching: {inbox}")
    log.info(f"Results:  {CONFIG['results']}")

    observer = Observer()
    observer.schedule(FastaHandler(), str(inbox), recursive=False)
    observer.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()
