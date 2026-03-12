"""
start_tunnel.py  —  Starts Cloudflare Tunnel + Flask together

Usage:
    python start_tunnel.py

What it does:
    1. Runs `cloudflared tunnel --url http://localhost:5000`
    2. Reads the public tunnel URL from cloudflared output (e.g. https://xyz.trycloudflare.com)
    3. Saves it to tunnel_url.txt  (Flask reads this via /api/tunnel-url)
    4. Starts Flask

Requirements:
    - cloudflared must be downloaded and placed next to this file (or in PATH)
    - Download from: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
    - Windows: cloudflared.exe    Mac/Linux: cloudflared
"""

import subprocess, threading, re, sys, os, time, signal

TUNNEL_URL_FILE = os.path.join(os.path.dirname(__file__), "tunnel_url.txt")
tunnel_url      = None
cloudflared_proc = None

# ── Detect cloudflared binary ──────────────────────────────────────────────
def find_cloudflared():
    candidates = [
        os.path.join(os.path.dirname(__file__), "cloudflared.exe"),
        os.path.join(os.path.dirname(__file__), "cloudflared"),
        "cloudflared.exe",
        "cloudflared",
    ]
    for c in candidates:
        try:
            subprocess.run([c, "--version"], capture_output=True, timeout=3)
            return c
        except Exception:
            continue
    return None


# ── Read cloudflared stderr to extract tunnel URL ─────────────────────────
def read_tunnel_output(proc):
    global tunnel_url
    url_pattern = re.compile(r"https://[a-z0-9\-]+\.trycloudflare\.com")
    for raw in proc.stderr:
        line = raw.decode("utf-8", errors="ignore").strip()
        if line:
            print(f"[cloudflared] {line}", flush=True)
        match = url_pattern.search(line)
        if match and not tunnel_url:
            tunnel_url = match.group(0)
            with open(TUNNEL_URL_FILE, "w") as f:
                f.write(tunnel_url)
            print(f"\n{'='*60}", flush=True)
            print(f"  ✅  TUNNEL READY", flush=True)
            print(f"  🌐  {tunnel_url}", flush=True)
            print(f"  📱  Students scan QR — works on ANY network!", flush=True)
            print(f"{'='*60}\n", flush=True)


# ── Main ───────────────────────────────────────────────────────────────────
def main():
    global cloudflared_proc

    # Clear old tunnel URL
    if os.path.exists(TUNNEL_URL_FILE):
        os.remove(TUNNEL_URL_FILE)

    cf = find_cloudflared()
    if not cf:
        print("\n" + "="*60)
        print("  ⚠  cloudflared NOT FOUND")
        print("  Download from:")
        print("  https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/")
        print("  Place cloudflared.exe in the backend/ folder, then re-run.")
        print("="*60 + "\n")
        print("Starting Flask WITHOUT tunnel (local-only mode)...")
        os.chdir(os.path.dirname(__file__))
        os.system(f"{sys.executable} app.py")
        return

    print(f"[tunnel] Starting cloudflared ({cf})...", flush=True)
    cloudflared_proc = subprocess.Popen(
        [cf, "tunnel", "--url", "http://localhost:5000"],
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    reader = threading.Thread(target=read_tunnel_output, args=(cloudflared_proc,), daemon=True)
    reader.start()

    print("[tunnel] Waiting for tunnel URL (up to 30 seconds)...", flush=True)
    for _ in range(30):
        if tunnel_url:
            break
        time.sleep(1)

    if not tunnel_url:
        print("[tunnel] ⚠ Tunnel URL not detected. Flask will start without tunnel URL.", flush=True)

    # Start Flask in same process
    os.chdir(os.path.dirname(__file__))
    print("[flask] Starting Flask backend...\n", flush=True)
    try:
        os.system(f"{sys.executable} app.py")
    finally:
        if cloudflared_proc:
            cloudflared_proc.terminate()

if __name__ == "__main__":
    main()
