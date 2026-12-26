import forge.*;
import forge.card.*;
import forge.game.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.player.*;
import java.util.*;
import java.util.function.*;

/**
 * The engine's own controller, plus a snapshot before each spell so that it can be taken back, the
 * targets a copy already has, and the color a player names for a mana source.
 */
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

  /**
   * A copy keeps its targets unless the player picks new ones. Forge does not say which those are,
   * and suggests the top of the stack instead, so the prompt has to name them.
   */
  @Override
  public TargetChoices chooseNewTargetsFor(
      SpellAbility sa, Predicate<GameObject> filter, boolean optional) {
    if (!optional || !sa.getRootAbility().isCopied())
      return super.chooseNewTargetsFor(sa, filter, optional);
    for (Seat s : MtgTable.SEATS.values())
      if (s.me == getPlayer()) {
        s.decision.copyTargets = CardText.targets(sa);
        try {
          return super.chooseNewTargetsFor(sa, filter, optional);
        } finally {
          s.decision.copyTargets = "";
        }
      }
    return super.chooseNewTargetsFor(sa, filter, optional);
  }

  /**
   * Where Forge would pick the color of a source's mana by itself, the color that the player named
   * after the source goes first.
   */
  @Override
  public byte chooseColor(String message, SpellAbility sa, ColorSet colors) {
    if (sa != null && colors.countColors() == 1)
      for (Seat s : MtgTable.SEATS.values())
        if (s.me == getPlayer()) {
          byte c = s.decision.colorOf(sa);
          if (c != 0) return c;
        }
    return super.chooseColor(message, sa, colors);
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
