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
            + MtgTable.game.getPhaseHandler().getTurn()
            + ".\nThis game has no result. Tell the person who runs the league.\n";
    end(t, t);
  }

  /** Ends the game as a draw, unless the engine has already decided it. */
  static void draw(String how, String detail) {
    if (MtgTable.game.isGameOver()) return;
    int tn = MtgTable.game.getPhaseHandler().getTurn();
    String s =
        how
            + ". Turn "
            + (called != 0 ? Math.min(tn, finalTurn) : tn)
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
   * turn and there are no additional turns. If time is called in the end step, the next turn is the
   * final one. Without a winner by the end of the final turn, or 20 minutes after the call, it is a
   * draw.
   */
  private static final long LIMIT_MS = Long.getLong("timeLimitMs", 80 * 60_000L),
      OVERTIME_MS = Long.getLong("overtimeMs", 20 * 60_000L);

  private static long gameStart, called;
  private static int finalTurn;

  static void enforceTimeLimit() {
    Game g = MtgTable.game;
    if (over != null || g == null || g.isGameOver()) return;
    long now = System.currentTimeMillis();
    if (gameStart == 0) gameStart = now;
    int turn = g.getPhaseHandler().getTurn();
    if (called == 0 && now - gameStart >= LIMIT_MS) {
      called = now;
      PhaseType p = g.getPhaseHandler().getPhase();
      finalTurn =
          Math.max(1, turn + (p == PhaseType.END_OF_TURN || p == PhaseType.CLEANUP ? 1 : 0));
      synchronized (Talk.LOCK) {
        Talk.line(
            null,
            "TIME IS CALLED. "
                + (finalTurn == turn ? "This is the final turn" : "The next turn is the final turn")
                + ": there are no additional turns, extra turns included. If nobody has won when"
                + " turn "
                + finalTurn
                + " ends, the game is a draw.");
      }
    }
    if (called != 0 && (turn > finalTurn || now - called >= OVERTIME_MS))
      draw(
          "Draw by time limit",
          turn > finalTurn
              ? "Time was called and nobody won by the end of the final turn."
              : "Time was called and the final turn was not finished 20 minutes later.");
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
      for (Seat q : MtgTable.SEATS.values()) if (q.deckName.equals(wn)) win = q.idx;
      s.append(o.isDraw() ? "Draw." : "Winner: " + (wn == null ? "?" : wn))
          .append(" Turn ")
          .append(MtgTable.game.getPhaseHandler().getTurn())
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
            + "LAST TURN, public log:\n"
            + (last.length() > 14000 ? "  ...\n" + last.substring(last.length() - 14000) : last));
  }

  /** Writes game.log and result.txt. */
  static void write() throws IOException {
    Files.write(
        Transcript.out.resolve("game.log"),
        MtgTable.game.getGameLog().getAllEntries().stream()
            .map(e -> e.type() + ": " + CardText.clean(e.message()))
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
              + "\n");
    Files.writeString(Transcript.out.resolve("result.txt"), st);
    Transcript.log("GAME OVER " + st);
    System.out.println(st);
  }
}
