# IT Runbook — Connecting to the Northwind VPN

## When to use the VPN

The Northwind VPN is required to reach internal systems (the warehouse
management system, the shipper portal, internal Grafana dashboards) from
outside the office network. You do not need the VPN for SaaS tools like
Slack, Google Workspace, or the People Portal.

## First-time setup

1. Download the Northwind VPN client from the IT portal at
   `it.northwind.local/vpn`. The download is signed; verify the publisher is
   "Northwind Logistics IT" before installing.
2. After installation, open the client and choose the region closest to your
   home: `us-east`, `us-west`, `eu-west`, or `ap-south`.
3. Enter your corporate username (the part of your email before the `@`) and
   the one-time password (OTP) from your hardware token. If you do not have a
   hardware token yet, file an `IT Access Request` ticket; tokens ship within
   2 business days.
4. The VPN client will perform a posture check (OS patches, disk encryption,
   antivirus). If it fails, follow the on-screen instructions; most failures
   are resolved by installing pending OS updates.

## Daily use

- The VPN auto-disconnects after 12 hours; reconnect as needed.
- Split tunneling is enabled: only `*.northwind.local` and internal IP ranges
  traverse the VPN. Other traffic uses your normal internet connection.
- Switching networks (e.g. office → home) may briefly drop the tunnel; the
  client will reconnect within ~10 seconds.

## Troubleshooting

If the client refuses to connect:

- Confirm your OTP is current (codes rotate every 30 seconds).
- Try a different region.
- Check `status.northwind.local` for outages.
- If those fail, file a `VPN Access` ticket with the diagnostic bundle from
  the client (Help → Generate Diagnostic Bundle).
