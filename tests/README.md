# Scripted checks

These drive a real table with fixed answers. No AI model is used. Run `scripts/setup.sh` first, then run them from this folder. Each takes a free port and prints PASS or FAIL.

```bash
python3 loops.py 8201 swords        # also: spent, thrasios, bad, rhystic
python3 takeback.py free 8202       # also: pitch, brass, cmdr, bolt, respond, land, stale, key, again, refuse, silent, caster
python3 talk.py agree 8203          # also: refuse, time, slow, dead, limit, final, over
```

`mk.py` and `mk2.py` write the starting positions (`*.state`).
