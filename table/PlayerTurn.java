import forge.game.player.*;
import java.util.*;

/**
 * One player's turn. The table's turn number counts trips around the table: turn 3 begins with the
 * player who went first and lasts until everyone has had their third turn. An extra turn belongs to
 * the trip it interrupts. Forge counts each player's turn instead, and that count is only the id.
 */
record PlayerTurn(int id, int number, int place, boolean extra) {
  private static final Map<Integer, PlayerTurn> all =
      new HashMap<>(Map.of(0, new PlayerTurn(0, 0, 0, false)));

  /** The seat of the player who went first. */
  private static int first;

  static PlayerTurn now() {
    return of(MtgTable.game.getPhaseHandler().getTurn());
  }

  /** Works out a new turn from the active player, so ask for each one once while it is played. */
  static synchronized PlayerTurn of(int id) {
    PlayerTurn t = all.get(id);
    if (t == null) all.put(id, t = begin(id));
    return t;
  }

  private static PlayerTurn begin(int id) {
    Player p = MtgTable.game.getPhaseHandler().getPlayerTurn();
    int seat = MtgTable.seatOf(p), seats = MtgTable.SEATS.size();
    PlayerTurn last = all.get(id - 1);
    if (id == 1 || last == null) { // a test position starts later, as if no turn had been extra
      first = Math.floorMod(seat - (id - 1), seats);
      return new PlayerTurn(id, (id - 1) / seats + 1, (id - 1) % seats, false);
    }
    if (p.isExtraTurn()) return new PlayerTurn(id, last.number, last.place, true);
    int place = Math.floorMod(seat - first, seats);
    return new PlayerTurn(id, last.number + (place > last.place ? 0 : 1), place, false);
  }
}
