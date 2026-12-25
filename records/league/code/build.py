#!/usr/bin/env python3
"""build.py: results.csv + notebooks -> page/data.json"""
import csv, json, pathlib, datetime
L=pathlib.Path('/mnt/project-files/league'); R=L/'results.csv'; D=['blue-farm','kinnan','rog-si','rog-thras','winota','yuriko']
games=[]
if R.exists():
    for r in csv.DictReader(R.open()): games.append(dict(game=r['game'],seats=[r[f'seat{i}'] for i in '1234'],winner=r['winner'],how=r['how']))
pil=json.loads((L/'pilots.json').read_text())
t=datetime.datetime.utcnow()-datetime.timedelta(hours=8)
out=dict(updated=t.strftime('%b %-d, %-I:%M %p Pacific'),games=games,pilots=pil,notebooks={d:(L/'notebooks'/f'{d}.md').read_text() for d in D})
pathlib.Path('/home/user/league/page/data.json').write_text(json.dumps(out,ensure_ascii=False)); print(len(games),'games')
