# Scripted checks

These drive a real table with fixed answers. No AI model is used. Run `docker compose up -d --build` in the top folder first, then run them in the container. Each takes a free port and prints PASS or FAIL.

```bash
docker compose exec table tests/all.sh    # the smoke test and every check below, one after the other
```

`all.sh` prints the output of a check only if it fails. GitHub runs it on every pull request. To run a single check:

```bash
docker compose exec -w /repo/tests table python3 loops.py 8201 swords        # also: spent, thrasios, bad, rhystic
docker compose exec -w /repo/tests table python3 takeback.py free 8202       # also: pitch, brass, cmdr, bolt, respond, land, stale, key, again, refuse, silent, nextturn
docker compose exec -w /repo/tests table python3 talk.py agree 8203          # also: refuse, time, slow, dead, limit, final, over
docker compose exec -w /repo/tests table python3 blocked.py 8204             # forbidden spells, a free mulligan, incomplete and late commands
docker compose exec -w /repo/tests table python3 choices.py 8205             # "ok" and "no" never pick a card you did not name
docker compose exec -w /repo/tests table python3 combat.py 8206              # damage to several blockers, deathtouch, trample
docker compose exec -w /repo/tests table python3 client.py 8207              # one open shell, text with @, an engine crash
docker compose exec -w /repo/tests table python3 dialogs.py 8208             # questions show and allow what Forge's own window does
docker compose exec -w /repo/tests table python3 passing.py 8209             # who is asked for priority: hold, resolve, yield, ignore, nextturn, upkeep
docker compose exec -w /repo/tests table python3 fight.py 8210               # everyone is asked once when one player answers another
```

`mk.py` and `mk2.py` write the starting positions (`*.state`).
