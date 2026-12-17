# Getting a live link for the judges

The judges need a link they can open in a browser. Two ways; both need one of us to sign in (I can't do that part).

## A. Streamlit Community Cloud (free, recommended)
1. Go to https://share.streamlit.io and sign in with the GitHub account that owns `adijayaraj16-pro/driftguard-delta-exchange`.
2. **Create app** → *Deploy a public app from GitHub* → repository `adijayaraj16-pro/driftguard-delta-exchange`, branch `main`,
   main file path `dashboard/app.py`. Under *Advanced settings* pick Python 3.12.
3. *Advanced settings → Secrets*, paste (Delta **testnet read-only** key only, never a trading key):
   ```
   DELTA_API_KEY = "..."
   DELTA_API_SECRET = "..."
   ```
   Without it the app still runs on Delta's public data; only the "My Delta Demo account" position source is hidden.
4. Deploy. The link looks like `https://<name>.streamlit.app`. Paste it at the top of README.md.
   - The app reads only `data/cache/` (committed). If the build is slow because of the 1.8 GB Git LFS trade dumps, that
     is the cloner fetching them; the app does not need them.
   - A public app with a key shows that demo account's BTCUSD position to anyone with the link. Use a demo account.

## B. From the laptop at the venue (backup)
Run `START_DEMO.bat`; judges at the same Wi-Fi can open `http://<laptop-ip>:8501`
(find the IP with `ipconfig`). Streamlit already listens on the network.

## Before the demo
- Open the link once 10 minutes before (Streamlit Cloud apps sleep when idle).
- If the venue internet fails: sidebar → **Flow demo (8 steps, offline)**.
