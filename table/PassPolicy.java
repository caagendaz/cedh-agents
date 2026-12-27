import forge.game.*;
import forge.game.card.*;
import forge.game.combat.*;
import forge.game.phase.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.zone.*;
import java.util.*;
import java.util.stream.*;

/** Decides when one player is asked for priority, and when the table passes for them. */
final class PassPolicy {
  enum Kind {
    NONE,
    RESOLVE,
    YIELD,
    END_STEP,
    NEXT_TURN
  }

  /**
   * How long this player passes without being asked. phase and turn: when they said so. stackMark:
   * the newest item an opponent had on the stack then; anything newer ends it. had: for END_STEP,
   * the cards they had then and where, so that a new one can end it.
   */
  record Mode(Kind kind, PhaseType phase, PlayerTurn turn, int stackMark, Set<String> had) {}

  static final Mode NONE = new Mode(Kind.NONE, null, null, 0, Set.of());

  private final Seat seat;
  volatile Mode mode = NONE;

  /** Sources this player does not want to be asked about, for the whole game. */
  private final Set<String> ignored = new LinkedHashSet<>();

  /** Triggers this player has seen on the stack, as turn|source. */
  private final Set<String> triggersSeen = new HashSet<>();

  /** Whether this player wants to be asked in opponents' upkeeps. */
  boolean upkeeps;

  /**
   * Whether this player wants to be asked about every spell and ability of an opponent while they
   * have a mana ability that gives something up, see {@link LegalActions#canWatch}.
   */
  boolean watching;

  /** The newest item of their own on the stack that this player has passed or held priority for. */
  private int ownSeen;

  /** The stack during which this player was last asked because of a fight. */
  private int fightAsked = -1;

  /** Whether the next priority must be shown whatever it offers. */
  private volatile boolean mustAsk;

  /** The top of the stack when this player last passed, or -1 if the stack was empty. */
  private int passedOn = -1;

  /** The stack item this player may act on again, because the table has talked about it. */
  private int again = -1;

  /** Whether the open prompt is there because of that. */
  boolean askedAgain;

  /** What the open prompt offers besides mana abilities, as far as this player could pay for it. */
  private List<LegalActions.Act> options = List.of();

  /** The codes of what this player last passed on, in which player's turn, and how often. */
  private String passedUp = "";

  private PlayerTurn passedUpIn;
  private int passedUpTimes;

  PassPolicy(Seat s) {
    seat = s;
  }

  void resolve() {
    mode = now(Kind.RESOLVE);
  }

  void yieldTurn() {
    mode = now(Kind.YIELD);
  }

  /**
   * Passes until the end step before this player's next turn. An attack on them, an opponent's item
   * that targets something of theirs, or a card they did not have yet ends it sooner.
   */
  void untilEndStep() {
    mode = now(Kind.END_STEP);
  }

  /** Passes without being asked until this player's next turn. */
  void untilNextTurn() {
    mode = now(Kind.NEXT_TURN);
  }

  private Mode now(Kind k) {
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    Set<String> had = k == Kind.END_STEP ? new HashSet<>() : Set.of();
    if (k == Kind.END_STEP) {
      for (ZoneType z :
          List.of(
              ZoneType.Hand,
              ZoneType.Battlefield,
              ZoneType.Command,
              ZoneType.Graveyard,
              ZoneType.Exile)) for (Card c : seat.me.getCardsIn(z)) had.add(place(c));
      for (LegalActions.Act x : options) had.add(place(x.sa().getHostCard()));
    }
    return new Mode(k, ph.getPhase(), PlayerTurn.now(), oppStackMax(), had);
  }

  private static String place(Card c) {
    return c.getId() + "|" + (c.getZone() == null ? "" : c.getZone().getZoneType());
  }

  /** Whether they passed for the rest of this player's turn. */
  boolean yielding() {
    return (mode.kind == Kind.YIELD || lasting()) && mode.turn == PlayerTurn.now();
  }

  /** Whether their way of passing goes on in the turns of other players. */
  private boolean lasting() {
    return mode.kind == Kind.END_STEP || mode.kind == Kind.NEXT_TURN;
  }

  /** From now on, passes without asking when this source is on top of the stack. */
  void ignore(SpellAbilityStackInstance si) {
    ignored.add(key(si));
  }

  void unignore() {
    ignored.clear();
  }

  /** The ignored sources for the prompt, or an empty text. */
  String ignored() {
    return ignored.stream().map(k -> k.replace('|', ' ')).collect(Collectors.joining("; "));
  }

  /** Shows the next priority whatever it offers. */
  void askNext() {
    mode = NONE;
    mustAsk = true;
  }

  /**
   * What a player says at the table can lead to a deal, so it ends endstep and nextturn. A takeback
   * agreed in the same conversation must not bring them back.
   */
  void spoke() {
    if (!lasting()) return;
    mode = NONE;
    Takeback t = Takeback.last;
    if (t != null) t.forgetMode(seat);
  }

  /** The item on top of the stack, or -1. */
  static int top() {
    SpellAbilityStackInstance si = MtgTable.game.getStack().peek();
    return si == null ? -1 : si.getId();
  }

  /** Remembers what this player passes on. */
  void passes() {
    passedOn = top();
  }

  /** The player's answer to the open prompt is to pass. Counts how often they pass on the same. */
  void declines() {
    String codes = codes();
    PlayerTurn turn = PlayerTurn.now();
    passedUpTimes = turn == passedUpIn && codes.equals(passedUp) ? passedUpTimes + 1 : 1;
    passedUpIn = turn;
    passedUp = codes;
  }

  private String codes() {
    return options.stream().map(LegalActions.Act::tok).collect(Collectors.joining(" "));
  }

  /**
   * Whether to remind this player of endstep: once in each player's turn, after they have passed
   * twice on the same abilities. Not with a card in hand to use, which may be an answer to the next
   * spell, and not where endstep would give up their own main phase or changes nothing.
   */
  boolean remindsOfEndStep() {
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    return passedUpTimes == 2
        && passedUpIn == PlayerTurn.now()
        && !watching
        && !options.isEmpty()
        && codes().equals(passedUp)
        && options.stream()
            .noneMatch(x -> x.sa().isSpell() || x.sa().getHostCard().isInZone(ZoneType.Hand))
        && (ph.getPlayerTurn() == seat.me
            ? ph.getPhase().isBefore(PhaseType.MAIN1)
            : !beforeOwnTurn(ph));
  }

  /** Whether this is the end step before this player's next turn. */
  private boolean beforeOwnTurn(PhaseHandler ph) {
    return ph.getPhase() == PhaseType.END_OF_TURN && ph.getNextTurn() == seat.me;
  }

  boolean hasPassedOn(int item) {
    return passedOn == item;
  }

  /** Asks this player about the item on top of the stack again, even after resolve or yield. */
  void askAgain() {
    again = top();
  }

  /** Whether this player still has to be asked about this fight. Each stack asks them once. */
  boolean unasked(Fight f) {
    return f.by != seat.idx && fightAsked != StackWatch.stackNo;
  }

  void asked() {
    fightAsked = StackWatch.stackNo;
  }

  /** Lets the next fight count as new, because a spell was taken back. */
  void forgetFight() {
    fightAsked = -1;
  }

  /** Remembers the triggers this player has now been shown on the stack. */
  void sawTriggers() {
    for (SpellAbilityStackInstance si : MtgTable.game.getStack())
      if (si.isTrigger()) triggersSeen.add(turnKey(si));
  }

  private String turnKey(SpellAbilityStackInstance si) {
    return PlayerTurn.now() + "|" + key(si);
  }

  /** Null if this priority should be passed without asking; otherwise the actions on offer. */
  List<LegalActions.Act> priorityActions() {
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    PlayerTurn turn = PlayerTurn.now();
    boolean mine = ph.getPlayerTurn() == seat.me, empty = MtgTable.game.getStack().isEmpty();
    boolean justPlayed = justPlayed();
    askedAgain = !empty && again == top();
    again = -1;
    options = List.of();
    if (mustAsk || "hold".equals(seat.queue.peek())) {
      mustAsk = false;
      mode = NONE;
      return seat.actions.acts();
    }
    // Tournament rule 4.2: who adds to the stack also passes priority, unless they say they hold
    // it.
    if (justPlayed && Loop.current == null && seat.queue.isEmpty()) return null;
    if ((mode.kind == Kind.YIELD || mode.kind == Kind.END_STEP)
        && mine
        && empty
        && ph.getPhase() == PhaseType.MAIN1
        && mode.phase != null
        && mode.phase.isBefore(PhaseType.MAIN1)) mode = NONE;
    if (mode.kind == Kind.YIELD && mode.turn != turn
        || mode.kind == Kind.RESOLVE && empty
        || lasting() && mine && mode.turn != turn
        || mode.kind == Kind.END_STEP
            && beforeOwnTurn(ph)
            && !(mode.turn == turn && mode.phase == PhaseType.END_OF_TURN)) mode = NONE;
    if (mode.kind == Kind.NEXT_TURN) return null;
    if (mode.kind == Kind.YIELD && empty) return null;
    boolean toEndStep = mode.kind == Kind.END_STEP;
    if (mode.kind != Kind.NONE && !toEndStep && !askedAgain && !stirred()) return null;
    // Answers left over from the player's last reply are used at this priority, so that they do
    // not reach a later turn unseen. They wait only while the player passes by resolve, yield,
    // endstep or nextturn, and while something of the player's own is on the stack.
    if (!seat.queue.isEmpty() && !toEndStep && !ownOnStack()) {
      mode = NONE;
      return seat.actions.acts();
    }
    if (!empty && ignored.contains(key(MtgTable.game.getStack().peek())) && !Loop.stopping(seat))
      return null;
    if (empty) {
      PhaseType p = ph.getPhase();
      if (mine) {
        if (p != PhaseType.UPKEEP
            && p != PhaseType.MAIN1
            && p != PhaseType.MAIN2
            && p != PhaseType.END_OF_TURN
            && p != PhaseType.COMBAT_DECLARE_BLOCKERS
            && !((p == PhaseType.COMBAT_DAMAGE || p == PhaseType.COMBAT_FIRST_STRIKE_DAMAGE)
                && seat.actions.acts().stream()
                    .anyMatch(x ->
                        x.can()
                            && !x.mana()
                            && CardText.costOf(x.sa())
                                .toLowerCase()
                                .contains("unblocked attacker")))) return null;
      } else if (!(p == PhaseType.UPKEEP && upkeeps)
          && p != PhaseType.END_OF_TURN
          && !(p == PhaseType.COMBAT_DECLARE_ATTACKERS && attacked())) return null;
    }
    List<LegalActions.Act> a = seat.actions.acts();
    boolean main = mine && empty && ph.getPhase() == PhaseType.MAIN1;
    int most = seat.actions.mostMana(a);
    String cols = seat.actions.colours(a);
    options =
        a.stream()
            .filter(x ->
                !x.mana()
                    && x.no() == null
                    && (main || x.can() || seat.actions.couldPay(x.sa(), most, cols)))
            .toList();
    if (toEndStep
        && !(empty && !mine && ph.getPhase() == PhaseType.COMBAT_DECLARE_ATTACKERS)
        && !aimedAt()
        && options.stream().allMatch(x -> mode.had.contains(place(x.sa().getHostCard()))))
      return null;
    boolean any =
        !options.isEmpty()
            || a.stream().anyMatch(x -> x.manaWithCounter() && (main || !mine && empty))
            || !seat.actions.sacrifices(a).isEmpty()
            || watching
                && !empty
                && isNews(MtgTable.game.getStack().peek())
                && seat.actions.canWatch(a);
    Takeback tk = Takeback.last;
    if (tk != null
        && tk.hits(seat)
        && Takeback.whyNot(seat) == null
        && Talk.left() > 0
        && tk.prompted.add(seat.idx)) any = true;
    if (!any) return null;
    mode = NONE;
    return a;
  }

  /**
   * True once for each spell or ability of their own, if this player finds it on top of the stack
   * at their first priority after it. With a trigger above it they are asked as usual, both then
   * and when that has resolved.
   */
  private boolean justPlayed() {
    SpellAbilityStackInstance own = null;
    for (SpellAbilityStackInstance si : MtgTable.game.getStack())
      if (si.getActivatingPlayer() == seat.me
          && !si.isTrigger()
          && (own == null || si.getId() > own.getId())) own = si;
    if (own == null || own.getId() <= ownSeen) return false;
    ownSeen = own.getId();
    return own == MtgTable.game.getStack().peek();
  }

  /**
   * Whether a spell, ability or trigger of this player is still on the stack. A trigger counts, so
   * that the second of two creatures in one answer waits for the first one's enters trigger. The
   * player is still asked there if they could cast something, and the second creature is then
   * refused.
   */
  private boolean ownOnStack() {
    for (SpellAbilityStackInstance si : MtgTable.game.getStack())
      if (si.getActivatingPlayer() == seat.me) return true;
    return false;
  }

  /** True for an opponent's item, but for a trigger only the first time in a player's turn. */
  private boolean isNews(SpellAbilityStackInstance si) {
    return si.getActivatingPlayer() != seat.me
        && (!si.isTrigger() || !triggersSeen.contains(turnKey(si)));
  }

  /**
   * True if an opponent has cast or activated something since this player's resolve or yield. A
   * trigger counts only if it targets this player or something of theirs, or if they have not seen
   * it in this player's turn.
   */
  private boolean stirred() {
    for (SpellAbilityStackInstance si : MtgTable.game.getStack())
      if (si.getId() > mode.stackMark
          && (isNews(si) || si.getActivatingPlayer() != seat.me && targets(si, seat.me)))
        return true;
    return false;
  }

  /** True if an opponent has targeted this player or something of theirs since their endstep. */
  private boolean aimedAt() {
    for (SpellAbilityStackInstance si : MtgTable.game.getStack())
      if (si.getId() > mode.stackMark
          && si.getActivatingPlayer() != seat.me
          && targets(si, seat.me)) return true;
    return false;
  }

  /** True if this targets the player, or a spell, ability or permanent of theirs. */
  static boolean targets(SpellAbilityStackInstance si, Player p) {
    try {
      for (TargetChoices t : si.getSpellAbility().getAllTargetChoices())
        for (GameObject o : t)
          if (o == p
              || o instanceof Card c && c.getController() == p
              || o instanceof SpellAbility a && a.getActivatingPlayer() == p) return true;
    } catch (RuntimeException e) {
      Transcript.checkFailed("the targets on the stack", e);
    }
    return false;
  }

  /** One player has answered another. by: the seat that did. text: what happened. */
  record Fight(int by, String text) {}

  /**
   * The fight on the stack, or null: a player has just answered another one, with a spell on top of
   * the other's spell, or with anything that targets something of theirs on the stack. The table
   * then talks before anyone passes, see {@link Talk#fight}. Everyone can see a fight, so asking
   * those with nothing to cast gives no hand away.
   */
  static Fight fight() {
    try {
      List<SpellAbilityStackInstance> l = new ArrayList<>();
      for (SpellAbilityStackInstance si : MtgTable.game.getStack()) l.add(si);
      while (!l.isEmpty() && l.get(0).isTrigger()) l.remove(0);
      if (l.isEmpty()) return null;
      SpellAbilityStackInstance top = l.get(0);
      for (SpellAbilityStackInstance si : l.subList(1, l.size()))
        if (si.getActivatingPlayer() != top.getActivatingPlayer()
            && (top.isSpell() && si.isSpell() || aims(top, si)))
          return new Fight(
              MtgTable.seatOf(top.getActivatingPlayer()),
              "P"
                  + MtgTable.seatOf(top.getActivatingPlayer())
                  + (aims(top, si) ? " has answered P" : " has responded to P")
                  + MtgTable.seatOf(si.getActivatingPlayer())
                  + "'s "
                  + si.getSourceCard().getName()
                  + " with "
                  + top.getSourceCard().getName()
                  + ".");
    } catch (RuntimeException e) {
      Transcript.checkFailed("who has answered whom", e);
    }
    return null;
  }

  /** True if a targets b, which is lower on the stack. */
  private static boolean aims(SpellAbilityStackInstance a, SpellAbilityStackInstance b) {
    for (TargetChoices t : a.getSpellAbility().getAllTargetChoices())
      for (GameObject o : t)
        if (o instanceof SpellAbility x
            && x.getHostCard() == b.getSourceCard()
            && x.getActivatingPlayer() == b.getActivatingPlayer()) return true;
    return false;
  }

  private String key(SpellAbilityStackInstance si) {
    return si.getActivatingPlayer().getName()
        + "|"
        + (si.isSpell() ? "spell" : si.isTrigger() ? "trigger" : "ability")
        + "|"
        + si.getSourceCard().getName();
  }

  private int oppStackMax() {
    int m = 0;
    for (SpellAbilityStackInstance si : MtgTable.game.getStack())
      if (si.getActivatingPlayer() != seat.me) m = Math.max(m, si.getId());
    return m;
  }

  private boolean attacked() {
    Combat c = MtgTable.game.getCombat();
    if (c == null) return false;
    for (Card a : c.getAttackers()) if (c.getDefenderPlayerByAttacker(a) == seat.me) return true;
    return false;
  }
}
