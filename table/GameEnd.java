import forge.game.*;
import forge.game.phase.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.stream.*;

/** The result of the game, the time limit, and the files written at the end. */
final class GameEnd {
  static volatile String over, summary;

  /** Ends the game. Only the first result counts. */
  static synchronized void end(String result, String text) {
    if (over != null) return;
    summary = result;
    over = text + Deal.summary();
  }

  /** Ends the game without a result, because it cannot go on. */
  static void abort(String why) {
    String t =
        "Aborted by "
            + why
            + ". Turn "
            + PlayerTurn.now().number()
            + ".\nThis game has no result. Tell the person who runs the league.\n";
    end(t, t);
  }

  /** Ends the game as a draw, unless the engine has already decided it. */
  static void draw(String how, String detail) {
    if (MtgTable.game.isGameOver()) return;
    int id = PlayerTurn.now().id();
    String s =
        how
            + ". Turn "
            + PlayerTurn.of(called != 0 ? Math.min(id, lastId) : id).number()
            + ".\n"
            + detail
            + "\n"
            + outcomes(-1);
    end(s, s);
  }

  /**
   * One line per seat for the results. win is the winning seat, or -1 for a draw, which counts as a
   * draw for all four seats, those already knocked out included.
   */
  private static String outcomes(int win) {
    return MtgTable.SEATS.values().stream()
        .map(s ->
            "OUTCOME P"
                + s.idx
                + " "
                + s.deckName
                + ": "
                + (s.idx == win ? "win" : win < 0 ? "draw" : "loss")
                + "\n")
        .collect(Collectors.joining());
  }

  /**
   * Time limit as in TopDeck's rules (MTRA 2.4): when time is called the active player finishes the
   * turn and there are no additional turns. If time is called in the end step, the next player's
   * turn is the last one. Without a winner by the end of it, or 20 minutes after the call, it is a
   * draw.
   */
  private static final long LIMIT_MS = Long.getLong("timeLimitMs", 80 * 60_000L),
      OVERTIME_MS = Long.getLong("overtimeMs", 20 * 60_000L);

  private static long gameStart, called;

  /** The {@link PlayerTurn} after which the game is a draw. */
  private static int lastId;

  static void enforceTimeLimit() {
    Game g = MtgTable.game;
    if (over != null || g == null || g.isGameOver()) return;
    long now = System.currentTimeMillis();
    if (gameStart == 0) gameStart = now;
    int id = PlayerTurn.now().id();
    if (called == 0 && now - gameStart >= LIMIT_MS) {
      called = now;
      PhaseType p = g.getPhaseHandler().getPhase();
      lastId = Math.max(1, id + (p == PhaseType.END_OF_TURN || p == PhaseType.CLEANUP ? 1 : 0));
      synchronized (Talk.LOCK) {
        Talk.line(
            null,
            "TIME IS CALLED. "
                + (lastId == id
                    ? "P" + MtgTable.seatOf(g.getPhaseHandler().getPlayerTurn()) + "'s turn"
                    : "The next player's turn")
                + " is the last one. Nobody gets another, extra turns included. If nobody has won"
                + " when it ends, the game is a draw.");
      }
    }
    if (called != 0 && (id > lastId || now - called >= OVERTIME_MS))
      draw(
          "Draw by time limit",
          id > lastId
              ? "Time was called and nobody won by the end of the last player's turn."
              : "Time was called and the last player's turn was not finished 20 minutes later.");
  }

  /** Takes the result from the engine, unless the table has already ended the game. */
  static void fromEngine() {
    if (over != null) return;
    GameOutcome o = MtgTable.game.getOutcome();
    StringBuilder s = new StringBuilder();
    if (o != null) {
      String wn =
          o.isDraw() || o.getWinningLobbyPlayer() == null
              ? null
              : o.getWinningLobbyPlayer().getName();
      int win = -1;
      for (Seat q : MtgTable.SEATS.values()) if (q.name().equals(wn)) win = q.idx;
      s.append(o.isDraw() ? "Draw." : "Winner: " + (wn == null ? "?" : wn))
          .append(" Turn ")
          .append(PlayerTurn.now().number())
          .append(".\n");
      for (String x : o.getOutcomeStrings()) s.append(x).append("\n");
      s.append(outcomes(o.isDraw() ? -1 : win));
    }
    List<GameLogEntry> gl = MtgTable.game.getGameLog().getAllEntries();
    int from = 0;
    for (int q = 0; q < gl.size(); q++) if (gl.get(q).type() == GameLogEntryType.TURN) from = q;
    String last = CardText.squash(gl.subList(from, gl.size()));
    end(
        s.toString(),
        s
            + "THE LAST PLAYER'S TURN, public log:\n"
            + (last.length() > 14000 ? "  ...\n" + last.substring(last.length() - 14000) : last));
  }

  /** Writes game.log and result.txt. */
  static void write() throws IOException {
    Files.write(
        Transcript.out.resolve("game.log"),
        MtgTable.game.getGameLog().getAllEntries().stream()
            .filter(e -> !CardText.isForgeTurnTotal(e))
            .map(e -> e.type() + ": " + CardText.line(e))
            .toList());
    StringBuilder st = new StringBuilder(summary).append("\n");
    for (Seat s : MtgTable.SEATS.values())
      st.append(
          "P"
              + s.idx
              + " "
              + s.deckName
              + ": decisions "
              + s.decision.shown
              + ", tokens executed "
              + s.answers
              + ", timeouts "
              + s.timeouts
              + (s.conceding ? ", conceded" : "")
              + "\n");
    // finish.sh and the checks read result.txt as soon as it is there, so it appears whole.
    Path part = Transcript.out.resolve("result.txt.part");
    Files.writeString(part, st);
    Files.move(part, Transcript.out.resolve("result.txt"), StandardCopyOption.ATOMIC_MOVE);
    Transcript.log("GAME OVER " + st);
    System.out.println(st);
  }
}
