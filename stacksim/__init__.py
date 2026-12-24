"""stack-sim: the deployable stations in real time over a simulated medium.

`docs/reference/prd_stack_sim_2026-11-08.md`. Evidence class `stack-sim` (`docs/RESULTS.md`): real software,
clock and CPU; no radio, sound card or RF. Depends on `channel_sim` (the noise convention) and nothing in
`arq` / `modem`, so a station process sees only a stand-in `sounddevice` (:mod:`stacksim.netsd`).
"""
