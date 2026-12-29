import com.sun.net.httpserver.*;
import forge.*;
import forge.deck.*;
import forge.game.*;
import forge.game.player.*;
import forge.gamemodes.match.*;
import forge.gui.*;
import forge.item.*;
import forge.localinstance.properties.ForgeConstants;
import forge.localinstance.properties.ForgePreferences.FPref;
import forge.model.FModel;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.locks.LockSupport;

/**
 * Four-seat Commander table. Each seat is driven over local HTTP with a secret token and is shown
 * only what that player may see. This file starts the game and answers the HTTP requests.
 *
 * <ul>
 *   <li>{@link Seat}: one player, and the exchange between their client and the game. It has a
 *       {@link SeatDialogs} (Forge's window), {@link BoardView} (what they see), {@link
 *       LegalActions} (what they can do), {@link PassPolicy} (when they are asked) and {@link
 *       Decision} (prompts and answers).
 *   <li>{@link Talk}, {@link Deal}, {@link Takeback} and {@link Loop}: table talk, deals, takebacks
 *       and shortcuts.
 *   <li>{@link StackWatch}, {@link PlayerTurn}, {@link GameEnd}, {@link Transcript} and {@link
 *       CardText}: engine events, the turn number, the result, the log files, and cards as text.
 * </ul>
 *
 * <p>Threads: the engine has its own, each seat has one that runs {@link Seat#pump}, and each HTTP
 * request has one. They meet in {@link Seat}'s lock and {@link Talk#LOCK}. Take Talk.LOCK first.
 */
public class MtgTable {
  static final Map<String, Seat> SEATS = new LinkedHashMap<>(); // token -> seat
  static volatile Game game;
  static long seatTimeoutMs = Long.getLong("seatTimeoutMs", 25 * 60_000L);
  static int maxTurns = 1000;

  /** A player's number at the table, 1 to 4. P1 goes first. */
  static int seatOf(Player p) {
    return MtgTable.game.getRegisteredPlayers().indexOf(p) + 1;
  }

  /** The player with this number, 1 to 4. */
  static Player player(int seat) {
    return MtgTable.game.getRegisteredPlayers().get(seat - 1);
  }

  static int seatOf(PlayerView p) {
    for (Player q : MtgTable.game.getRegisteredPlayers())
      if (q.getId() == p.getId()) return seatOf(q);
    return 0;
  }

  static Deck deck(Path f) throws IOException {
    Deck d = new Deck(f.getParent().getFileName().toString());
    DeckSection s = DeckSection.Main;
    for (String l : Files.readAllLines(f)) {
      l = l.trim();
      if (l.isEmpty() || l.startsWith("#")) continue;
      if (l.equals("[Commander]")) {
        s = DeckSection.Commander;
        continue;
      }
      if (l.equals("[Main]")) {
        s = DeckSection.Main;
        continue;
      }
      int n = Integer.parseInt(l.substring(0, l.indexOf(' ')));
      PaperCard c = FModel.getMagicDb().getCommonCards().getCard(l.substring(l.indexOf(' ') + 1));
      if (c == null) throw new IOException("Unknown card " + l);
      d.getOrCreate(s).add(c, n);
    }
    return d;
  }

  /**
   * Arguments: port outDir decksDir deck:name:token x4 (seat order). A deck is a folder of
   * decksDir, or the full path of a list.
   */
  public static void main(String[] a) throws Exception {
    if (a.length == 4 && a[3].startsWith("@")) {
      Path sf = Path.of(a[3].substring(1));
      List<String> z = new ArrayList<>(List.of(a[0], a[1], a[2]));
      z.addAll(Files.readAllLines(sf));
      Files.delete(sf);
      a = z.toArray(new String[0]);
    }
    int port = Integer.parseInt(a[0]);
    Transcript.out = Path.of(a[1]);
    Files.createDirectories(Transcript.out);
    Path dd = Path.of(a[2]);
    if (System.getProperty("maxTurns") != null) maxTurns = Integer.getInteger("maxTurns");
    GuiBase.setInterface(new GuiDesktop());
    // Forge stops if another table creates one of its folders at the same moment. This does not.
    for (String folder : ForgeConstants.PROFILE_DIRS) Files.createDirectories(Path.of(folder));
    FModel.initialize(
        null,
        p -> {
          p.setPref(FPref.LOAD_CARD_SCRIPTS_LAZILY, true);
          p.setPref(FPref.UI_LANGUAGE, "en-US");
          p.setPref(FPref.UI_ENABLE_SOUNDS, false);
          p.setPref(FPref.UI_ENABLE_MUSIC, false);
          p.setPref(
              FPref.UI_UNDO_MODE, forge.localinstance.properties.ForgeConstants.UNDO_MODE_OFF);
          p.setPref(FPref.UI_RECORD_REPLAYS, false);
          p.setPref(FPref.UI_SELECT_FROM_CARD_DISPLAYS, false);
          p.setPref(FPref.UI_SHOW_ACTIONABLE_HIGHLIGHTS, true);
          p.setPref(FPref.YIELD_AVAILABLE_ACTIONS_BUDGET_MS, "1");
          p.setPref(FPref.PLAYER_NAME, "table");
          return null;
        });
    List<RegisteredPlayer> ps = new ArrayList<>();
    Map<RegisteredPlayer, forge.gui.interfaces.IGuiGame> guis = new LinkedHashMap<>();
    int i = 0;
    for (int k = 3; k < a.length; k++) {
      String[] x = a[k].split(":");
      Seat s = new Seat(++i, x[1]);
      RegisteredPlayer rp =
          RegisteredPlayer.forCommander(
                  deck((x[0].startsWith("/") ? Path.of(x[0]) : dd.resolve(x[0] + "/main.txt"))))
              .setPlayer(new TakebackPlayer(s.name()));
      ps.add(rp);
      guis.put(rp, s.gui);
      SEATS.put(x[2], s);
    }
    HostedMatch hm = new HostedMatch();
    GameRules r = new GameRules(GameType.Commander);
    r.setGamesPerMatch(1);
    r.setManaBurn(false);
    r.setAppliedVariants(EnumSet.of(GameType.Commander));
    CountDownLatch done = new CountDownLatch(1);
    hm.setEndGameHook(done::countDown);
    // For test positions only. Never set for real games. Forge calls the players p0 to p3 there.
    if (System.getProperty("devState") != null) {
      List<String> dl = Files.readAllLines(Path.of(System.getProperty("devState")));
      hm.setStartGameHook(() -> {
        GameState gs = new GameState();
        gs.parse(dl);
        gs.applyToGame(hm.getGame());
      });
    }
    HttpServer h =
        HttpServer.create(new InetSocketAddress(System.getProperty("bind", "127.0.0.1"), port), 0);
    h.setExecutor(Executors.newCachedThreadPool());
    h.createContext("/", MtgTable::http);
    h.start();
    // The game thread inherits its random source from this thread, so a seed set anywhere earlier
    // does not reach the game.
    FThreads.invokeInEdtLater(() -> {
      if (Long.getLong("seed") != null)
        forge.util.MyRandom.setRandom(new Random(Long.getLong("seed")));
      hm.startMatch(r, EnumSet.of(GameType.Commander), ps, guis, null);
      game = hm.getGame();
      game.subscribeToEvents(new StackWatch());
      // For tests only: a slow machine, on which Forge shows each prompt this long after opening
      // it.
      int stall = Integer.getInteger("devStallMs", 0);
      for (Seat s : SEATS.values()) {
        if (stall > 0)
          s.pc
              .getInputQueue()
              .addObserver((q, x) -> LockSupport.parkNanos(TimeUnit.MILLISECONDS.toNanos(stall)));
        Thread t = new Thread(s::pump, "seat" + s.idx);
        t.setDaemon(true);
        t.start();
      }
    });
    System.out.println("table open");
    String fault = "";
    while (!done.await(100, TimeUnit.MILLISECONDS)) {
      try {
        Talk.tick();
        if (GameEnd.over == null && game != null) Deal.expire();
        GameEnd.enforceTimeLimit();
        if (GameEnd.over == null && game != null && PlayerTurn.now().number() > maxTurns)
          GameEnd.draw("Draw by turn limit", "The game reached the turn limit.");
      } catch (RuntimeException e) {
        if (!fault.equals("" + e)) {
          Transcript.log("HARNESS ERROR in the table's clock: " + e);
          e.printStackTrace();
        }
        fault = "" + e;
      }
      if (GameEnd.over == null
          && StackWatch.gameThread != null
          && !StackWatch.gameThread.isAlive()
          && !done.await(1, TimeUnit.SECONDS)) {
        Transcript.log("HARNESS ERROR: the engine stopped. The error is in stdout.txt.");
        GameEnd.abort("an engine error");
      }
      if (GameEnd.over != null) break;
    }
    GameEnd.fromEngine();
    GameEnd.write();
    Thread.sleep(Long.getLong("linger", 3600_000L));
    System.exit(0);
  }

  private static List<String> lines(String body) {
    return Arrays.stream(body.split("\n")).map(String::trim).filter(t -> !t.isEmpty()).toList();
  }

  /**
   * How long wait, act and say may block, from "?wait_ms=" in the address, for clients whose own
   * limit on a call is short.
   */
  static long waitMs(HttpExchange x) {
    String query = x.getRequestURI().getRawQuery();
    for (String part : query == null ? new String[0] : query.split("&")) {
      if (!part.startsWith("wait_ms=")) continue;
      try {
        long ms = Long.parseLong(part.substring("wait_ms=".length()));
        return Math.max(500, Math.min(ms, Seat.WAIT_MS));
      } catch (NumberFormatException e) {
        break;
      }
    }
    return Seat.WAIT_MS;
  }

  /**
   * Answers /TOKEN/wait, note, table, card or concede, and /TOKEN/act/CODE or say/CODE. See {@link
   * #waitMs} for the option of wait, act and say.
   */
  static void http(HttpExchange x) throws IOException {
    String resp;
    String[] p = x.getRequestURI().getPath().split("/", -1);
    String cmd = p.length > 2 ? p[2] : "";
    String code = p.length > 3 ? p[3] : "";
    Seat s = SEATS.get(p[1]);
    long wait = waitMs(x);
    try {
      String body = new String(x.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
      if (s == null) resp = "Unknown token.\n";
      else if (GameEnd.over == null && (game == null || s.me == null) && !cmd.equals("card")) {
        Thread.sleep(3000);
        resp = "STILL WAITING: the table is being set up. Run wait again.\n";
      } else
        resp =
            switch (cmd) {
              case "wait" -> s.await(wait);
              case "act" -> s.act(code, lines(body), wait);
              case "say" -> Talk.say(s, code, lines(body), wait);
              case "note" -> {
                Transcript.log("P" + s.idx + " REASON: " + CardText.clean(body));
                yield "Noted (private).\n";
              }
              case "table" ->
                  GameEnd.over != null || s.conceding
                      ? s.await(0)
                      : s.deciding() ? s.view.board() : "Not your decision; run wait.\n";
              case "concede" -> s.concede(body);
              case "card" -> {
                PaperCard c = FModel.getMagicDb().getCommonCards().getCard(body.trim());
                yield c == null
                    ? "No such card.\n"
                    : c.getName()
                        + " "
                        + c.getRules().getManaCost()
                        + " | "
                        + c.getRules().getType()
                        + " | "
                        + CardText.oracle(c.getRules())
                        + "\n";
              }
              default ->
                  "Unknown command \""
                      + cmd
                      + "\". Use wait, act, say, note, table, card or concede after your token.\n";
            };
    } catch (Throwable t) {
      t.printStackTrace();
      resp = "Server error: " + t + "\n";
    }
    byte[] b = resp.getBytes(StandardCharsets.UTF_8);
    x.sendResponseHeaders(200, b.length);
    x.getResponseBody().write(b);
    x.close();
  }
}
