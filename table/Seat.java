import forge.game.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.gamemodes.match.input.*;
import forge.gui.*;
import forge.player.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.stream.*;

/** One player at the table. */
final class Seat {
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
  private final List<String> heard = new ArrayList<>();

  /**
   * Answers not used yet. They belong to this seat's own thread. Others change them only with mon
   * held, while that thread waits for the player or for a takeback.
   */
  final Deque<String> queue = new ArrayDeque<>();

  /** What went wrong with the last answer, to be told with the next prompt. */
  String err;

  int answers = 0, timeouts = 0;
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
    while (GameEnd.over == null) {
      try {
        step();
      } catch (InterruptedException e) {
        return;
      } catch (Throwable t) {
        t.printStackTrace();
        Transcript.log("HARNESS ERROR P" + idx + ": " + t);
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

  private Input settled() throws InterruptedException {
    if (!edt.isDone()) return null;
    Input in = pc.getInputQueue().getInput();
    if (in == null) return null;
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
    if (a == null) {
      in = settled();
      if (in == null) {
        nap(3);
        return;
      }
      final Input input = in;
      if (in instanceof InputPassPriority pp) {
        Loop lp = Loop.current;
        if (lp != null && lp.passes(this)) {
          onEdt(pp::passPriority);
          while (!edt.isDone()) nap(1);
          return;
        }
        boolean looping = lp != null && lp.owner == this && !queue.isEmpty();
        acts =
            looping
                ? List.of()
                : !queue.isEmpty() && in == pubIn ? pubActs : passing.priorityActions();
        if (acts == null) {
          onEdt(pp::passPriority);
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
    } else if (seqMark != StackWatch.othersPut(idx)
        && queue.stream().anyMatch(x -> !x.equals("hold"))) {
      err =
          "An opponent acted, so the rest of your sequence was dropped: " + String.join(" ", queue);
      queue.clear();
    }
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
        err =
            e
                + (queue.isEmpty()
                    ? ""
                    : " Dropped the rest of your sequence: " + String.join(" ", queue));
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

  /** Shows the prompt to the player and waits until there is an answer in the queue. */
  void publish(Input in, List<LegalActions.Act> acts) throws InterruptedException {
    String txt = decision.render(in, acts);
    pubActs = acts;
    pubIn = gui.cur() == null ? in : null;
    Transcript.log("P" + idx + " ASKED (" + deckName + ")\n" + txt.indent(4));
    synchronized (mon) {
      published = txt;
      long since = System.currentTimeMillis();
      mon.notifyAll();
      while (queue.isEmpty() && GameEnd.over == null) {
        mon.wait(1000);
        if (Talk.current != null) since = System.currentTimeMillis();
        if (System.currentTimeMillis() - since > MtgTable.seatTimeoutMs) {
          timeouts++;
          Transcript.log("P" + idx + " TIMED OUT; harness gave the default answer");
          view.tell("You took too long, so the harness answered for you.");
          queue.add(decision.fallback(in));
        }
      }
      published = null;
      markSequence();
      seqLen = queue.size();
    }
    if (UNDO.equals(queue.peek())) {
      queue.clear();
      if (in instanceof InputPassPriority pp) {
        onEdt(pp::restartPrompt);
        waitDone();
      }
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
    synchronized (mon) {
      if (published != null)
        published = published.replaceAll("(?m)^.*: say takeback \"TEXT\"\n", "");
    }
  }

  /** Something was said at the table. */
  void hear(String x) {
    synchronized (mon) {
      heard.add(x);
    }
  }

  /** Asks this player to answer the table. They first read the news and what was said. */
  void askToTalk(String news, String question) {
    synchronized (mon) {
      talkMsg = news + talkHeard() + question;
      Transcript.log("P" + idx + " ASKED TO TALK (" + deckName + ")\n" + talkMsg.indent(4));
      mon.notifyAll();
    }
  }

  void clearTalk() {
    synchronized (mon) {
      talkMsg = null;
      mon.notifyAll();
    }
  }

  /** Waits until there is something for this player to answer, or the game is over. */
  String await(long ms) throws InterruptedException {
    long end = System.currentTimeMillis() + ms;
    synchronized (mon) {
      while (GameEnd.over == null) {
        if (Talk.current != null) {
          if (talkMsg != null) return talkMsg;
        } else if (published != null) return talkHeard() + published;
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

  /**
   * Notes which shell command an answer comes from. Commands chained in one shell run before the
   * player has read any of their output. A shell that stays open sends the same name every time, so
   * a command only counts as chained if it comes right after the last reply.
   */
  private String shell = null, sayShell;

  private static final long CHAIN_MS = 1000;
  private volatile long replied;

  private int ownAtShell = 0;
  private boolean ownWaiting = false;

  void replied() {
    replied = System.currentTimeMillis();
  }

  /** Remembers the shell command a say came from; an act from the same one was not thought over. */
  void sayFrom(String sh) {
    sayShell = sh;
  }

  void from(String sh) {
    boolean chained = System.currentTimeMillis() - replied < CHAIN_MS;
    if (!chained) sayShell = null;
    if (sh == null || !sh.equals(shell) || !chained) {
      shell = sh;
      ownAtShell = StackWatch.ownCast[idx];
      ownWaiting = false;
      try {
        for (SpellAbilityStackInstance si : MtgTable.game.getStack())
          if (si.getActivatingPlayer() == me && !si.isTrigger()) ownWaiting = true;
      } catch (RuntimeException e) {
      }
    }
  }

  /**
   * True if a spell or ability of this player went on the stack during the current chained command,
   * so its outcome has not been read yet.
   */
  boolean unseenResolve() {
    return shell != null && (ownWaiting || StackWatch.ownCast[idx] > ownAtShell);
  }

  String act(List<String> toks) throws InterruptedException {
    if (GameEnd.over == null && Talk.current != null)
      return "!! A table conversation is open, so the game is paused and your act was not used."
          + " Answer with: mtg TOKEN say ...\n"
          + await(540_000);
    if (GameEnd.over == null && sayShell != null && sayShell.equals(shell))
      return "!! Not used: this act came from the same command as your say, before you could read"
          + " the replies. Send it again in a new command.\n"
          + await(540_000);
    synchronized (mon) {
      if (GameEnd.over != null) return "GAME OVER\n" + GameEnd.over + "\n";
      if (published == null) return "It is not your decision right now. Run wait.\n";
      List<String> q;
      if (Loop.current != null
          && Loop.current.owner == this
          && !toks.isEmpty()
          && toks.get(0).equals("loop"))
        return "!! Your loop is still running and waits for an answer to this question. Answer"
            + " it, or send endloop first.\n";
      if (Loop.current != null && !toks.isEmpty() && toks.get(0).equals("loop"))
        return "!! P"
            + Loop.current.owner.idx
            + "'s loop is not finished, so you cannot start one now. Play your spell or ability"
            + " by hand. The table is still waiting for your answer.\n";
      if (!toks.isEmpty() && toks.get(0).equals("loop")) {
        Loop l = new Loop(this);
        String bad =
            gui.cur() != null
                ? "Start a loop when you have priority, not in the middle of a choice."
                : l.parse(toks.subList(1, toks.size()));
        if (bad != null) return "!! " + bad + " The table is still waiting for your answer.\n";
        q = l.first();
        Loop.current = l;
      } else q = Decision.expand(toks);
      if (q.isEmpty()) return "Give at least one answer.\n";
      Transcript.log("P" + idx + " ANSWERED " + String.join(" ", toks));
      published = null;
      queue.addAll(q);
      mon.notifyAll();
    }
    Thread.sleep(20);
    return await(540_000);
  }
}
