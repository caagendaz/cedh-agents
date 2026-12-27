import forge.card.*;
import forge.card.mana.*;
import forge.game.*;
import forge.game.card.*;
import forge.game.combat.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.zone.*;
import forge.gamemodes.match.*;
import forge.gamemodes.match.input.*;
import forge.player.HumanCostDecision.InputSelectCardToRemoveCounter;
import forge.trackable.*;
import java.util.*;
import java.util.function.Function;
import java.util.stream.*;

/**
 * One decision of a player: the prompt they read, and the answers they give to it. The two stay
 * together because every code in the text must be one the answers accept.
 */
final class Decision {
  private final Seat seat;

  /** Prompts shown so far. */
  int shown = 0;

  private Input lastIn;

  /** The card whose mana ability the player named last, while it may still ask something. */
  private volatile Card tapped;

  /**
   * The color the player named after that card, or 0, and whether its mana got that color without a
   * question. Forge's own thread uses them too.
   */
  private volatile byte wanted;

  private volatile boolean given;

  /** While a player may pick new targets for a copy: the targets it has. Otherwise empty. */
  volatile String copyTargets = "";

  /** The prompt in which the player has already picked something. */
  private Input picked;

  Decision(Seat s) {
    seat = s;
  }

  /** What is new since the last prompt. While paying mana, the table is left out. */
  String news(Input in) {
    return seat.view.news(seat.gui.cur() != null || !(in instanceof InputPayMana)).toString();
  }

  /** The prompt as the player reads it: the question, and the answers it accepts. */
  String render(Input in, List<LegalActions.Act> acts) {
    boolean again = in == lastIn;
    if (in != null) lastIn = in; // null while a question is open in the middle of a prompt
    Ask a = seat.gui.cur();
    StringBuilder s = new StringBuilder();
    if (seat.err != null) {
      s.append("!! ").append(seat.err).append("\n");
      seat.err = null;
    }
    s.append("--- DECISION ").append(++shown).append(" ---\n");
    if (a != null) question(s, a);
    else if (in instanceof InputPassPriority) priority(s, acts);
    else {
      s.append(seat.gui.prompt).append("\n").append(seat.gui.beside());
      if (in instanceof InputLondonMulligan)
        s.append(
            "You choose this before you keep. Next you see the hand that is left, and can still"
                + " keep it or mulligan again.\n");
      if (in instanceof InputPayMana) payment(s);
      else selection(s, in, again);
    }
    return s.toString();
  }

  private void question(StringBuilder s, Ask a) {
    s.append(a.msg).append("\n");
    if (a.integer)
      s.append("Answer with one whole number from ")
          .append(a.min)
          .append(" to ")
          .append(a.max)
          .append(".\n");
    else if (a == seat.gui.vote) {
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
              ? (a.min == 0
                  ? "Answer with one number, or none.\n"
                  : a.opts.contains("GREEN")
                      ? "Answer with one number, or with a color: w u b r g.\n"
                      : "Answer with one number.\n")
              : "Answer with "
                  + (a.min == a.max ? "" + a.min : a.min + " to " + a.max)
                  + " numbers joined by commas, no spaces (e.g. 0,2)"
                  + (a.ordered ? "; ORDER MATTERS" : "")
                  + (a.ordered && a.min == a.opts.size() ? "; ok = keep the order shown" : "")
                  + (a.min == 0 ? ", or none" : "")
                  + ".\n");
    }
  }

  private void priority(StringBuilder s, List<LegalActions.Act> acts) {
    s.append("You have priority.\n").append(Deal.reminder(seat));
    seat.passing.sawTriggers();
    if (seat.passing.askedAgain)
      s.append("  The table has talked while ")
          .append(MtgTable.game.getStack().peek().getSourceCard().getName())
          .append(
              " was on top of the stack, so you can still act on it although you passed before."
                  + " This happens once.\n");
    if (Talk.left() > 0 && Takeback.whyNot(seat) == null) {
      Takeback t = Takeback.last;
      s.append("  ")
          .append(t.card)
          .append(" by P")
          .append(t.caster.idx)
          .append(" can still be taken back, because nobody has responded to it. To ask P")
          .append(t.caster.idx)
          .append(" for that: say takeback \"TEXT\"\n");
    }
    for (String x :
        CardText.groupedNamingAll(
            acts.stream()
                .filter(x -> !x.mana() && x.can())
                .map(x -> new CardText.Line(x.tok(), x.tok() + "  " + CardText.label(x.sa())))
                .toList())) s.append("  ").append(x).append("\n");
    String no =
        listed(
            acts.stream().filter(x -> !x.mana() && !x.can() && x.no() == null),
            x -> x.sa().getHostCard().getName() + " {" + CardText.costOf(x.sa()) + "}");
    if (!no.isEmpty())
      s.append(
              "  Legal timing, but the engine estimates you cannot pay or target it now (you"
                  + " may still try, e.g. after making mana): ")
          .append(no)
          .append("\n");
    String ban =
        listed(
            acts.stream().filter(x -> x.no() != null),
            x -> x.sa().getHostCard().getName() + " (" + x.no() + ")");
    if (!ban.isEmpty())
      s.append("  You cannot cast or activate these now, because of the card in brackets: ")
          .append(ban)
          .append("\n");
    String m =
        listed(
            acts.stream().filter(x -> x.mana() && x.no() == null),
            x -> x.sa().getHostCard().getName() + " (" + CardText.shortMana(x.sa()) + ")");
    if (!m.isEmpty())
      s.append(
              "  Mana abilities (usually not needed; costs are paid after you choose a spell):"
                  + " ")
          .append(m)
          .append("\n");
    String counters =
        listed(
            acts.stream().filter(LegalActions.Act::manaWithCounter),
            x -> x.sa().getHostCard().getName());
    if (!counters.isEmpty())
      s.append("  These mana abilities also put a counter, which stays when the mana is gone: ")
          .append(counters)
          .append("\n");
    String gone =
        listed(seat.actions.sacrifices(acts).stream(), x -> x.sa().getHostCard().getName());
    if (!gone.isEmpty())
      s.append(
              "  These mana abilities can sacrifice or exile a permanent that the top of the stack"
                  + " would hit, take, copy, count or make you sacrifice, before it resolves: ")
          .append(gone)
          .append("\n");
    if (Talk.left() > 0)
      s.append(
          "  say \"TEXT\" = speak to the whole table first; you get this decision back after"
              + " the talk\n");
    s.append("  pass = pass priority once")
        .append(
            MtgTable.game.getStack().isEmpty()
                ? " (moves to the next step)"
                : " (the top of the stack resolves if everyone passes) | resolve = keep passing"
                    + " until the stack is empty or an opponent casts or activates something"
                    + " | ignore = pass, and never ask again this game about this same source"
                    + " (unignore undoes that)")
        .append(
            " | yield = pass until this player's turn ends, attacks included (never skips your"
                + " own main phase from upkeep) unless an opponent casts or activates something"
                + " | nextturn = pass until your next turn, whatever happens. You still hear table"
                + " talk; if you say something there, nextturn ends\n"
                + "  When you cast or activate, you also pass priority. To keep it, end that answer"
                + " with hold.\n");
    if (MtgTable.game.getStack().isEmpty()
        && MtgTable.game.getPhaseHandler().getPlayerTurn() == seat.me) {
      if (!seat.passing.ignored().isEmpty())
        s.append("  You ignore: ").append(seat.passing.ignored()).append("\n");
      if (seat.passing.watching)
        s.append("  You watch every spell and ability of your opponents (watch:off stops that)\n");
      else if (seat.actions.canWatch(acts))
        s.append(
            "  watch:on = from now on, also ask about every spell and ability of opponents while"
                + " you have a mana ability that gives something up, even with no other answer\n");
    }
  }

  /** Actions in one line, each as its code and what the text says of it. */
  private static String listed(
      Stream<LegalActions.Act> acts, Function<LegalActions.Act, String> text) {
    return String.join(
        "; ",
        CardText.groupedNamingAll(
            acts.map(x -> new CardText.Line(x.tok(), x.tok() + " " + text.apply(x))).toList()));
  }

  private void payment(StringBuilder s) {
    s.append("  Floating: ")
        .append(
            seat.me.getManaPool().totalMana() > 0
                ? BoardView.pool(seat.me) + " (spend with w u b r g c)"
                : "none")
        .append("\n  Sources: ");
    List<CardText.Line> src = new ArrayList<>();
    for (Card c : seat.actions.payCards()) {
      List<SpellAbility> ma = seat.actions.payAbilities(c);
      for (int i = 0; i < ma.size(); i++) {
        String code = ma.size() == 1 ? "#" + c.getId() : "#" + c.getId() + ".m" + i;
        src.add(
            new CardText.Line(
                code, code + " " + c.getName() + " (" + CardText.shortMana(ma.get(i)) + ")"));
      }
    }
    s.append(String.join("; ", CardText.groupedNamingAll(src))).append("\n");
    if (lifePay()) s.append("  life = pay 2 life for one of these mana symbols\n");
    Collection<Card> plan = seat.actions.autoPay();
    if (seat.gui.okE || plan != null) {
      Set<CardText.Line> used = new LinkedHashSet<>();
      if (plan != null)
        for (Card c : plan)
          used.add(new CardText.Line("#" + c.getId(), c.getName() + "#" + c.getId()));
      List<String> auto = CardText.groupedNamingSome(List.copyOf(used));
      s.append("  ok = pay automatically")
          .append(
              !auto.isEmpty()
                  ? " using " + auto
                  : seat.me.getManaPool().totalMana() > 0 ? " with your floating mana" : "")
          .append("\n");
    }
    if (seat.gui.caE)
      s.append(
          "  cancel = do not pay (a spell or ability you are casting is taken back; a payment"
              + " that an effect asks you for counts as declined)\n");
  }

  /**
   * Who names a mana source agrees to its price, and may name a color after it: "#51.m0 g". This
   * answers the question about the price, and drops the color if the engine did not ask for one.
   * Returns true if it answered.
   */
  boolean paysPrice(Input in) {
    if (tapped == null || in == null) return false;
    String next = seat.queue.peek();
    if (in instanceof InputPayMana || in instanceof InputPassPriority) {
      if (next != null
          && isColor(next)
          && (in instanceof InputPassPriority
              || given
              || seat.me.getManaPool().getAmountOfColor(MagicColor.fromName(next)) == 0))
        seat.queue.poll();
      tapped = null;
      return false;
    }
    if (!(in instanceof InputConfirm)
        || !seat.gui.asksPrice(tapped)
        || next != null && next.matches("ok|yes|cancel|no")) return false;
    seat.onEdt(in::selectButtonOK);
    return true;
  }

  /** The player names a mana source. A color may be the next answer. */
  private void tap(Card c) {
    String next = seat.queue.peek();
    wanted = next != null && isColor(next) ? MagicColor.fromName(next) : 0;
    given = false;
    tapped = c;
  }

  /**
   * The color that the mana of this source gets, if the player named one after it and Forge would
   * pick among several by itself, otherwise 0. Forge asks nothing when a source like Command Tower
   * can pay two colors that a cost still needs, and makes the first of them. Sources that make
   * several mana of such colors are left to Forge.
   */
  byte colorOf(SpellAbility sa) {
    AbilityManaPart mana = sa.getManaPart();
    byte c = wanted;
    if (c == 0
        || sa.getHostCard() != tapped
        || mana == null
        || sa.hasParam("Amount")
        || !mana.getExpressChoice().contains(MagicColor.toShortString(c))) return 0;
    given = true;
    return c;
  }

  private static boolean isColor(String t) {
    return t.length() == 1 && "wubrg".contains(t);
  }

  /** Whether a button offers this color of mana, as when a source can make one of two. */
  private static boolean offers(String button, String t) {
    return isColor(t) && button.equalsIgnoreCase(MagicColor.toLongString(MagicColor.fromName(t)));
  }

  /** The letter that stands for a button with a color on it, for the prompt. */
  private static String letter(String button) {
    return Stream.of("w", "u", "b", "r", "g")
        .filter(x -> offers(button, x))
        .map(x -> " (or " + x + ")")
        .findFirst()
        .orElse("");
  }

  private static String code(TrackableObject o) {
    return o instanceof PlayerView p
        ? "p" + MtgTable.seatOf(p)
        : (o instanceof StackItemView ? "s" : "#") + o.getId();
  }

  /** Something the player can pick, and what the prompt says about it. */
  private record Choice(String code, String text) {
    CardText.Line line() {
      return new CardText.Line(code, code + " " + text);
    }
  }

  /** What the prompt lists. */
  private Set<Choice> choices(Input in) {
    Selection sel = seat.gui.getSelection();
    Set<Choice> r = new LinkedHashSet<>();
    for (CardView c : sel.cards()) r.add(new Choice(code(c), seat.gui.cv(c)));
    for (TrackableObject o : sel.targets())
      if (o instanceof PlayerView p) r.add(new Choice(code(p), p.getName()));
      else if (o instanceof StackItemView v)
        for (SpellAbilityStackInstance si : MtgTable.game.getStack())
          if (si.getId() == v.getId()) r.add(new Choice(code(v), CardText.copyText(si)));
    if (in instanceof InputLondonMulligan)
      seat.me
          .getCardsIn(ZoneType.Hand)
          .forEach(c -> r.add(new Choice("#" + c.getId(), c.getName())));
    if (in instanceof InputAttack) {
      for (GameEntity g : MtgTable.game.getCombat().getDefenders())
        r.add(
            new Choice(
                g instanceof Player p ? "p" + MtgTable.seatOf(p) : "#" + g.getId(),
                "attack " + g.getName() + " with the creatures you name next"));
      for (CardView c : sel.actionable())
        r.add(new Choice(code(c), "declare " + c.getCurrentState().getName() + " as attacker"));
    }
    if (in instanceof InputBlock) {
      for (Card c : MtgTable.game.getCombat().getAttackers())
        r.add(new Choice("#" + c.getId(), "choose attacker " + c.getName() + " to block"));
      for (CardView c : sel.actionable())
        r.add(
            new Choice(
                code(c), "block with " + c.getCurrentState().getName() + blockable(c.getId())));
    }
    if (!(in instanceof InputLondonMulligan
        || in instanceof InputAttack
        || in instanceof InputBlock))
      for (CardView c : sel.actionable()) r.add(new Choice(code(c), seat.gui.cv(c)));
    for (Card c : offered(in))
      r.add(
          new Choice(
              "#" + c.getId(), c.getName() + " - " + CardText.clean(in.getActivateAction(c))));
    return r;
  }

  /** The attackers this creature of the player could block now, unless it is all of them. */
  private String blockable(int id) {
    Combat c = MtgTable.game.getCombat();
    List<String> r = new ArrayList<>();
    for (Card b : seat.me.getCreaturesInPlay())
      if (b.getId() == id)
        for (Card a : c.getAttackers())
          if (c.isBlocking(b, a) || CombatUtil.canBlock(a, b, c)) r.add("#" + a.getId());
    if (r.size() == c.getAttackers().size()) return "";
    if (r.isEmpty()) return " (cannot block)";
    boolean many = r.size() > CardText.MANY;
    return " (can block only "
        + String.join(", ", many ? r.subList(0, CardText.MANY) : r)
        + (many ? ", ... " + r.size() + " attackers" : "")
        + ")";
  }

  /** The attacks or blocks this player has declared so far. */
  private List<String> declared(Input in) {
    Combat c = MtgTable.game.getCombat();
    List<CardText.Line> r = new ArrayList<>();
    for (Card a : c.getAttackers())
      if (!(in instanceof InputBlock)) {
        if (a.getController() == seat.me)
          r.add(
              new CardText.Line(
                  "#" + a.getId(),
                  a.getName() + " #" + a.getId() + " attacks " + c.getDefenderByAttacker(a)));
      } else
        for (Card b : c.getBlockers(a))
          if (b.getController() == seat.me)
            r.add(
                new CardText.Line(
                    "#" + b.getId(),
                    b.getName() + " #" + b.getId() + " blocks " + a.getName() + " #" + a.getId()));
    return CardText.groupedNamingSome(r);
  }

  private void combat(StringBuilder s, Input in, Selection sel) {
    boolean block = in instanceof InputBlock;
    if (!sel.chosen().isEmpty()) {
      TrackableObject o = sel.chosen().iterator().next();
      s.append("  the creatures you name next ")
          .append(block ? "block " : "attack ")
          .append(o instanceof CardView c ? seat.gui.cv(c) : CardText.clean(o))
          .append(
              block
                  ? ". To block another attacker, name that attacker first\n"
                  : ". To attack someone else, name them first\n");
    }
    List<String> done = declared(in);
    s.append("  declared so far: ")
        .append(done.isEmpty() ? "nothing" : String.join("; ", done))
        .append("\n  ok = finish declaring ")
        .append(
            block
                ? "blockers (block nothing if none declared)"
                : "attackers (attack with nothing if none declared)")
        .append("\n");
    if (!block && !done.isEmpty()) s.append("  cancel = take back all attackers\n");
  }

  /** Whether the player has picked this already. */
  private boolean chosen(String t) {
    return seat.gui.getSelection().chosen().stream().anyMatch(o -> code(o).equals(t));
  }

  /** Whether naming this takes back a pick. Where counters are removed, it removes one more. */
  private boolean takesBack(Input in, String t) {
    return !(in instanceof InputSelectCardToRemoveCounter) && chosen(t);
  }

  /** Whether ok keeps the targets of a copy, because the player has not picked any others. */
  private boolean keepsTargets(Input in) {
    return !copyTargets.isEmpty()
        && in != picked
        && seat.gui.caE
        && (in instanceof InputSelectTargets || in instanceof InputSelectStackItems);
  }

  private void selection(StringBuilder s, Input in, boolean again) {
    Selection sel = seat.gui.getSelection();
    boolean fighting = in instanceof InputAttack || in instanceof InputBlock;
    if (fighting) s.append(Deal.reminder(seat));
    for (String x : CardText.groupedNamingAll(choices(in).stream().map(Choice::line).toList()))
      s.append("  ").append(x).append("\n");
    if (fighting) {
      combat(s, in, sel);
      return;
    }
    if (keepsTargets(in)) {
      s.append("  ok = keep the target this copy has now: ").append(copyTargets).append("\n");
      return;
    }
    if (!sel.chosen().isEmpty())
      s.append("  chosen so far")
          .append(
              !again
                  ? " (pre-selected by the engine, not by you; pick others if you want"
                      + " something else)"
                  : "")
          .append(": ")
          .append(
              String.join(
                  ", ",
                  CardText.groupedNamingAll(
                      sel.chosen().stream()
                          .map(o ->
                              o instanceof CardView c
                                  ? seat.gui.line(c)
                                  : new CardText.Line(code(o), CardText.clean(o)))
                          .toList())))
          .append("\n");
    if (seat.gui.okE)
      s.append("  ok = ")
          .append(
              seat.gui.okL
                  + letter(seat.gui.okL)
                  + (declines(in)
                      ? " - you have chosen NOTHING, so this "
                          + (in instanceof InputSelectTargets ? "picks no target" : "declines")
                          + " (inside a sequence use none instead)"
                      : ""))
          .append("\n");
    if (seat.gui.caE)
      s.append("  cancel = ").append(seat.gui.caL).append(letter(seat.gui.caL)).append("\n");
  }

  /**
   * Cards the engine accepts here without listing them as selectable: for convoke and improvise,
   * and to remove counters from among several cards. There ok works only if X is 0, and then a card
   * would still lose a counter.
   */
  private List<Card> offered(Input in) {
    List<Card> r = new ArrayList<>();
    if (in instanceof InputSelectCardsForConvokeOrImprovise
        || in instanceof InputSelectCardToRemoveCounter && !seat.gui.okE)
      for (Card c : seat.me.getCardsIn(ZoneType.Battlefield))
        if (in.getActivateAction(c) != null) r.add(c);
    return r;
  }

  /** Whether ok would take a target that the engine suggests, although there are others. */
  private boolean suggests(Input in) {
    return in instanceof InputSelectStackItems
        && in != picked
        && !seat.gui.getSelection().chosen().isEmpty()
        && choices(in).size() > 1;
  }

  private boolean declines(Input in) {
    Selection sel = seat.gui.getSelection();
    return (in instanceof InputSelectManyBase || in instanceof InputSelectTargets)
        && sel.chosen().isEmpty()
        && (!sel.cards().isEmpty() || !sel.targets().isEmpty() || !offered(in).isEmpty());
  }

  private boolean lifePay() {
    return seat.gui.prompt != null && seat.gui.prompt.toLowerCase().contains("life total");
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
      if (e == null) seat.queue.addFirst(t);
      return e;
    }
    if (t.length() > 1 && t.endsWith("+")) {
      String b = t.substring(0, t.length() - 1);
      if (seat.gui.ask == null && in instanceof InputPassPriority) return null;
      String k = kind(in), e = runAnswer(in, acts, b);
      if (e == null) seat.queue.addFirst("\1" + b + "\1" + k);
      return e;
    }
    if (t.matches("any\\d+")) {
      Ask a = seat.gui.ask;
      if (a == null || a.integer || a.text)
        return "'" + t + "' works only when you are asked to pick from a numbered list.";
      int n = Integer.parseInt(t.substring(3));
      List<Integer> r = new ArrayList<>();
      Loop l = Loop.current != null && Loop.current.owner == seat ? Loop.current : null;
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

  /** Uses one answer. Returns what is wrong with it, or null. */
  private String exec(Input in, List<LegalActions.Act> acts, String t) {
    Ask a = seat.gui.cur();
    if (t.equals("hold")
        && !(in instanceof InputPassPriority)
        && (a == null || a != seat.gui.vote && !a.text)) {
      seat.passing.askNext(); // the spell asks something first
      return null;
    }
    if (a != null) return a == seat.gui.vote ? castVote(a, t) : answerQuestion(a, t);
    if (in instanceof InputPassPriority pp) return answerPriority(pp, acts, t);
    if (in instanceof InputConfirm && offers(seat.gui.okL, t)) t = "ok";
    if (in instanceof InputConfirm && offers(seat.gui.caL, t)) t = "cancel";
    if (keepsTargets(in) && t.matches("ok|yes|auto|none")) t = "cancel";
    if (in instanceof InputAttack || in instanceof InputBlock) {
      boolean attack = in instanceof InputAttack, nothing = declared(in).isEmpty();
      // Forge's button for this would attack with everything.
      if (attack && nothing && t.matches("cancel|no"))
        return "You have not declared an attacker, so there is nothing to cancel. To attack with"
            + " nothing, answer none.";
      if (nothing && seat.seqLen > 1 && t.matches("ok|yes|auto"))
        return "You have declared no "
            + (attack ? "attackers" : "blockers")
            + ", and an ok inside a sequence may have been meant for another prompt. To "
            + (attack ? "attack" : "block")
            + " with nothing, answer none.";
      if (nothing && t.equals("none")) {
        seat.onEdt(in::selectButtonOK);
        return null;
      }
    }
    if (in instanceof InputConfirmMulligan
        && t.matches("cancel|no")
        && seat.queue.size() < seat.seqLen - 1)
      return "This would mulligan the hand you now have. Read it first, then answer this alone.";
    if (t.equals("ok") || t.equals("yes") || t.equals("auto")) {
      if (!seat.gui.okE && !(in instanceof InputPayMana && seat.actions.autoPay() != null))
        return "'ok' is not available now.";
      if (seat.seqLen > 1 && declines(in))
        return "This prompt is an optional choice and you have chosen nothing, so ok would"
            + " decline it. Pick a card, or answer none to decline.";
      if (seat.seqLen > 1 && suggests(in))
        return "This target has not been named by you: the engine suggests the first of several."
            + " Name yours, or answer ok alone to take the suggestion.";
      seat.onEdt(in::selectButtonOK);
      return null;
    }
    if (t.equals("none") && seat.gui.okE && declines(in)) {
      seat.onEdt(in::selectButtonOK);
      return null;
    }
    if (t.equals("cancel") || t.equals("no")) {
      if (!seat.gui.caE) return "'cancel' is not available now.";
      seat.onEdt(in::selectButtonCancel);
      return null;
    }
    return in instanceof InputPayMana pm ? answerPayment(pm, t) : answerSelection(in, t);
  }

  private String answerQuestion(Ask a, String t) {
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

  private String answerPriority(InputPassPriority pp, List<LegalActions.Act> acts, String t) {
    SpellAbilityStackInstance top =
        MtgTable.game.getStack().isEmpty() ? null : MtgTable.game.getStack().peek();
    if (top == null && (t.equals("resolve") || t.equals("ignore")))
      return seat.seqLen > 1 ? null : "The stack is already empty. Use pass or yield to move on.";
    if (top == null && seat.seqLen > 1 && t.equals("ok")) return null;
    if (top == null && seat.seqLen > 1 && t.equals("pass"))
      return "Your sequence's pass was not used: the stack is already empty, so passing would"
          + " have moved to the next step. Send pass alone if you want that.";
    switch (t) {
      case "pass":
      case "ok":
        break;
      case "resolve":
        seat.passing.resolve();
        break;
      case "yield":
        seat.passing.yieldTurn();
        break;
      case "ignore":
        if (top != null) seat.passing.ignore(top);
        break;
      case "nextturn":
        seat.passing.untilNextTurn();
        break;
      case "unignore":
        seat.passing.unignore();
        return stay();
      case "upkeep:on":
      case "upkeep:off":
        seat.passing.upkeeps = t.equals("upkeep:on");
        return stay();
      case "watch:on":
      case "watch:off":
        seat.passing.watching = t.equals("watch:on");
        return stay();
      case "hold":
        return stay();
      default:
        List<LegalActions.Act> m =
            acts.stream().filter(x -> x.tok().equals(t) || x.tok().startsWith(t + ".")).toList();
        if (m.size() > 1 && m.stream().anyMatch(x -> x.no() == null))
          m = m.stream().filter(x -> x.no() == null).toList();
        if (m.size() > 1) {
          List<LegalActions.Act> nm = m.stream().filter(x -> !x.mana()).toList();
          if (nm.size() == 1) m = nm;
        }
        if (m.isEmpty())
          return "'"
              + t
              + "' is not an available action now."
              + (top == null
                  ? ""
                  : " " + top.getSourceCard().getName() + " is still on top of the stack.");
        if (m.size() > 1)
          return t
              + " has several abilities: use "
              + m.stream().map(LegalActions.Act::tok).collect(Collectors.joining(" or "))
              + ".";
        SpellAbility sa = m.get(0).sa();
        if (m.get(0).mana()) tap(sa.getHostCard());
        seat.onEdt(() -> pp.selectAbility(sa));
        return null;
    }
    seat.pass(pp);
    return null;
  }

  /** For answers that do not use the priority: shows it again, or goes on with the next answer. */
  private String stay() {
    if (seat.queue.isEmpty()) seat.passing.askNext();
    return null;
  }

  private String answerPayment(InputPayMana pm, String t) {
    if (t.length() == 1 && "wubrgc".contains(t)) {
      byte c = t.equals("c") ? (byte) ManaAtom.COLORLESS : MagicColor.fromName(t);
      if (seat.me.getManaPool().getAmountOfColor(c) == 0) return "No " + t + " mana is floating.";
      seat.onEdt(() -> pm.useManaFromPool(c));
      return null;
    }
    for (Card c : seat.actions.payCards()) {
      String no = t.matches("#" + c.getId() + "(\\.m\\d+)?") ? seat.actions.payBlocker(c) : null;
      if (no != null) return no + " forbids the mana ability of " + c.getName() + ".";
      List<SpellAbility> ma = seat.actions.payAbilities(c);
      for (int i = 0; i < ma.size(); i++)
        if (t.equals("#" + c.getId() + ".m" + i) || ma.size() == 1 && t.equals("#" + c.getId())) {
          SpellAbility sa = ma.get(i);
          tap(c);
          seat.onEdt(() -> {
            if (!pm.selectAbility(sa)) seat.err = c.getName() + " cannot pay for this cost.";
          });
          return null;
        }
    }
    if (t.equals("life")) {
      if (!lifePay()) return "This cost cannot be paid with life.";
      seat.onEdt(() -> pm.selectPlayer(seat.me, null));
      return null;
    }
    return "'"
        + t
        + "' is not a usable mana source. Use one of the listed codes, such as #12 or #12.m1.";
  }

  private String answerSelection(Input in, String t) {
    try {
      if (!t.matches("p\\d|[s#]\\d+")) return "'" + t + "' is not a valid answer here.";
      if (choices(in).stream().noneMatch(x -> x.code().equals(t))
          && !takesBack(in, t)
          && !inCombat(in, t)) return t + " is not one of the choices.";
      picked = in;
      if (t.startsWith("p")) {
        Player p = MtgTable.game.getRegisteredPlayers().get(Integer.parseInt(t.substring(1)));
        seat.onEdt(() -> in.selectPlayer(p, null));
        return null;
      }
      if (t.startsWith("s")) {
        int id = Integer.parseInt(t.substring(1));
        for (SpellAbilityStackInstance si : MtgTable.game.getStack())
          if (si.getId() == id) {
            SpellAbility sa = si.getSpellAbility();
            seat.onEdt(() -> {
              if (!in.selectAbility(sa)) seat.err = "That stack item cannot be chosen.";
            });
            return null;
          }
        return "No stack item " + t + ".";
      }
      int id = Integer.parseInt(t.substring(1));
      Card c = null;
      for (Card x : MtgTable.game.getCardsInGame()) if (x.getId() == id) c = x;
      if (c == null) c = MtgTable.game.findById(id);
      if (c == null) return "No card " + t + ".";
      Card f = c;
      boolean undo = takesBack(in, t);
      String blocks = in instanceof InputBlock ? blockable(id) : "";
      seat.onEdt(() -> {
        if (!in.selectCard(f, null, null) && !undo)
          seat.err =
              f.getName()
                  + " "
                  + t
                  + " was not accepted. "
                  + (blocks.isEmpty()
                      ? "The prompt may say why."
                      : "It cannot block the attacker you are on" + blocks + ".");
      });
      return null;
    } catch (RuntimeException e) {
      return "Could not use '" + t + "': " + e;
    }
  }

  /**
   * In combat a player can also name their other creatures: to take back an attacker or blocker, or
   * to be told why one cannot attack.
   */
  private boolean inCombat(Input in, String t) {
    return (in instanceof InputAttack || in instanceof InputBlock)
        && seat.me.getCreaturesInPlay().stream().anyMatch(c -> t.equals("#" + c.getId()));
  }

  /**
   * What kind of prompt this is, without card numbers, so that "the same question again" can be
   * recognised.
   */
  String kind(Input in) {
    Ask a = seat.gui.ask;
    return (a != null ? a.msg : in == null ? "" : in.getClass().getSimpleName() + seat.gui.prompt)
        .replaceAll("\\d+", "");
  }

  private String castVote(Ask a, String t) {
    t = t.toLowerCase().trim();
    Loop l = Loop.current;
    if (l == null) {
      seat.gui.vote = null;
      return null;
    }
    if (t.equals("agree") || t.equals("yes") || t.equals("ok")) {
      l.agree(seat, Integer.MAX_VALUE);
      seat.gui.vote = null;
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
      l.agree(seat, k);
      seat.gui.vote = null;
      return null;
    }
    return "Answer agree, or stop:K with a whole number K.";
  }

  /** The answer for a player who does not give one. */
  String fallback(Input in) {
    Ask a = seat.gui.cur();
    if (a != null && a == seat.gui.vote) return "agree";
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
        : seat.gui.okE
            ? "ok"
            : seat.gui.caE
                ? "cancel"
                : choices(in).stream()
                    .map(Choice::code)
                    .filter(x -> !chosen(x))
                    .findFirst()
                    .orElse("cancel");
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
