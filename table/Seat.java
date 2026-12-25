import forge.card.*;
import forge.card.mana.*;
import forge.game.*;
import forge.game.card.*;
import forge.game.phase.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.zone.*;
import forge.gamemodes.match.*;
import forge.gamemodes.match.input.*;
import forge.gui.*;
import forge.player.*;
import forge.trackable.*;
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
  // exchange with the client
  final Object mon = new Object();
  String talkMsg, sayShell;
  final List<String> heard = new ArrayList<>();
  String published;
  Deque<String> queue = new ArrayDeque<>();
  String err;
  long publishedAt;
  int decisions = 0, timeouts = 0;
  int decisionNo = 0;
  int seqMark = 0, seqLen = 1;
  // The prompt this player was last shown.
  volatile Input pubIn;
  List<LegalActions.Act> pubActs;

  Seat(int i, String d) {
    idx = i;
    deckName = d;
  }

  // ---- dialogs ----
  // ---- what this player may see ----
  // ---- actions ----
  boolean lifePay() {
    return gui.prompt != null && gui.prompt.toLowerCase().contains("life total");
  }

  // ---- rendering ----
  Input lastIn;

  String render(Input in, List<LegalActions.Act> acts) {
    try {
      return render0(in, acts);
    } finally {
      lastIn = in;
    }
  }

  String render0(Input in, List<LegalActions.Act> acts) {
    Ask a = gui.cur();
    StringBuilder s = view.news(!(a == null && in instanceof InputPayMana));
    if (err != null) {
      s.append("!! ").append(err).append("\n");
      err = null;
    }
    s.append("--- DECISION ").append(++decisionNo).append(" ---\n");
    if (a != null) {
      s.append(a.msg).append("\n");
      if (a.integer)
        s.append("Answer with one whole number from ")
            .append(a.min)
            .append(" to ")
            .append(a.max)
            .append(".\n");
      else if (a == gui.vote) {
      } else if (a.text) s.append("Answer with =your text\n");
      else {
        if (a.opts.size() > 25 && a.opts.size() <= 130) {
          for (int i = 0; i < a.opts.size(); i++)
            s.append(i == 0 ? "  " : "; ")
                .append(i)
                .append(" ")
                .append(a.opts.get(i).replaceAll(" #\\d+( \\(.*\\))?$", ""));
          s.append("\n");
        } else if (a.opts.size() <= 25)
          for (int i = 0; i < a.opts.size(); i++)
            s.append("  ").append(i).append(": ").append(a.opts.get(i)).append("\n");
        else
          s.append("  (")
              .append(a.opts.size())
              .append(" options, too many to list: answer '=Exact Name')\n");
        s.append(
            a.max == 1
                ? (a.min == 0 ? "Answer with one number, or none.\n" : "Answer with one number.\n")
                : "Answer with "
                    + (a.min == a.max ? "" + a.min : a.min + " to " + a.max)
                    + " numbers joined by commas, no spaces (e.g. 0,2)"
                    + (a.ordered ? "; ORDER MATTERS" : "")
                    + (a.ordered && a.min == a.opts.size() ? "; ok = keep the order shown" : "")
                    + (a.min == 0 ? ", or none" : "")
                    + ".\n");
      }
      return s.toString();
    }
    s.append(in instanceof InputPassPriority ? "You have priority." : gui.prompt).append("\n");
    if (!(in instanceof InputPassPriority)) s.append(gui.beside());
    if (in instanceof InputPassPriority && passing.keySpell() != null && Talk.left() > 0)
      s.append("  ")
          .append(MtgTable.game.getStack().peek().getSourceCard().getName())
          .append(
              " is a key card. You can talk to the table before you answer: mtg TOKEN say"
                  + " \"TEXT\", also with show= or draw (")
          .append(Talk.formatTime(Talk.left()))
          .append(" of talk left for this interaction).\n");
    if (in instanceof InputPassPriority && Talk.left() > 0 && Takeback.whyNot(this) == null) {
      Takeback t = Takeback.last;
      s.append("  ")
          .append(t.card)
          .append(" by P")
          .append(t.caster.idx)
          .append(" can still be taken back, because nobody has responded to it. To ask P")
          .append(t.caster.idx)
          .append(" for that: say takeback \"TEXT\"\n");
    }
    if (in instanceof InputPassPriority) {
      for (LegalActions.Act x : acts)
        if (!x.mana() && x.can())
          s.append("  ").append(x.tok()).append("  ").append(CardText.label(x.sa())).append("\n");
      String no =
          acts.stream()
              .filter(x -> !x.mana() && !x.can() && x.no() == null)
              .map(x ->
                  x.tok()
                      + " "
                      + x.sa().getHostCard().getName()
                      + " {"
                      + CardText.costOf(x.sa())
                      + "}")
              .collect(Collectors.joining("; "));
      if (!no.isEmpty())
        s.append(
                "  Legal timing, but the engine estimates you cannot pay or target it now (you"
                    + " may still try, e.g. after making mana): ")
            .append(no)
            .append("\n");
      String ban =
          acts.stream()
              .filter(x -> x.no() != null)
              .map(x -> x.tok() + " " + x.sa().getHostCard().getName() + " (" + x.no() + ")")
              .collect(Collectors.joining("; "));
      if (!ban.isEmpty())
        s.append("  You cannot cast or activate these now, because of the card in brackets: ")
            .append(ban)
            .append("\n");
      String m =
          acts.stream()
              .filter(x -> x.mana() && x.no() == null)
              .map(x ->
                  x.tok()
                      + " "
                      + x.sa().getHostCard().getName()
                      + " ("
                      + CardText.shortMana(x.sa())
                      + ")")
              .collect(Collectors.joining("; "));
      if (!m.isEmpty())
        s.append(
                "  Mana abilities (usually not needed; costs are paid after you choose a spell):"
                    + " ")
            .append(m)
            .append("\n");
      s.append("  pass = pass priority once")
          .append(
              MtgTable.game.getStack().isEmpty()
                  ? " (moves to the next step)"
                  : " (the top of the stack resolves if everyone passes) | resolve = keep passing"
                      + " until the stack is empty or an opponent adds to it | ignore = pass,"
                      + " and do not ask again this turn about this same source")
          .append(
              " | yield = pass for the rest of this turn, attacks included (never skips your own"
                  + " main phase from upkeep) unless an opponent adds to the stack\n");
    } else if (in instanceof InputPayMana pm) {
      s.append("  Floating: ")
          .append(
              me.getManaPool().totalMana() > 0
                  ? BoardView.pool(me) + " (spend with w u b r g c)"
                  : "none")
          .append("\n  Sources: ");
      List<String> src = new ArrayList<>();
      for (Card c : actions.payCards()) {
        List<SpellAbility> ma = InputPayMana.getAllManaAbilities(c, me);
        for (int i = 0; i < ma.size(); i++)
          src.add(
              (ma.size() == 1 ? "#" + c.getId() : "#" + c.getId() + ".m" + i)
                  + " "
                  + c.getName()
                  + " ("
                  + CardText.shortMana(ma.get(i))
                  + ")");
      }
      s.append(String.join("; ", src)).append("\n");
      if (lifePay()) s.append("  life = pay 2 life for one of these mana symbols\n");
      if (gui.okE) {
        Set<String> auto = new LinkedHashSet<>();
        for (CardView v : gui.getSelection().actionable())
          if (gui.getActionableStrength(v) > 1)
            auto.add(v.getCurrentState().getName() + "#" + v.getId());
        s.append("  ok = pay automatically")
            .append(auto.isEmpty() ? "" : " using " + auto)
            .append("\n");
      }
      if (gui.caE)
        s.append(
            "  cancel = do not pay (a spell or ability you are casting is taken back; a payment"
                + " that an effect asks you for counts as declined)\n");
    } else {
      Selection sel = gui.getSelection();
      Set<String> seen = new LinkedHashSet<>();
      for (CardView c : sel.cards()) seen.add("#" + c.getId() + " " + gui.cv(c));
      for (TrackableObject o : sel.targets())
        if (o instanceof PlayerView p) seen.add("p" + MtgTable.seatOf(p) + " " + p.getName());
        else if (o instanceof StackItemView v)
          seen.add("s" + v.getId() + " " + CardText.clean(v.getText()));
      if (in instanceof InputLondonMulligan)
        me.getCardsIn(ZoneType.Hand).forEach(c -> seen.add("#" + c.getId() + " " + c.getName()));
      if (in instanceof InputAttack) {
        for (GameEntity g : MtgTable.game.getCombat().getDefenders())
          seen.add(
              g instanceof Player p
                  ? "p"
                      + MtgTable.seatOf(p)
                      + " attack "
                      + p.getName()
                      + " with the creatures you name next"
                  : "#"
                      + g.getId()
                      + " attack "
                      + g.getName()
                      + " with the creatures you name next");
        for (CardView c : sel.actionable())
          seen.add("#" + c.getId() + " declare " + c.getCurrentState().getName() + " as attacker");
      }
      if (in instanceof InputBlock) {
        for (Card c : MtgTable.game.getCombat().getAttackers())
          seen.add("#" + c.getId() + " choose attacker " + c.getName() + " to block");
        for (CardView c : sel.actionable())
          seen.add("#" + c.getId() + " block with " + c.getCurrentState().getName());
      }
      if (!(in instanceof InputLondonMulligan
          || in instanceof InputAttack
          || in instanceof InputBlock))
        for (CardView c : sel.actionable()) seen.add("#" + c.getId() + " " + gui.cv(c));
      for (Card c : offered(in))
        seen.add(
            "#" + c.getId() + " " + c.getName() + " - " + CardText.clean(in.getActivateAction(c)));
      for (String x : seen) s.append("  ").append(x).append("\n");
      if (!sel.chosen().isEmpty())
        s.append("  chosen so far")
            .append(
                in != lastIn
                    ? " (pre-selected by the engine, not by you; pick others if you want"
                        + " something else)"
                    : "")
            .append(": ")
            .append(
                sel.chosen().stream()
                    .map(o -> o instanceof CardView c ? gui.cv(c) : CardText.clean(o))
                    .collect(Collectors.joining(", ")))
            .append("\n");
      if (gui.okE)
        s.append("  ok = ")
            .append(
                in instanceof InputAttack
                    ? "finish declaring attackers (attack with nothing if none declared)"
                    : in instanceof InputBlock
                        ? "finish declaring blockers"
                        : gui.okL
                            + (declines(in)
                                ? " - you have chosen NOTHING, so this declines (inside a"
                                    + " sequence use none instead)"
                                : ""))
            .append("\n");
      if (gui.caE && !(in instanceof InputAttack))
        s.append("  cancel = ").append(gui.caL).append("\n");
    }
    return s.toString();
  }

  /** Cards the engine accepts here without listing them as selectable (convoke, improvise). */
  List<Card> offered(Input in) {
    List<Card> r = new ArrayList<>();
    if (in instanceof InputSelectCardsForConvokeOrImprovise)
      for (Card c : me.getCardsIn(ZoneType.Battlefield))
        if (in.getActivateAction(c) != null) r.add(c);
    return r;
  }

  boolean declines(Input in) {
    return in instanceof InputSelectManyBase
        && gui.getSelection().chosen().isEmpty()
        && (!gui.getSelection().cards().isEmpty() || !offered(in).isEmpty());
  }

  // ---- executing one token; returns an error or null ----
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

  String exec(Input in, List<LegalActions.Act> acts, String t) {
    Ask a = gui.cur();
    if (a != null) {
      if (a == gui.vote) return castVote(a, t);
      if (a.text) {
        a.textAns = t.startsWith("=") ? t.substring(1) : t;
        a.ans.complete(List.of());
        return null;
      }
      List<Integer> r = new ArrayList<>();
      try {
        if (t.equalsIgnoreCase("none")) {
        } else if (t.equals("ok") && a.ordered && a.min == a.opts.size()) {
          for (int i = 0; i < a.min; i++) r.add(i);
        } else if (t.startsWith("=")) {
          String w = t.substring(1).trim();
          int f = -1;
          for (int i = 0; i < a.opts.size(); i++)
            if (a.opts.get(i).equalsIgnoreCase(w)
                || a.opts.get(i).toLowerCase().startsWith(w.toLowerCase() + " #")) f = i;
          if (f < 0) return "No option is named '" + w + "'.";
          r.add(f);
        } else if ((t.equals("yes") || t.equals("ok")) && a.yesNo) r.add(0);
        else if ((t.equals("no") || t.equals("cancel")) && a.yesNo) r.add(1);
        else if (t.length() == 1
            && "wubrg".contains(t)
            && a.opts.contains(
                List.of("WHITE", "BLUE", "BLACK", "RED", "GREEN").get("wubrg".indexOf(t))))
          r.add(
              a.opts.indexOf(
                  List.of("WHITE", "BLUE", "BLACK", "RED", "GREEN").get("wubrg".indexOf(t))));
        else for (String x : t.split(",")) r.add(Integer.parseInt(x.trim()));
      } catch (NumberFormatException e) {
        return "This decision needs numbers, not '" + t + "'.";
      }
      if (a.integer) {
        if (r.size() != 1 || r.get(0) < a.min || r.get(0) > a.max)
          return "Give one number from " + a.min + " to " + a.max + ".";
      } else if (r.size() < a.min
          || r.size() > a.max
          || new HashSet<>(r).size() != r.size()
          || r.stream().anyMatch(i -> i < 0 || i >= a.opts.size()))
        return "Pick " + a.min + " to " + a.max + " different options from the list.";
      a.ans.complete(r);
      return null;
    }
    if (in instanceof InputPassPriority pp) {
      SpellAbilityStackInstance top =
          MtgTable.game.getStack().isEmpty() ? null : MtgTable.game.getStack().peek();
      if (top == null && (t.equals("resolve") || t.equals("ignore")))
        return seqLen > 1 ? null : "The stack is already empty. Use pass or yield to move on.";
      if (top == null && seqLen > 1 && t.equals("ok")) return null;
      if (top == null && seqLen > 1 && t.equals("pass"))
        return "Your sequence's pass was not used: the stack is already empty, so passing would"
            + " have moved to the next step. Send pass alone if you want that.";
      if (top == null
          && (t.equals("pass") || t.equals("ok"))
          && unseenResolve()
          && MtgTable.game.getPhaseHandler().getPlayerTurn() == me
          && (MtgTable.game.getPhaseHandler().getPhase() == PhaseType.MAIN1
              || MtgTable.game.getPhaseHandler().getPhase() == PhaseType.MAIN2))
        return "Not passed: your last spell or ability had already left the stack when this pass"
            + " arrived, and you sent the pass before you could see that. It would have"
            + " ended this phase. If you do want to leave the phase, send pass again in a"
            + " new command.";
      switch (t) {
        case "pass":
        case "ok":
          break;
        case "resolve":
          passing.resolve();
          break;
        case "yield":
          passing.yieldTurn();
          break;
        case "ignore":
          if (top != null) passing.ignore(top);
          break;
        default:
          List<LegalActions.Act> m =
              acts.stream().filter(x -> x.tok().equals(t) || x.tok().startsWith(t + ".")).toList();
          if (m.size() > 1) {
            List<LegalActions.Act> nm = m.stream().filter(x -> !x.mana()).toList();
            if (nm.size() == 1) m = nm;
          }
          if (m.isEmpty()) return "'" + t + "' is not an available action now.";
          if (m.size() > 1)
            return t
                + " has several abilities: use "
                + m.stream().map(LegalActions.Act::tok).collect(Collectors.joining(" or "))
                + ".";
          SpellAbility sa = m.get(0).sa();
          onEdt(() -> pp.selectAbility(sa));
          return null;
      }
      onEdt(pp::passPriority);
      return null;
    }
    if (t.equals("ok") || t.equals("yes") || t.equals("auto")) {
      if (!gui.okE) return "'ok' is not available now.";
      if (seqLen > 1 && declines(in))
        return "This prompt is an optional choice and you have chosen nothing, so ok would"
            + " decline it. Pick a card, or answer none to decline.";
      onEdt(in::selectButtonOK);
      return null;
    }
    if (t.equals("none") && gui.okE && declines(in)) {
      onEdt(in::selectButtonOK);
      return null;
    }
    if (t.equals("cancel") || t.equals("no")) {
      if (!gui.caE) return "'cancel' is not available now.";
      onEdt(in::selectButtonCancel);
      return null;
    }
    if (in instanceof InputPayMana pm) {
      if (t.length() == 1 && "wubrgc".contains(t)) {
        byte c = t.equals("c") ? (byte) ManaAtom.COLORLESS : MagicColor.fromName(t);
        if (me.getManaPool().getAmountOfColor(c) == 0) return "No " + t + " mana is floating.";
        onEdt(() -> pm.useManaFromPool(c));
        return null;
      }
      for (Card c : actions.payCards()) {
        List<SpellAbility> ma = InputPayMana.getAllManaAbilities(c, me);
        for (int i = 0; i < ma.size(); i++)
          if (t.equals("#" + c.getId() + ".m" + i) || ma.size() == 1 && t.equals("#" + c.getId())) {
            SpellAbility sa = ma.get(i);
            onEdt(() -> {
              if (!pm.selectAbility(sa)) err = c.getName() + " cannot pay for this cost.";
            });
            return null;
          }
      }
      if (t.equals("life")) {
        if (!lifePay()) return "This cost cannot be paid with life.";
        onEdt(() -> pm.selectPlayer(me, null));
        return null;
      }
      return "'"
          + t
          + "' is not a usable mana source. Use one of the listed codes, such as #12 or #12.m1.";
    }
    try {
      if (t.matches("p\\d")) {
        Player p = MtgTable.game.getRegisteredPlayers().get(Integer.parseInt(t.substring(1)));
        onEdt(() -> in.selectPlayer(p, null));
        return null;
      }
      if (t.matches("s\\d+")) {
        int id = Integer.parseInt(t.substring(1));
        for (SpellAbilityStackInstance si : MtgTable.game.getStack())
          if (si.getId() == id) {
            SpellAbility sa = si.getSpellAbility();
            onEdt(() -> {
              if (!in.selectAbility(sa)) err = "That stack item cannot be chosen.";
            });
            return null;
          }
        return "No stack item " + t + ".";
      }
      if (t.matches("#\\d+")) {
        int id = Integer.parseInt(t.substring(1));
        Card c = null;
        for (Card x : MtgTable.game.getCardsInGame()) if (x.getId() == id) c = x;
        if (c == null) c = MtgTable.game.findById(id);
        if (c == null) return "No card " + t + ".";
        Card f = c;
        boolean listed =
            gui.getSelection().cards().stream().anyMatch(v -> v.getId() == id)
                || gui.getSelection().actionable().stream().anyMatch(v -> v.getId() == id)
                || in instanceof InputAttack
                || in instanceof InputBlock
                || in instanceof InputLondonMulligan
                || offered(in).contains(f);
        if (!listed) return t + " is not one of the choices.";
        onEdt(() -> in.selectCard(f, null, null));
        return null;
      }
    } catch (RuntimeException e) {
      return "Could not use '" + t + "': " + e;
    }
    return "'" + t + "' is not a valid answer here.";
  }

  // ---- answers that cover several prompts, and loops ----
  /**
   * What kind of prompt this is, without card numbers, so that "the same question again" can be
   * recognised.
   */
  String kind(Input in) {
    Ask a = gui.ask;
    return (a != null ? a.msg : in == null ? "" : in.getClass().getSimpleName() + gui.prompt)
        .replaceAll("\\d+", "");
  }

  /**
   * Runs one answer. "p3+" answers this prompt and every next prompt of the same kind; "any3" picks
   * three listed cards that are not being kept.
   */
  String runAnswer(Input in, List<LegalActions.Act> acts, String t) {
    if (t.startsWith("\1")) {
      int c = t.indexOf('\1', 1);
      if (!kind(in).equals(t.substring(c + 1))) return null;
      String e = exec(in, acts, t.substring(1, c));
      if (e == null) queue.addFirst(t);
      return e;
    }
    if (t.length() > 1 && t.endsWith("+")) {
      String b = t.substring(0, t.length() - 1);
      if (gui.ask == null && in instanceof InputPassPriority) return null;
      String k = kind(in), e = runAnswer(in, acts, b);
      if (e == null) queue.addFirst("\1" + b + "\1" + k);
      return e;
    }
    if (t.matches("any\\d+")) {
      Ask a = gui.ask;
      if (a == null || a.integer || a.text)
        return "'" + t + "' works only when you are asked to pick from a numbered list.";
      int n = Integer.parseInt(t.substring(3));
      List<Integer> r = new ArrayList<>();
      Loop l = Loop.current != null && Loop.current.owner == this ? Loop.current : null;
      for (int i = 0; i < a.opts.size() && r.size() < n; i++)
        if (l == null || !l.kept(a.opts.get(i))) r.add(i);
      if (r.size() < n)
        return "Only "
            + r.size()
            + " of the listed cards are free to use, not "
            + n
            + " (the rest are named in your loop or in keep).";
      return exec(in, acts, r.stream().map(String::valueOf).collect(Collectors.joining(",")));
    }
    return exec(in, acts, t);
  }

  String castVote(Ask a, String t) {
    t = t.toLowerCase().trim();
    Loop l = Loop.current;
    if (l == null) {
      gui.vote = null;
      return null;
    }
    if (t.equals("agree") || t.equals("yes") || t.equals("ok")) {
      l.agree(this, Integer.MAX_VALUE);
      gui.vote = null;
      return null;
    }
    if (t.matches("stop:?\\d+")) {
      int k = Integer.parseInt(t.replaceAll("\\D", ""));
      if (k < l.done)
        return "The loop has already been done "
            + l.done
            + " times. The earliest is stop:"
            + l.done
            + ".";
      l.agree(this, k);
      gui.vote = null;
      return null;
    }
    return "Answer agree, or stop:K with a whole number K.";
  }

  // ---- pump: turns engine prompts into published decisions ----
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
      String e = runAnswer(in, acts, t);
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
        decisions++;
        return;
      }
    }
    publish(in, acts);
  }

  /** Shows the prompt to the player and waits until there is an answer in the queue. */
  void publish(Input in, List<LegalActions.Act> acts) throws InterruptedException {
    String txt = render(in, acts);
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
          queue.add(fallback(in));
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

  String fallback(Input in) {
    Ask a = gui.cur();
    if (a != null && a == gui.vote) return "agree";
    if (a != null)
      return a.integer
          ? "" + a.min
          : a.text
              ? "="
              : a.min == 0
                  ? "none"
                  : IntStream.range(0, a.min)
                      .mapToObj(String::valueOf)
                      .collect(Collectors.joining(","));
    return in instanceof InputPassPriority
        ? "yield"
        : gui.okE
            ? "ok"
            : gui.caE
                ? "cancel"
                : gui.getSelection().cards().isEmpty()
                    ? "p0"
                    : "#" + gui.getSelection().cards().get(0).getId();
  }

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
      } else q = expand(toks);
      if (q.isEmpty()) return "Give at least one answer.\n";
      Transcript.log("P" + idx + " ANSWERED " + String.join(" ", toks));
      published = null;
      queue.addAll(q);
      mon.notifyAll();
    }
    Thread.sleep(20);
    return await(540_000);
  }

  /** "p2x40" stands for p2 forty times, for example to point forty copies at one player. */
  static List<String> times(List<String> t) {
    List<String> r = new ArrayList<>();
    for (String x : t) {
      java.util.regex.Matcher m = java.util.regex.Pattern.compile("(p\\d)x(\\d{1,4})").matcher(x);
      if (m.matches()) for (int i = Integer.parseInt(m.group(2)); i > 0; i--) r.add(m.group(1));
      else r.add(x);
    }
    return r;
  }

  static List<String> expand(List<String> t) {
    t = times(t);
    List<String> r = new ArrayList<>();
    for (int i = 0; i < t.size(); i++) {
      if (t.get(i).matches("x\\d+")) {
        int n = Math.min(200, Integer.parseInt(t.get(i).substring(1)));
        List<String> rest = t.subList(i + 1, t.size());
        for (int k = 0; k < n; k++) r.addAll(rest);
        return r;
      }
      r.add(t.get(i));
    }
    return r;
  }
}
