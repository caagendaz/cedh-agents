def w(
    name,
    p0hand,
    p0lib,
    lives,
    p0play="Underground Sea;Volcanic Island;Tropical Island;Swamp;Swamp;Island;Island;Sol Ring",
):
    L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
    H = [
        p0hand,
        "Force of Will;Swords to Plowshares;Silence",
        "Pact of Negation;Lightning Bolt",
        "Snuff Out;Ad Nauseam",
    ]
    for i in range(4):
        L += [
            f"p{i}life={lives[i]}",
            f"p{i}battlefield=" + (p0play if i == 0 else "Command Tower;City of Brass"),
            f"p{i}hand={H[i]}",
            f"p{i}graveyard=",
            f"p{i}library=" + (p0lib if i == 0 else ";".join(["Island"] * 20)),
        ]
    open(name + ".state", "w").write("\n".join(L) + "\n")


F = ";".join(["Island"] * 20)
w("draw", "Underworld Breach;Sol Ring", F, [40] * 4)
w("win", "Thassa's Oracle;Sol Ring", "Island", [40] * 4)
w("kill", "Exsanguinate;Sol Ring", F, [40, 40, 2, 2])
