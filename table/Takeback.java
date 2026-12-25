import forge.game.*;
import forge.game.card.*;
import forge.game.phase.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.undo.*;
import forge.game.zone.*;
import java.util.*;
import java.util.concurrent.*;

/**
 * The last spell cast, for as long as its caster can still take it back: it is on the stack with
 * nothing above it but triggers, nobody has cast or activated anything since, nothing has resolved,
 * and no library has changed. The game is restored in place from a snapshot made just before the
 * cast. If the caster tapped mana by hand for it, the snapshot is from before that.
 */
final class Takeback {
  /** The spell that can be taken back now, and the one whose caster has agreed to do so. */
  static volatile Takeback last, agreed;

  /** Cards already taken back, as turn|card number. */
  static final Set<String> done = ConcurrentHashMap.newKeySet();

  final Seat caster;
  final GameMemento before;
  final int si, cardId, turn;
  final String card, libs;
  final Set<Integer> asked = ConcurrentHashMap.newKeySet(),
      prompted = ConcurrentHashMap.newKeySet();
  final Map<Seat, Object[]> modes = new HashMap<>();

  Takeback(Seat s, Before b, SpellAbilityStackInstance i) {
    caster = s;
    before = b.m;
    libs = b.libs;
    si = i.getId();
    card = i.getSourceCard().getName();
    cardId = i.getSourceCard().getId();
    turn = MtgTable.game.getPhaseHandler().getTurn();
    for (Seat q : MtgTable.SEATS.values())
      modes.put(q, new Object[] {q.mode, q.modePhase, q.modeTurn, q.stackMark});
  }

  record Before(GameMemento m, String libs) {
    static Before now() {
      return new Before(GameMemento.capture(MtgTable.game), libraries());
    }
  }

  static String libraries() {
    StringBuilder b = new StringBuilder();
    for (Player p : MtgTable.game.getRegisteredPlayers()) {
      for (Card c : p.getCardsIn(ZoneType.Library)) b.append(c.getId()).append(',');
      b.append(';');
    }
    return b.toString();
  }

  /**
   * True if the spell targets this player, or a spell, ability or permanent of theirs. They are
   * then asked once even with nothing to cast, so that they can speak up.
   */
  boolean hits(Seat s) {
    try {
      for (SpellAbilityStackInstance i : MtgTable.game.getStack())
        if (i.getId() == si)
          for (TargetChoices t : i.getSpellAbility().getAllTargetChoices())
            for (GameObject o : t)
              if (o == s.me
                  || o instanceof Card c && c.getController() == s.me
                  || o instanceof SpellAbility a && a.getActivatingPlayer() == s.me) return true;
    } catch (RuntimeException e) {
    }
    return false;
  }

  /** Why this player cannot ask for the last spell to be taken back now, or null if they can. */
  static String whyNot(Seat s) {
    Takeback t = last;
    if (t == null || Loop.current != null)
      return "no spell can be taken back now. It must be the last thing anyone cast or activated,"
          + " and nothing may have resolved since";
    if (t.caster == s) return "it is your own spell. Another player has to ask you to take it back";
    if (!t.caster.me.isInGame()) return "its caster is out of the game";
    if (done.contains(t.turn + "|" + t.cardId))
      return t.card + " was already taken back once this turn";
    if (t.asked.contains(s.idx))
      return "you have already asked for " + t.card + " to be taken back";
    try {
      boolean there = false;
      for (SpellAbilityStackInstance i : MtgTable.game.getStack()) {
        if (i.getId() == t.si) {
          there = true;
          break;
        }
        if (!i.isTrigger()) break;
      }
      if (!there) return "somebody has already responded to " + t.card;
      if (!libraries().equals(t.libs)) return "a library has changed since " + t.card + " was cast";
    } catch (RuntimeException e) {
      return "the stack is changing";
    }
    return null;
  }

  /** Game thread. */
  void restore() {
    if (Boolean.getBoolean("checkTakeback")) {
      before.restore();
      Transcript.log(
          "TAKEBACK CHECK "
              + before.diff(GameMemento.capture(MtgTable.game))
              + " "
              + before.problems);
    }
    long t0 = System.nanoTime();
    boolean ok =
        MtgTable.game
            .getUndoManager()
            .rollbackTo(
                MtgTable.game, new UndoManager.Mark(before, MtgTable.game.getGameLog().size()));
    long ms = (System.nanoTime() - t0) / 1_000_000;
    last = null;
    done.add(turn + "|" + cardId);
    for (Seat q : MtgTable.SEATS.values()) {
      Object[] m = modes.get(q);
      q.keyAsked.removeIf(k -> k.endsWith("|" + card));
      if (q != caster) {
        q.mode = (String) m[0];
        q.modePhase = (PhaseType) m[1];
        q.modeTurn = (int) m[2];
        q.stackMark = (int) m[3];
      }
    }
    synchronized (caster.mon) {
      caster.queue.clear();
      caster.mode = "";
      caster.ignored.clear();
      caster.mustAsk = true;
    }
    Transcript.log(
        (ok ? "" : "HARNESS ERROR: ")
            + "TAKEBACK of "
            + card
            + " by P"
            + caster.idx
            + (ok ? " restored in " : " was not clean, ")
            + ms
            + " ms");
  }
}
