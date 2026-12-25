# builds test positions from the real decklists
import os

D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/league/decks/"


def deck(n):
    r = []
    for l in open(D + n + ".txt"):
        l = l.strip()
        if l and l[0].isdigit():
            k, c = l.split(" ", 1)
            r += [c] * int(k)
    return r


def pos(name, seat0, play, hand, gy, opphand, mana=""):
    names = ["rog-thras", "blue-farm", "rog-si", "yuriko"]
    L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
    for i, n in enumerate(names):
        d = deck(n)

        def take(cs, d=d):
            for c in cs:
                b = c.split("|")[0]
                if b in d:
                    d.remove(b)
            return cs

        if i == 0:
            p, h, g = take(play), take(hand), take(gy)
        else:
            h = take(opphand[i - 1])
            p = take(
                ["Command Tower", "City of Brass"]
                if n != "rog-si"
                else ["Command Tower", "Mana Confluence"]
            )
            g = []
        L += [
            f"p{i}life=40",
            f"p{i}battlefield=" + ";".join(p),
            f"p{i}hand=" + ";".join(h),
            f"p{i}graveyard=" + ";".join(g),
            f"p{i}library=" + ";".join(d),
        ]
    if mana:
        L.append("p0manapool=" + mana)
    open(name + ".state", "w").write("\n".join(L) + "\n")


O = [
    ["Force of Will", "Swords to Plowshares"],
    ["Pact of Negation", "Lightning Bolt"],
    ["Force of Will", "Snuff Out"],
]
# Eternal Witness + Snap with Tropical Island and Gaea's Cradle, then Brain Freeze
pos(
    "snap",
    0,
    [
        "Tropical Island",
        "Gaea's Cradle",
        "Magus of the Candelabra",
        "Birds of Paradise",
        "Thrasios, Triton Hero",
        "Llanowar Elves",
        "Badgermole Cub",
    ],
    ["Eternal Witness", "Brain Freeze"],
    ["Snap"],
    O,
)
# Oboro Breezecaller
pos(
    "breeze",
    0,
    [
        "Oboro Breezecaller",
        "Gaea's Cradle",
        "Talon Gates of Madara",
        "Tropical Island",
        "Birds of Paradise",
        "Thrasios, Triton Hero",
        "Llanowar Elves",
        "Badgermole Cub",
        "Magus of the Candelabra",
        "Delighted Halfling",
    ],
    ["Brain Freeze"],
    [],
    O,
)
# Underworld Breach + Lion's Eye Diamond + Brain Freeze
pos(
    "breach",
    0,
    ["Underworld Breach", "Volcanic Island", "Tropical Island"],
    ["Lion's Eye Diamond", "Brain Freeze"],
    [
        "Force of Will",
        "Misty Rainforest",
        "Polluted Delta",
        "Snap",
        "Gamble",
        "Island",
        "Chain of Vapor",
    ],
    O,
)
