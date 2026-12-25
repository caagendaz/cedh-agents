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
  volatile Future<?> edt = CompletableFuture.completedFuture(null);
  final SeatDialogs gui = new SeatDialogs(this);
  final BoardView view = new BoardView(this);
  final LegalActions actions = new LegalActions(this);
  final PassPolicy passing = new PassPolicy(this);
  final Decision decision = new Decision(this);
  // exchange with the client
  final Object mon = new Object();
  String talkMsg, sayShell;
  final List<String> heard = new ArrayList<>();
  String published;
  Deque<String> queue = new ArrayDeque<>();
  String err;
  long publishedAt;
  int answers = 0, timeouts = 0;
  int seqMark = 0, seqLen = 1;
  // The prompt this player was last shown.
  volatile Input pubIn;
  List<LegalActions.Act> pubActs;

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

  int retries;

  static boolean quick() {
    Loop l = Loop.current;
    Game g = MtgTable.game;
    return l != null && l.run || g != null && g.getStack().size() > 20;
  }

  /**
   * Short waits while a shortcut is running or a big stack of copies resolves, so that the engine
   * is the limit and not this table.
   */
  static void nap(int ms) throws InterruptedException {
    if (quick()) {
      if (Thread.interrupted()) throw new InterruptedException();
      java.util.concurrent.locks.LockSupport.parkNanos(60_000);
    } else Thread.sleep(ms);
  }

  Input settled() throws InterruptedException {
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

  void step() throws InterruptedException {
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
    } else if (!queue.isEmpty() && seqMark != StackWatch.othersPut(idx)) {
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
      publishedAt = System.currentTimeMillis();
      mon.notifyAll();
      while (queue.isEmpty() && GameEnd.over == null) {
        mon.wait(1000);
        if (Talk.current != null) publishedAt = System.currentTimeMillis();
        if (System.currentTimeMillis() - publishedAt > MtgTable.seatTimeoutMs) {
          timeouts++;
          Transcript.log("P" + idx + " TIMED OUT; harness gave the default answer");
          view.tell("You took too long, so the harness answered for you.");
          queue.add(decision.fallback(in));
        }
      }
      published = null;
      seqMark = StackWatch.othersPut(idx);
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

  static final String UNDO = "\3";

  void waitDone() throws InterruptedException {
    long t = System.currentTimeMillis();
    while (!edt.isDone() && gui.ask == null && System.currentTimeMillis() - t < 5000) nap(1);
  }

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
  String talkHeard() {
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
  String shell = null;

  static final long CHAIN_MS = 1000;
  volatile long replied;

  int ownAtShell = 0;
  boolean ownWaiting = false;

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
