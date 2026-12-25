import forge.game.card.*;
import forge.game.combat.*;
import forge.game.phase.*;
import forge.game.spellability.*;
import java.util.*;

/** Decides when one player is asked for priority, and when the table passes for them. */
final class PassPolicy {
  enum Kind {
    NONE,
    RESOLVE,
    YIELD
  }

  /**
   * How long this player passes without being asked. phase and turn: when they said so. stackMark:
   * the newest item an opponent had on the stack then; anything newer ends it.
   */
  record Mode(Kind kind, PhaseType phase, int turn, int stackMark) {}

  private static final Mode NONE = new Mode(Kind.NONE, null, -1, 0);

  private static final Set<String> KEY =
      Set.of(
          "Ad Nauseam",
          "Necropotence",
          "Necrodominance",
          "Thassa's Oracle",
          "Demonic Consultation",
          "Tainted Pact",
          "Doomsday",
          "Enter the Infinite",
          "Underworld Breach",
          "Brain Freeze",
          "Grinding Station",
          "Yawgmoth's Will",
          "Mnemonic Betrayal",
          "Final Fortune",
          "Last Chance",
          "Finale of Devastation",
          "Rhystic Study",
          "Insidious Dreams",
          "Oboro Breezecaller",
          "Beseech the Mirror",
          "Wheel of Fortune",
          "Intuition",
          "Silence",
          "Grand Abolisher",
          "Ranger-Captain of Eos",
          "Seedborn Muse",
          "Nyxbloom Ancient",
          "Freed from the Real",
          "Basalt Monolith",
          "Pili-Pala",
          "Chord of Calling",
          "Eldritch Evolution",
          "Temporal Trespass",
          "Vibrance",
          "Borne Upon a Wind");

  private final Seat seat;
  volatile Mode mode = NONE;
  private final Set<String> ignored = new HashSet<>();
  private int ignoredTurn = -1;
  private final Set<String> keyAsked = new HashSet<>();

  /** Whether the next priority must be shown whatever it offers. */
  private boolean mustAsk;

  PassPolicy(Seat s) {
    seat = s;
  }

  void resolve() {
    mode = now(Kind.RESOLVE);
  }

  void yieldTurn() {
    mode = now(Kind.YIELD);
  }

  private Mode now(Kind k) {
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    return new Mode(k, ph.getPhase(), ph.getTurn(), oppStackMax());
  }

  /** Whether they passed for the rest of this turn. */
  boolean yielding() {
    return mode.kind == Kind.YIELD && mode.turn == MtgTable.game.getPhaseHandler().getTurn();
  }

  /** Passes without asking for the rest of the turn when this source is on top of the stack. */
  void ignore(SpellAbilityStackInstance si) {
    ignored.add(key(si));
  }

  /** Forgets every standing order to pass. */
  void reset() {
    mode = NONE;
    ignored.clear();
  }

  /** The same, and shows the next priority whatever it offers. */
  void askNext() {
    reset();
    mustAsk = true;
  }

  /** Lets a card that was taken back count as new when it is cast again. */
  void forgetKeyCard(String card) {
    keyAsked.removeIf(k -> k.endsWith("|" + card));
  }

  /** Null if this priority should be passed without asking; otherwise the actions on offer. */
  List<LegalActions.Act> priorityActions() {
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    int turn = ph.getTurn();
    if (ignoredTurn != turn) {
      ignored.clear();
      ignoredTurn = turn;
    }
    if (mustAsk) {
      mustAsk = false;
      mode = NONE;
      return seat.actions.acts();
    }
    boolean mine = ph.getPlayerTurn() == seat.me, empty = MtgTable.game.getStack().isEmpty();
    if (mode.kind == Kind.YIELD
        && mine
        && empty
        && ph.getPhase() == PhaseType.MAIN1
        && mode.phase != null
        && mode.phase.isBefore(PhaseType.MAIN1)) mode = NONE;
    if (mode.kind == Kind.YIELD && mode.turn != turn || mode.kind == Kind.RESOLVE && empty)
      mode = NONE;
    if (mode.kind == Kind.YIELD && (empty || oppStackMax() <= mode.stackMark)) return null;
    if (mode.kind == Kind.RESOLVE && oppStackMax() <= mode.stackMark) return null;
    if (!empty && ignored.contains(key(MtgTable.game.getStack().peek()))) return null;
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
      } else if (p != PhaseType.UPKEEP
          && p != PhaseType.END_OF_TURN
          && !(p == PhaseType.COMBAT_DECLARE_ATTACKERS && attacked())) return null;
    }
    List<LegalActions.Act> a = seat.actions.acts();
    boolean main = mine && empty && ph.getPhase() == PhaseType.MAIN1;
    int most = seat.actions.mostMana(a);
    String cols = seat.actions.colours(a);
    boolean any =
        a.stream()
            .anyMatch(x ->
                !x.mana()
                    && x.no() == null
                    && (main || x.can() || seat.actions.couldPay(x.sa(), most, cols)));
    String key = keySpell();
    if (key != null && Talk.left() > 0 && keyAsked.add(turn + "|" + key)) any = true;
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
   * Set if the top of the stack is an opponent's card that often decides the game. Every opponent
   * is then asked once, even with nothing to cast, so that anyone can talk or bluff.
   */
  String keySpell() {
    try {
      if (MtgTable.game.getStack().isEmpty()) return null;
      SpellAbilityStackInstance si = MtgTable.game.getStack().peek();
      return si.getActivatingPlayer() != seat.me
              && si.getSourceCard() != null
              && KEY.contains(si.getSourceCard().getName())
          ? key(si)
          : null;
    } catch (RuntimeException e) {
      return null;
    }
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
