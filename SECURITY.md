# Security policy

## Reporting a vulnerability

Report it privately through GitHub's private vulnerability reporting: the repository's **Security** tab, then
**Report a vulnerability**. Please do not open a public issue for it.

You will get an acknowledgement, and the fix and its disclosure are agreed with you. This is a solo project, so
expect days, not hours.

## What counts

Fractor keys a radio transmitter, so a safety defect is a security defect here. Examples:
- anything that makes a station transmit where its band plan forbids, past the antenna or callsign interlock, or on a
  dial the rig did not read back (`radio/band_plan.py`, `check_transmit`);
- PTT left keyed after the station stops or crashes;
- the console reachable from the network without its access token (it binds 127.0.0.1 by default; a LAN console
  requires the token printed at launch);
- a crafted frame or host-interface command that crashes the station or runs code (every untrusted parser is fuzzed;
  a finding there is welcome).

## Supported versions

The latest alpha only. Fractor is research code and has had no security audit.
