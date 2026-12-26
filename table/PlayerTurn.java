import forge.game.player.*;
import java.util.*;

/**
 * One player's turn. The table's turn number counts trips around the table: turn 3 begins with the
 * player who went first and lasts until everyone has had their third turn. An extra turn belongs to
 * the trip it interrupts. Forge counts each player's turn instead, and that count is only the id.
 * extra is 0, or 1 for the first extra turn of this trip, 2 for the second and so on.
 */
record PlayerTurn(int id, int number, int place, int extra) {
  private static final Map<Integer, PlayerTurn> all =
      new HashMap<>(Map.of(0, new PlayerTurn(0, 0, 0, 0)));

  /** The seat of the player who went first. */
  private static int first;

  static synchronized PlayerTurn now() {
    int id = MtgTable.game.getPhaseHandler().getTurn();
    PlayerTurn t = all.get(id);
    if (t == null) all.put(id, t = begin(id));
    return t;
  }

  /** The current turn or an earlier one, by Forge's count. */
  static synchronized PlayerTurn of(int id) {
    now(); // Forge logs a turn just before StackWatch hears of it
    return Objects.requireNonNull(all.get(id), "no turn " + id);
  }

  private static PlayerTurn begin(int id) {
    Player p = MtgTable.game.getPhaseHandler().getPlayerTurn();
    int seat = MtgTable.seatOf(p), seats = MtgTable.SEATS.size();
    PlayerTurn last = all.get(id - 1);
    if (id == 1 || last == null) { // a test position starts later, as if no turn had been extra
      first = Math.floorMod(seat - (id - 1), seats);
      return new PlayerTurn(id, (id - 1) / seats + 1, (id - 1) % seats, 0);
    }
    if (p.isExtraTurn()) {
      long before =
          all.values().stream().filter(t -> t.number == last.number && t.extra > 0).count();
      return new PlayerTurn(id, last.number, last.place, (int) before + 1);
    }
    int place = Math.floorMod(seat - first, seats);
    return new PlayerTurn(id, last.number + (place > last.place ? 0 : 1), place, 0);
  }
}
