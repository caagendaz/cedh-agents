import forge.card.*;
import forge.card.mana.*;
import forge.game.card.*;
import forge.game.player.*;
import forge.game.zone.*;
import forge.gamemodes.match.input.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.stream.*;

/**
 * A demonstrated loop. The owner's sequence is played twice for real, with everyone getting
 * priority as usual. Then each opponent agrees to the shortcut or names the repetition after which
 * they want to act (the choice the rules give them, CR 732.2). The rest is played by the engine at
 * full speed with the agreeing players passing, so the end position is always one the engine really
 * reached.
 */
final class Loop {
  static volatile Loop current;
  private static final Set<String> spentStops = ConcurrentHashMap.newKeySet();

  private static final int MAX = 1000, SHOWN = 2;

  /**
   * How long the engine plays an agreed loop in one go. Forge works out every static ability for
   * every permanent at each step, so a loop that adds a permanent each time gets slower as it runs,
   * and with hundreds of them it would use up the game's time limit.
   */
  private static final long RUN_MS = Long.getLong("loopMs", 180_000L);

  final Seat owner;
  int count, done, base = -1, mark;
  private List<String> body;
  private String goal;
  private final Set<String> keep = new LinkedHashSet<>(), keepIds = new HashSet<>();
  final Map<Seat, Integer> votes = new ConcurrentHashMap<>();
  private final Map<Seat, String> hands = new ConcurrentHashMap<>();
  volatile boolean run, ended;
  private final Set<Seat> stoppers = ConcurrentHashMap.newKeySet();
  private int goalStart, tries; /* a prompt can appear a moment before its choices do */
  Map<String, Integer> last;
  private Map<String, Integer> d1, d2;
  private volatile long t0;

  Loop(Seat o) {
    owner = o;
  }

  /** COUNT [until GOAL] [keep NAME]... ANSWERS */
  String parse(List<String> t) {
    if (t.isEmpty() || !t.get(0).matches("\\d+"))
      return "Write loop COUNT, then optional until and keep, then the answers of one"
          + " repetition.";
    count = new java.math.BigInteger(t.get(0)).min(java.math.BigInteger.valueOf(MAX)).intValue();
    if (count <= SHOWN)
      return "A loop needs more than " + SHOWN + " repetitions. For fewer, just play it.";
    int i = 1;
    while (i + 1 < t.size() && (t.get(i).equals("until") || t.get(i).equals("keep"))) {
      if (t.get(i).equals("keep")) keep.add(t.get(i + 1).toLowerCase());
      else {
        if (goal != null) return "Use one until.";
        goal = t.get(i + 1);
      }
      i += 2;
    }
    if (goal != null && value() == null)
      return "Unknown goal '"
          + goal
          + "'. Use for example p2.library:0, p2.life:0, me.graveyard:60, mana:200, u:50,"
          + " storm:40 or 'hand:Card Name'.";
    if (goal != null && met()) return "The goal " + goal + " is already met.";
    body = Decision.times(t.subList(i, t.size()));
    if (body.isEmpty()) return "Give the answers of one repetition after the count.";
    for (String b : body)
      if (b.matches("x\\d+|loop|yield|ignore|unignore|endstep|nextturn|hold|(upkeep|watch):.*"))
        return "'" + b + "' cannot be used inside a loop.";
    java.util.regex.Matcher m =
        java.util.regex.Pattern.compile("#(\\d+)").matcher(String.join(" ", body));
    while (m.find()) keepIds.add(m.group(1));
    return null;
  }

  boolean kept(String opt) {
    String o = opt.toLowerCase();
    for (String k : keep)
      if (o.equals(k) || o.startsWith(k + " #") || o.startsWith(k + " (")) return true;
    java.util.regex.Matcher m = java.util.regex.Pattern.compile("#(\\d+)").matcher(opt);
    return m.find() && keepIds.contains(m.group(1));
  }

  List<String> first() {
    base = MtgTable.game.getStack().size();
    mark = StackWatch.othersActed(owner.idx);
    last = measure();
    Integer v = goal == null ? null : value();
    goalStart = v == null ? 0 : v;
    List<String> q = new ArrayList<>();
    for (int i = 0; i < SHOWN; i++) {
      q.addAll(body);
      q.add("\2");
    }
    return q;
  }

  // goals
  private int target() {
    return Integer.parseInt(goal.substring(goal.lastIndexOf(':') + 1));
  }

  private boolean named() {
    return goal.matches("(?i)(hand|graveyard|battlefield):\\D.*");
  }

  /**
   * Present value of what the goal counts; for a card goal, 1 if the card is there. Null if the
   * goal cannot be read.
   */
  private Integer value() {
    try {
      String g = goal.toLowerCase();
      Player me = owner.me;
      if (named()) {
        String z = g.substring(0, g.indexOf(':')), n = g.substring(g.indexOf(':') + 1).trim();
        for (Card c :
            me.getCardsIn(
                z.equals("hand")
                    ? ZoneType.Hand
                    : z.equals("graveyard") ? ZoneType.Graveyard : ZoneType.Battlefield))
          if (c.getName().equalsIgnoreCase(n)) return 1;
        return 0;
      }
      if (!g.matches("((p[0-3]|me)\\.(life|library|hand|graveyard)|mana|storm|[wubrgc]):\\d+"))
        return null;
      target();
      if (g.startsWith("mana")) return me.getManaPool().totalMana();
      if (g.startsWith("storm")) return MtgTable.game.getStack().getSpellsCastThisTurn().size();
      if (g.charAt(1) == ':')
        return me.getManaPool()
            .getAmountOfColor(
                g.charAt(0) == 'c'
                    ? (byte) ManaAtom.COLORLESS
                    : MagicColor.fromName(g.substring(0, 1)));
      Player p =
          g.startsWith("me") ? me : MtgTable.game.getRegisteredPlayers().get(g.charAt(1) - '0');
      String w = g.substring(g.indexOf('.') + 1, g.indexOf(':'));
      return w.equals("life")
          ? p.getLife()
          : p.getCardsIn(
                  w.equals("library")
                      ? ZoneType.Library
                      : w.equals("hand") ? ZoneType.Hand : ZoneType.Graveyard)
              .size();
    } catch (RuntimeException e) {
      return null;
    }
  }

  private boolean met() {
    if (goal == null) return false;
    Integer v = value();
    if (v == null) return true;
    if (named()) return v == 1;
    int t = target();
    return base < 0 ? v == t : goalStart < t ? v >= t : v <= t;
  }

  // what one repetition changes
  private Map<String, Integer> measure() {
    Map<String, Integer> m = new LinkedHashMap<>();
    var mp = owner.me.getManaPool();
    for (byte c : ManaAtom.MANATYPES)
      m.put("floating " + MagicColor.toShortString(c), mp.getAmountOfColor(c));
    m.put(
        "spells cast in this player's turn",
        MtgTable.game.getStack().getSpellsCastThisTurn().size());
    for (Player p : MtgTable.game.getRegisteredPlayers()) {
      if (!p.isInGame()) continue;
      String n = "P" + MtgTable.seatOf(p) + " ";
      m.put(n + "life", p.getLife());
      for (ZoneType z :
          new ZoneType[] {ZoneType.Library, ZoneType.Hand, ZoneType.Graveyard, ZoneType.Exile})
        m.put(n + z.name().toLowerCase(), p.getCardsIn(z).size());
      int per = 0, tap = 0, pow = 0, cnt = 0;
      for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
        per++;
        if (c.isTapped()) tap++;
        if (c.isCreature()) pow += c.getNetPower();
        for (var e : c.getCounters().entrySet()) cnt += e.getCount();
      }
      m.put(n + "permanents", per);
      m.put(n + "tapped permanents", tap);
      m.put(n + "total power", pow);
      m.put(n + "counters on permanents", cnt);
    }
    return m;
  }

  static Map<String, Integer> diff(Map<String, Integer> a, Map<String, Integer> b) {
    Map<String, Integer> r = new LinkedHashMap<>();
    b.forEach((k, v) -> {
      int d = v - a.getOrDefault(k, 0);
      if (d != 0) r.put(k, d);
    });
    return r;
  }

  static String describeChange(Map<String, Integer> d) {
    return d.isEmpty()
        ? "nothing"
        : d.entrySet().stream()
            .map(e -> e.getKey() + " " + (e.getValue() > 0 ? "+" : "") + e.getValue())
            .collect(Collectors.joining(", "));
  }

  // votes
  /** True while this player has a repetition to act in, because they stopped the loop there. */
  static boolean stopping(Seat s) {
    Loop l = current;
    return l != null && l.stoppers.contains(s);
  }

  /** An agreeing player passes only until an opponent of the owner acts. Then everyone is asked. */
  boolean passes(Seat s) {
    return run
        && !ended
        && StackWatch.othersActed(owner.idx) == mark
        && s != owner
        && !stoppers.contains(s)
        && hand(s).equals(hands.get(s));
  }

  private String hand(Seat s) {
    StringBuilder b = new StringBuilder();
    for (Card c : s.me.getCardsIn(ZoneType.Hand)) b.append(c.getId()).append(',');
    return b.toString();
  }

  private String key() {
    return owner.idx + "|" + PlayerTurn.now() + "|" + String.join(" ", body);
  }

  /**
   * A player who stopped this loop, then passed, and still holds the same cards has nothing new to
   * stop it with, and is not asked again.
   */
  private String spent(Seat s) {
    return s.idx + "|" + hand(s) + "|" + key();
  }

  void agree(Seat s, int k) {
    hands.put(s, hand(s));
    votes.put(s, k);
  }

  private String words() {
    StringBuilder s = new StringBuilder();
    for (String t : body) {
      java.util.regex.Matcher m = java.util.regex.Pattern.compile("#(\\d+)(.*)").matcher(t);
      Card c = null;
      if (m.matches())
        for (Card x : MtgTable.game.getCardsInGame())
          if (x.getId() == Integer.parseInt(m.group(1))) c = x;
      s.append(s.length() > 0 ? ", " : "")
          .append(c != null && !c.isFaceDown() ? c.getName() : "")
          .append(c != null ? " " : "")
          .append(t);
    }
    return s.toString();
  }

  private void propose() throws InterruptedException {
    String per =
        d1.equals(d2)
            ? "Each repetition changed: " + describeChange(d2)
            : "First repetition changed: "
                + describeChange(d1)
                + "\nSecond repetition changed: "
                + describeChange(d2);
    for (Seat s : MtgTable.SEATS.values()) {
      if (s == owner || !s.me.isInGame()) continue;
      if (spentStops.contains(spent(s))) {
        agree(s, Integer.MAX_VALUE);
        s.view.tell(
            "P"
                + owner.idx
                + " repeats the loop you stopped earlier in this player's turn without"
                + " acting, so you were not asked again.");
        continue;
      }
      Ask a = new Ask();
      a.text = true;
      a.opts = List.of();
      a.msg =
          owner.name()
              + " demonstrates a loop and proposes a shortcut.\nOne repetition: "
              + words()
              + "\nIt has now been done "
              + done
              + " times. "
              + per
              + "\nProposed: repeat it "
              + (goal == null
                  ? "to a total of " + count + " times."
                  : "until " + goal + ", at most " + count + " times in total.")
              + "\n"
              + "  agree = the loop runs to that point, and you pass priority throughout. You get"
              + " priority as usual afterwards.\n"
              + "  stop:K = the loop runs until it has been done K times in total (K is "
              + done
              + " or more; stop:"
              + done
              + " = now). You then get priority in the next repetition and are expected to"
              + " respond. If you do not, the loop ends there and you cannot stop it again"
              + " in this player's turn with the same hand.";
      s.gui.vote = a;
    }
    for (; ; ) {
      boolean open = false;
      for (Seat s : MtgTable.SEATS.values()) if (s.gui.vote != null) open = true;
      if (!open || GameEnd.over != null) break;
      Thread.sleep(5);
    }
    int k = stopAt();
    String who =
        k == Integer.MAX_VALUE
            ? "everyone agreed"
            : votes.entrySet().stream()
                    .filter(e -> e.getValue() == k)
                    .map(e -> "P" + e.getKey().idx)
                    .collect(Collectors.joining(", "))
                + " will act after repetition "
                + k;
    Transcript.log(
        "LOOP P"
            + owner.idx
            + " proposed "
            + (goal == null ? "" : "until " + goal + " ")
            + "max "
            + count
            + ": "
            + String.join(" ", body)
            + " | "
            + who);
    for (Seat s : MtgTable.SEATS.values()) s.view.tell("LOOP by P" + owner.idx + ": " + who + ".");
    run = true;
    t0 = System.currentTimeMillis();
  }

  /**
   * The limit is for the engine's time, so a seat that waits for its pilot while the loop runs
   * stops the clock. Run the result when the wait is over.
   */
  static Runnable stopClock() {
    Loop l = current;
    if (l == null || !l.run) return () -> {};
    long asked = System.currentTimeMillis();
    return () -> l.t0 += System.currentTimeMillis() - asked;
  }

  private int stopAt() {
    return votes.values().stream().min(Integer::compare).orElse(Integer.MAX_VALUE);
  }

  /**
   * Runs the owner's side at one prompt. True if the prompt was dealt with; false hands it back as
   * an ordinary decision.
   */
  boolean step(Input in) throws InterruptedException {
    if (StackWatch.othersActed(owner.idx) != mark) return end("an opponent acted");
    if (owner.queue.isEmpty()) return end(null);
    String t = owner.queue.peek();
    boolean prio = owner.gui.ask == null && in instanceof InputPassPriority;
    if (t.equals("\2")) {
      if (!prio) return pause(in, "your answers for one repetition do not cover this question");
      if (MtgTable.game.getStack().size() > base) {
        pass(in);
        return true;
      }
      owner.queue.poll();
      done++;
      Map<String, Integer> m = measure(), d = diff(last, m);
      last = m;
      if (done == 1) d1 = d;
      if (done == SHOWN) d2 = d;
      if (!run && done == SHOWN) {
        if (d1.isEmpty() && d2.isEmpty())
          return end("it changes nothing, so it is not a loop worth repeating");
        if (!met()) propose();
      }
      if (!stoppers.isEmpty()) {
        for (Seat s : stoppers) spentStops.add(spent(s));
        return end(
            stoppers.stream().map(s -> "P" + s.idx).sorted().collect(Collectors.joining(" and "))
                + " stopped it here but did not act");
      }
      if (met()) return end("the goal " + goal + " is reached");
      if (done >= count) return end("all repetitions are done");
      if (run && System.currentTimeMillis() - t0 >= RUN_MS)
        return end(
            "the table plays a loop for at most "
                + RUN_MS / 1000
                + " seconds in one go, and this one is slow on a board this large. The position is"
                + " as the engine reached it. P"
                + owner.idx
                + " goes on from here, and can start the loop again");
      if (run && done == stopAt())
        for (var e : votes.entrySet())
          if (e.getValue() == done) {
            stoppers.add(e.getKey());
            e.getKey().passing.askNext(); // also with nothing to cast, so that they can speak
          }
      if (run) {
        owner.queue.addAll(body);
        owner.queue.add("\2");
      }
      return true;
    }
    if (!prio || t.startsWith("\1") || t.endsWith("+")) return answer(in, t);
    boolean above = MtgTable.game.getStack().size() > base;
    switch (t) {
      case "pass":
      case "ok":
      case "none":
        owner.queue.poll();
        if (above) pass(in);
        return true;
      case "resolve":
        if (above) pass(in);
        else owner.queue.poll();
        return true;
      default:
    }
    LegalActions.Act x = owner.actions.find(t);
    if (x != null) {
      owner.queue.poll();
      owner.onEdt(() -> ((InputPassPriority) in).selectAbility(x.sa()));
      owner.waitDone();
      owner.answers++;
      if (owner.err != null) return end(owner.err);
      return true;
    }
    if (above) {
      pass(in);
      return true;
    }
    return end("'" + t + "' was not available");
  }

  private boolean answer(Input in, String t) throws InterruptedException {
    owner.queue.poll();
    String e = owner.decision.runAnswer(in, List.of(), t);
    if (e != null && tries++ < 100) {
      Thread.sleep(3);
      owner.queue.addFirst(t);
      return true;
    }
    tries = 0;
    if (e != null) {
      owner.queue.addFirst(t);
      return pause(
          in,
          "the next answer in your loop, "
              + t.replaceAll("\1.*", "")
              + ", does not fit this question");
    }
    owner.waitDone();
    owner.answers++;
    if (owner.err != null) return end(owner.err);
    return true;
  }

  /**
   * A question the loop's answers do not cover, such as a land entering along the way: the owner
   * answers it and the loop goes on.
   */
  private boolean pause(Input in, String why) throws InterruptedException {
    List<String> rest = new ArrayList<>(owner.queue);
    owner.queue.clear();
    owner.err =
        "LOOP paused in repetition "
            + (done + 1)
            + ": "
            + why
            + ". Answer it and the loop goes on, or send endloop to stop the loop here.";
    owner.publish(in, List.of());
    if (GameEnd.over != null) return true;
    if (owner.queue.peek().equals("endloop")) {
      owner.queue.clear();
      return !end("you ended it");
    }
    owner.queue.addAll(rest);
    return true;
  }

  private void pass(Input in) throws InterruptedException {
    owner.onEdt(((InputPassPriority) in)::passPriority);
    owner.waitDone();
  }

  boolean end(String why) {
    ended = true;
    Loop.current = null;
    owner.queue.clear();
    for (Seat s : MtgTable.SEATS.values()) s.gui.vote = null;
    owner.err = null;
    owner.markSequence();
    String m =
        "LOOP by P"
            + owner.idx
            + " ended after "
            + done
            + " complete repetitions: "
            + (why == null ? "stopped" : why)
            + ".";
    for (Seat s : MtgTable.SEATS.values()) s.view.tell(m);
    Transcript.log(m + (run ? " (" + (System.currentTimeMillis() - t0) + " ms)" : ""));
    return false;
  }
}
