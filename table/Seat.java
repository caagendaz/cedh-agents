import forge.game.*;
import forge.game.player.*;
import forge.gamemodes.match.input.*;
import forge.gui.*;
import forge.player.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.regex.*;
import java.util.stream.*;

/** One player at the table. */
final class Seat {
  /** How long a client's call may block, in milliseconds, unless the client asks for less. */
  static final long WAIT_MS = 540_000L;

  final int idx;
  final String deckName;
  PlayerControllerHuman pc;
  Player me;
  private volatile Future<?> edt = CompletableFuture.completedFuture(null);
  final SeatDialogs gui = new SeatDialogs(this);
  final BoardView view = new BoardView(this);
  final LegalActions actions = new LegalActions(this);
  final PassPolicy passing = new PassPolicy(this);
  final Decision decision = new Decision(this);

  /**
   * Guards what the threads of the web server and of the table exchange with this seat's own
   * thread: the open prompt, the open question of a conversation, and the talk not yet read.
   * Whoever also needs Talk.LOCK takes that one first.
   */
  private final Object mon = new Object();

  private String published, talkMsg;

  /**
   * An answer must quote the code of the prompt it is meant for, so that no answer reaches a prompt
   * its sender has not read. Null until the open prompt is delivered. Guarded by mon.
   */
  private String code;

  /** The talk and news delivered with the open prompt, for when that is asked for again. */
  private String told = "";

  private final List<String> heard = new ArrayList<>();

  /** What is new in the game and not delivered yet. Guarded by mon. */
  private String news = "";

  /**
   * Answers not used yet. They belong to this seat's own thread. Others change them only with mon
   * held, while that thread waits for the player or for a takeback.
   */
  final Deque<String> queue = new ArrayDeque<>();

  /** What went wrong with the last answer, to be told with the next prompt. */
  String err;

  int answers = 0, timeouts = 0;

  /**
   * Whether this player has conceded. The table then answers for them at once, and they leave the
   * game when they next have priority, because only then is nothing half done.
   */
  volatile boolean conceding;

  private int seqMark = 0;

  /** How many answers the player sent at once. */
  int seqLen = 1;

  /** The prompt this player was last shown, and the actions it offered. */
  volatile Input pubIn;

  private List<LegalActions.Act> pubActs;

  Seat(int i, String d) {
    idx = i;
    deckName = d;
  }

  /** The player's name in every text, with the seat, because many decks are named like a card. */
  String name() {
    return "P" + idx + " " + deckName;
  }

  void onEdt(Runnable r) {
    CompletableFuture<Void> f = new CompletableFuture<>();
    edt = f;
    FThreads.invokeInEdtLater(() -> {
      try {
        r.run();
      } catch (Throwable t) {
        t.printStackTrace();
        err = "Engine error: " + t;
      } finally {
        f.complete(null);
      }
    });
  }

  /** This seat's own thread: turns the engine's prompts into decisions until the game ends. */
  void pump() {
    int failures = 0;
    while (GameEnd.over == null) {
      try {
        step();
        failures = 0;
      } catch (InterruptedException e) {
        return;
      } catch (Throwable t) {
        t.printStackTrace();
        Transcript.log("HARNESS ERROR P" + idx + ": " + t);
        if (++failures == 20) GameEnd.abort("a fault of the table at P" + idx);
        try {
          Thread.sleep(500);
        } catch (InterruptedException e) {
          return;
        }
      }
    }
    synchronized (mon) {
      mon.notifyAll();
    }
  }

  private int retries;

  private static boolean quick() {
    Loop l = Loop.current;
    Game g = MtgTable.game;
    return l != null && l.run || g != null && g.getStack().size() > 20;
  }

  /**
   * Short waits while a shortcut is running or a big stack of copies resolves, so that the engine
   * is the limit and not this table.
   */
  private static void nap(int ms) throws InterruptedException {
    if (quick()) {
      if (Thread.interrupted()) throw new InterruptedException();
      java.util.concurrent.locks.LockSupport.parkNanos(60_000);
    } else Thread.sleep(ms);
  }

  /**
   * The open prompt, once Forge has shown it. Forge opens a prompt first and sends its text and
   * buttons later, so until then they are those of the prompt before.
   */
  private Input settled() throws InterruptedException {
    if (!edt.isDone()) return null;
    Input in = pc.getInputQueue().getInput();
    if (in == null || gui.shown != in) return null;
    if (in instanceof InputPayMana pm && pm.isActivatingManaAbility()) return null;
    for (int i = 0; i < (quick() && in instanceof InputPassPriority ? 1 : 2); i++) {
      CompletableFuture<Void> f = new CompletableFuture<>();
      FThreads.invokeInEdtLater(() -> f.complete(null));
      while (!f.isDone()) {
        if (gui.ask != null) return null;
        nap(1);
      }
      nap(1);
    }
    if (pc.getInputQueue().getInput() != in
        || in instanceof InputPayMana pm && pm.isActivatingManaAbility()
        || gui.ask != null) return null;
    return in;
  }

  private void step() throws InterruptedException {
    Ask a = gui.cur();
    Input in = null;
    List<LegalActions.Act> acts = null;
    if (conceding && Loop.current != null && Loop.current.owner == this)
      Loop.current.end("P" + idx + " conceded");
    if (a == null) {
      in = settled();
      if (in == null) {
        nap(3);
        return;
      }
      final Input input = in;
      if (decision.paysPrice(in)) {
        waitDone();
        return;
      }
      if (in instanceof InputPassPriority pp) {
        if (conceding) {
          leave(pp);
          return;
        }
        Loop lp = Loop.current;
        if (lp != null && lp.passes(this)) {
          pass(pp);
          while (!edt.isDone()) nap(1);
          return;
        }
        boolean looping = lp != null && lp.owner == this && !queue.isEmpty();
        Talk fight = looping ? null : Talk.fight(this);
        if (fight != null) {
          Runnable resume = Loop.stopClock();
          synchronized (mon) {
            while (Talk.current == fight && GameEnd.over == null) mon.wait(1000);
          }
          resume.run();
          undo(in);
          return;
        }
        if (!looping) dropStale(); // first, so that answers that no longer count get nobody asked
        acts =
            looping
                ? List.of()
                : !queue.isEmpty() && in == pubIn ? pubActs : passing.priorityActions();
        if (acts == null) {
          pass(pp);
          while (!edt.isDone()) Thread.sleep(1);
          return;
        }
      }
      if (gui.prompt.contains("won the coin toss")) {
        onEdt(() -> input.selectPlayer(MtgTable.game.getRegisteredPlayers().get(0), null));
        waitDone();
        for (int i = 0; i < 200 && pc.getInputQueue().getInput() == input; i++) {
          if (gui.okE && i == 50) onEdt(input::selectButtonOK);
          Thread.sleep(10);
        }
        return;
      }
      if (in instanceof InputLondonMulligan && gui.okE && gui.prompt.contains("Return 0 card")) {
        if ("ok".equals(queue.peek())) queue.poll();
        onEdt(input::selectButtonOK);
        waitDone();
        return;
      }
      if (in instanceof InputAttack && gui.okE && queue.isEmpty() && passing.yielding()) {
        onEdt(input::selectButtonOK);
        waitDone();
        return;
      }
    } else if (a.ans.isDone()) {
      Thread.sleep(2);
      return;
    }
    if (Loop.current != null && Loop.current.owner == this) {
      if (Loop.current.step(in)) return;
      if (in instanceof InputPassPriority && acts != null && acts.isEmpty()) {
        acts = passing.priorityActions();
        if (acts == null) acts = actions.acts();
      }
    } else dropStale();
    if (!queue.isEmpty()) {
      String t = queue.poll();
      String e = decision.runAnswer(in, acts, t);
      if (e != null && !(in instanceof InputPassPriority) && quick() && retries++ < 50) {
        Thread.sleep(3);
        queue.addFirst(t);
        return;
      }
      retries = 0;
      if (e != null) {
        boolean hold = !(in instanceof InputPassPriority) && queue.remove("hold");
        if (hold) passing.askNext();
        err =
            e
                + (queue.isEmpty()
                    ? ""
                    : " Dropped the rest of your sequence: " + String.join(" ", queue))
                + (hold ? " Your hold still counts." : "");
        queue.clear();
      } else {
        waitDone();
        if (err != null) queue.clear();
        answers++;
        return;
      }
    }
    publish(in, acts);
  }

  /** Drops what is left of the player's sequence if an opponent has acted since they sent it. */
  private void dropStale() {
    if (seqMark != StackWatch.othersPut(idx) && queue.stream().anyMatch(x -> !x.equals("hold"))) {
      err =
          "An opponent acted, so the rest of your sequence was dropped: " + String.join(" ", queue);
      queue.clear();
    }
  }

  /** Shows the prompt to the player and waits until there is an answer in the queue. */
  void publish(Input in, List<LegalActions.Act> acts) throws InterruptedException {
    String fresh = decision.news(in), txt = decision.render(in, acts);
    pubActs = acts;
    pubIn = gui.cur() == null ? in : null;
    Transcript.log("P" + idx + " ASKED (" + deckName + ")\n" + (fresh + txt).indent(4));
    synchronized (mon) {
      news += fresh;
      published = txt;
      newPrompt();
      long since = System.currentTimeMillis();
      Runnable resume = Loop.stopClock();
      mon.notifyAll();
      while (queue.isEmpty() && GameEnd.over == null) {
        if (conceding && Talk.current == null) { // during talk the game stands still for them too
          queue.add(decision.fallback(in));
          break;
        }
        mon.wait(1000);
        if (Talk.current != null) since = System.currentTimeMillis();
        if (System.currentTimeMillis() - since > MtgTable.seatTimeoutMs) {
          timeouts++;
          Transcript.log("P" + idx + " TIMED OUT; harness gave the default answer");
          view.tell("You took too long, so the harness answered for you.");
          queue.add(decision.fallback(in));
        }
      }
      resume.run();
      published = null;
      newPrompt();
      markSequence();
      seqLen = queue.size();
    }
    undo(in);
  }

  /** Takes the player who has conceded out of the game. They have priority. */
  private void leave(InputPassPriority pp) throws InterruptedException {
    synchronized (Talk.LOCK) {
      if (Talk.current == null) {
        queue.clear();
        Talk.line(null, name() + " CONCEDES and leaves the game.");
        onEdt(() -> {
          pc.concede();
          if (!MtgTable.game.isGameOver()) pp.passPriority();
        });
      }
    }
    Thread.sleep(20);
    while (!edt.isDone()) Thread.sleep(1);
  }

  /** The player gives up, or has already lost and does not stay to vote. */
  String concede(String why) throws InterruptedException {
    synchronized (mon) {
      if (GameEnd.over == null && !conceding) {
        Transcript.log("P" + idx + " GIVES UP: " + CardText.clean(why));
        conceding = true;
        if (published != null) cancelDecision();
        mon.notifyAll();
      }
    }
    return await(0);
  }

  void pass(InputPassPriority pp) {
    passing.passes();
    onEdt(pp::passPriority);
  }

  /** Has the engine ask again from the start if a spell was taken back. */
  private void undo(Input in) throws InterruptedException {
    if (!UNDO.equals(queue.peek())) return;
    queue.clear();
    if (in instanceof InputPassPriority pp) {
      onEdt(pp::restartPrompt);
      waitDone();
    }
  }

  /** In the queue: ask again from the start, because a spell was taken back. */
  private static final String UNDO = "\3";

  void waitDone() throws InterruptedException {
    long t = System.currentTimeMillis();
    while (!edt.isDone() && gui.ask == null && System.currentTimeMillis() - t < 5000) nap(1);
  }

  /** Whether the table is waiting for this player's decision. */
  boolean deciding() {
    synchronized (mon) {
      return published != null;
    }
  }

  /** From here on, a move by an opponent cancels the rest of the player's answers. */
  void markSequence() {
    seqMark = StackWatch.othersPut(idx);
  }

  /** Takes the open prompt away and has the engine ask again from the start. */
  void cancelDecision() {
    synchronized (mon) {
      published = null;
      newPrompt();
      queue.clear();
      queue.add(UNDO);
      mon.notifyAll();
    }
  }

  /** After this player's own spell was taken back. */
  void startOver() {
    synchronized (mon) {
      queue.clear();
      passing.askNext();
    }
  }

  /** Removes the offer to ask for a takeback from the open prompt. */
  void dropTakebackHint() {
    dropLines(": say takeback \"TEXT\"");
  }

  /** Removes the offer to speak from the open prompt. */
  void dropTalkHint() {
    dropLines("  say \"TEXT\" = speak to the whole table first");
  }

  private void dropLines(String text) {
    synchronized (mon) {
      if (published != null)
        published = published.replaceAll("(?m)^.*" + Pattern.quote(text) + ".*\n", "");
    }
  }

  /** Something was said at the table. */
  void hear(String x) {
    synchronized (mon) {
      heard.add(x);
    }
  }

  /** Asks this player to answer the table. They first read what was said and the news. */
  void askToTalk(String fresh, String question) {
    synchronized (mon) {
      news += fresh;
      talkMsg = question;
      newPrompt();
      Transcript.log(
          "P" + idx + " ASKED TO TALK (" + deckName + ")\n" + (fresh + question).indent(4));
      mon.notifyAll();
    }
  }

  /** The table answered this player's say, or answered for them. Uses up their code. */
  void clearTalk() {
    synchronized (mon) {
      talkMsg = null;
      newPrompt();
      mon.notifyAll();
    }
  }

  /**
   * The conversation is over. A player with no open question keeps their code, because they may
   * have fetched their decision, with a new code, a moment ago.
   */
  void endTalk() {
    synchronized (mon) {
      if (talkMsg != null) clearTalk();
      mon.notifyAll();
    }
  }

  /** From here on, codes of earlier prompts are refused. Call with mon held. */
  private void newPrompt() {
    code = null;
    told = "";
  }

  /** The open prompt with its answer code, the same each time. Call with mon held. */
  private String deliver(String prompt) {
    if (code == null) code = "" + ThreadLocalRandom.current().nextInt(1000, 10000);
    told += talkHeard() + news;
    news = "";
    return told + prompt + "Answer code: " + code + "\n";
  }

  /** Null if this is the code of the open prompt, otherwise what to tell the sender. */
  String refuse(String c) {
    synchronized (mon) {
      return c.equals(code)
          ? null
          : "!! Not used: that is not the answer code of your latest prompt. Run wait to read the"
              + " prompt, then answer it with the code at its end.\n";
    }
  }

  /** Waits until there is something for this player to answer, or the game is over. */
  String await(long ms) throws InterruptedException {
    long end = System.currentTimeMillis() + ms;
    synchronized (mon) {
      while (GameEnd.over == null) {
        if (conceding)
          return "GAME OVER\nYou conceded, so the game is over for you. The others play on.\n";
        if (Talk.current != null) {
          if (talkMsg != null) return deliver(talkMsg);
        } else if (published != null) return deliver(published);
        long w = end - System.currentTimeMillis();
        if (w <= 0)
          return "STILL WAITING for other players"
              + (Talk.current != null ? " (a table conversation is going on)" : "")
              + ". Run wait again.\n";
        mon.wait(Math.min(w, 1000));
      }
      return talkHeard() + "GAME OVER\n" + GameEnd.over + "\n";
    }
  }

  /** Table talk this player has not been shown yet. Call with mon held. */
  private String talkHeard() {
    if (heard.isEmpty()) return "";
    String r =
        "TABLE TALK SINCE YOU LAST LOOKED:\n"
            + heard.stream().map(x -> "  " + x + "\n").collect(Collectors.joining());
    heard.clear();
    return r;
  }

  String act(String c, List<String> toks, long waitMs) throws InterruptedException {
    synchronized (Talk.LOCK) { // no conversation can open in between
      synchronized (mon) {
        if (GameEnd.over != null) return "GAME OVER\n" + GameEnd.over + "\n";
        String bad = refuse(c);
        if (bad != null) return bad;
        bad = use(toks);
        if (bad != null) return "!! Not used: " + bad + " The same answer code still works.\n";
      }
    }
    Thread.sleep(20);
    return await(waitMs);
  }

  /** Puts the answers in the queue. Returns what is wrong with them, or null. */
  private String use(List<String> toks) {
    if (Talk.current != null)
      return "a table conversation is open, so the game is paused. Answer it with say, or run wait"
          + " to hear it.";
    if (toks.isEmpty()) return "give at least one answer.";
    List<String> q;
    if (toks.get(0).equals("loop")) {
      Loop running = Loop.current;
      if (running != null && running.owner == this)
        return "your loop is still running and waits for an answer to this question. Answer it, or"
            + " send endloop first.";
      if (running != null)
        return "P"
            + running.owner.idx
            + "'s loop is not finished, so you cannot start one now. Play your spell or ability by"
            + " hand.";
      if (gui.cur() != null)
        return "start a loop when you have priority, not in the middle of a choice.";
      Loop l = new Loop(this);
      String bad = l.parse(toks.subList(1, toks.size()));
      if (bad != null) return bad;
      q = l.first();
      Loop.current = l;
    } else q = Decision.expand(toks);
    if (q.isEmpty()) return "give at least one answer.";
    Transcript.log("P" + idx + " ANSWERED " + String.join(" ", toks));
    published = null;
    newPrompt();
    queue.addAll(q);
    mon.notifyAll();
    return null;
  }
}
