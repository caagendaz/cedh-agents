#!/usr/bin/env python3
"""draw.py GAME...: for each game, draw four of the six decks and their seats at random, the decks with the fewest games first; append to league/seating.csv."""
import random, sys, pathlib
F=pathlib.Path(__file__).resolve().parent.parent/'league/seating.csv'; D=['blue-farm','kinnan','rog-si','rog-thras','winota','yuriko']
if not F.exists(): F.write_text('game,seat1,seat2,seat3,seat4,sits_out\n')
r=random.SystemRandom()
for g in sys.argv[1:]:
    rows=F.read_text().splitlines()[1:]
    if any(l.startswith(g+',') for l in rows): sys.exit(f'game {g} already drawn')
    n={d:sum(d in l.split(',')[1:5] for l in rows) for d in D}
    s=sorted(D,key=lambda d:(n[d],r.random()))[:4]; r.shuffle(s); out='+'.join(d for d in D if d not in s)
    with F.open('a') as f: f.write(','.join([g,*s,out])+'\n')
    print(g,*s,'| sits out:',out)
