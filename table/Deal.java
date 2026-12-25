import java.util.*;
import java.util.concurrent.*;
import java.util.stream.*;

/**
 * A deal between players: terms in their own words, until the end of a game turn. The table shows
 * it to them and says when it ends. It never enforces it, because the terms are only text to it.
 */
final class Deal {
  /** How many turns a deal lasts if the offer does not say, and at most. */
  static final int USUAL = 4, MOST = 12;

  private static final List<Deal> all = new CopyOnWriteArrayList<>();

  private final Set<Seat> parties;
  private final String terms;
  private final int from = turn(), until;
  private volatile boolean ended;

  private Deal(Set<Seat> parties, String terms, int until) {
    this.parties = parties;
    this.terms = terms;
    this.until = until;
  }

  static int turn() {
    return MtgTable.game.getPhaseHandler().getTurn();
  }

  /** Everyone has agreed. Call with Talk.LOCK held. */
  static void made(Set<Seat> parties, String terms, int until) {
    all.add(new Deal(parties, terms, until));
    Talk.line(
        null,
        "DEAL between "
            + Talk.who(parties)
            + " until the end of turn "
            + until
            + ": \""
            + terms
            + "\". The table records it but does not enforce it.");
  }

  /** Announces deals that are over: their turn has ended, or a player in them is out. */
  static void expire() {
    for (Deal d : all) {
      if (d.ended) continue;
      List<Seat> out = d.parties.stream().filter(s -> !s.me.isInGame()).toList();
      if (turn() <= d.until && out.isEmpty()) continue;
      synchronized (Talk.LOCK) {
        d.ended = true;
        Talk.line(
            null,
            "DEAL ENDED between "
                + Talk.who(d.parties)
                + (out.isEmpty() ? "" : ", because " + Talk.who(out) + " is out of the game")
                + ": \""
                + d.terms
                + "\".");
      }
    }
  }

  /** The deals this player is in now, for their prompts. */
  static String reminder(Seat s) {
    return all.stream()
        .filter(d -> !d.ended && turn() <= d.until && d.parties.contains(s))
        .map(d ->
            "  Your deal with "
                + Talk.who(d.parties.stream().filter(x -> x != s).toList())
                + " until the end of turn "
                + d.until
                + ", which any of you can break: \""
                + d.terms
                + "\"\n")
        .collect(Collectors.joining());
  }

  /** All deals of the game, for the end of it, when pilots note who kept their word. */
  static String summary() {
    return all.isEmpty()
        ? ""
        : all.stream()
            .map(d ->
                "  "
                    + Talk.who(d.parties)
                    + ", turns "
                    + d.from
                    + " to "
                    + d.until
                    + ": \""
                    + d.terms
                    + "\"\n")
            .collect(Collectors.joining("", "DEALS IN THIS GAME:\n", ""));
  }
}
