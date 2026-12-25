import forge.*;
import forge.game.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.player.*;
import java.util.*;

/** The engine's own controller, plus a snapshot before each spell so that it can be taken back. */
final class TakebackController extends PlayerControllerHuman {
  static Takeback.Before
      tapped; // from before the mana abilities a player has just activated by hand

  TakebackController(Game g, Player p, LobbyPlayer lp) {
    super(g, p, lp);
  }

  @Override
  public List<SpellAbility> chooseSpellAbilityToPlay() {
    List<SpellAbility> r = super.chooseSpellAbilityToPlay();
    Takeback u = Takeback.agreed;
    if (u != null) {
      Takeback.agreed = null;
      tapped = null;
      u.restore();
      return Collections.emptyList();
    }
    if (r == null) tapped = null;
    return r;
  }

  @Override
  public boolean playChosenSpellAbility(SpellAbility sa) {
    boolean mana = sa.isManaAbility(), spell = sa.isSpell() && Loop.current == null;
    Takeback.Before b = null;
    if (!mana) Takeback.last = null;
    try {
      if (mana
          ? tapped == null && Loop.current == null
          : spell && (tapped == null || !tapped.libs().equals(Takeback.libraries())))
        b = Takeback.Before.now();
      else if (spell) b = tapped;
    } catch (RuntimeException e) {
      Transcript.log("NO TAKEBACK SNAPSHOT: " + e);
    }
    if (mana) {
      if (b != null) tapped = b;
      return super.playChosenSpellAbility(sa);
    }
    int top = 0;
    for (SpellAbilityStackInstance i : MtgTable.game.getStack()) top = Math.max(top, i.getId());
    boolean ok = super.playChosenSpellAbility(sa);
    if (!ok) {
      for (Seat s : MtgTable.SEATS.values()) if (s.me == getPlayer()) s.actions.notPlayed(sa);
      return false;
    }
    tapped = null;
    if (b != null)
      for (Seat s : MtgTable.SEATS.values())
        if (s.me == getPlayer())
          for (SpellAbilityStackInstance i : MtgTable.game.getStack())
            if (i.getId() > top
                && i.isSpell()
                && i.getActivatingPlayer() == s.me
                && !i.getSourceCard().isCopiedSpell()) {
              Takeback.last = new Takeback(s, b, i);
              break;
            }
    return true;
  }
}
