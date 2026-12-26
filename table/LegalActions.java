import forge.ai.*;
import forge.game.card.*;
import forge.game.cost.*;
import forge.game.mana.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.staticability.*;
import forge.game.zone.*;
import forge.gamemodes.match.input.*;
import java.util.*;
import java.util.function.*;

/** What one player could cast or activate now, and what it would take to pay for it. */
final class LegalActions {
  /** tok: its code. no: the card that forbids this action, or null. */
  record Act(String tok, SpellAbility sa, boolean mana, boolean can, String no) {
    /**
     * A mana ability that puts a counter on something, such as that of Wall of Roots. The counter
     * stays when the mana is gone, so it can be worth using with nothing to pay for.
     */
    boolean manaWithCounter() {
      return mana && no == null && sa.getPayCosts().hasSpecificCostType(CostPutCounter.class);
    }

    /**
     * A mana ability that gives up or changes something besides mana and life, such as those of
     * Lotus Petal, Phyrexian Tower or Wall of Roots.
     */
    boolean manaAtACost() {
      return mana
          && no == null
          && sa.getPayCosts().getCostParts().stream()
              .anyMatch(p ->
                  !(p instanceof CostPartMana || p instanceof CostTap || p instanceof CostPayLife));
    }

    /** A mana ability that can sacrifice or exile this permanent, such as Phyrexian Altar's. */
    boolean manaFrom(Card c) {
      if (!mana || no != null) return false;
      for (CostPart p : sa.getPayCosts().getCostParts())
        if ((p instanceof CostSacrifice && c.canBeSacrificedBy(sa, false)
                || p instanceof CostExile e
                    && e.getFrom().contains(ZoneType.Battlefield)
                    && c.canExiledBy(sa, false))
            && (p.payCostFromSource()
                ? c.equals(sa.getHostCard())
                : c.isValid(
                    p.getType().split(";"), sa.getActivatingPlayer(), sa.getHostCard(), sa)))
          return true;
      return false;
    }
  }

  private final Seat seat;

  LegalActions(Seat s) {
    seat = s;
  }

  List<Act> acts() {
    List<Act> r = new ArrayList<>();
    for (Card c : actionCards())
      try {
        r.addAll(coded(c, true));
      } catch (RuntimeException e) {
        Transcript.checkFailed("the abilities of " + c.getName(), e);
      }
    return r;
  }

  /**
   * A card's abilities with the codes players use for them: #12.0 and #12.1, or #12.m0 for mana.
   * Without judge, no legality test is made and all count as possible. The engine leaves out those
   * whose cost a card forbids. They come last, so that they change no other code.
   */
  private List<Act> coded(Card c, boolean judge) {
    int k = 0, mk = 0;
    List<Act> r = new ArrayList<>();
    List<SpellAbility> all = new ArrayList<>(c.getAllPossibleAbilities(seat.me, true));
    List<StaticAbility> bans = judge ? costBans() : List.of();
    if (!bans.isEmpty())
      for (SpellAbility sa : without(bans, () -> c.getAllPossibleAbilities(seat.me, true)))
        if (!sa.canPlay(true)) all.add(sa);
    for (SpellAbility sa : all) {
      boolean m = sa.isManaAbility();
      String no = judge ? blocker(sa) : null;
      r.add(
          new Act(
              "#" + c.getId() + "." + (m ? "m" + (mk++) : "" + (k++)),
              sa,
              m,
              !judge || no == null && (m || affordable(sa)),
              no));
    }
    return r;
  }

  /** The ability a code stands for. "#12" is enough if the card has one, or one besides mana. */
  Act find(String t) {
    for (Card c : actionCards())
      if (t.startsWith("#" + c.getId() + ".") || t.equals("#" + c.getId())) {
        List<Act> l = coded(c, false);
        for (Act x : l) if (x.tok.equals(t)) return x;
        List<Act> plain = l.stream().filter(x -> !x.mana).toList();
        if (t.indexOf('.') < 0)
          return plain.size() == 1 ? plain.get(0) : l.size() == 1 ? l.get(0) : null;
      }
    return null;
  }

  private List<Card> actionCards() {
    LinkedHashSet<Card> r = new LinkedHashSet<>();
    for (ZoneType z :
        new ZoneType[] {ZoneType.Hand, ZoneType.Command, ZoneType.Battlefield, ZoneType.Flashback})
      for (Card c : seat.me.getCardsIn(z)) r.add(c);
    for (Player p : MtgTable.game.getPlayers())
      if (p != seat.me) for (Card c : p.getCardsIn(ZoneType.Battlefield)) r.add(c);
    for (Player p : MtgTable.game.getPlayers()) {
      for (Card c : p.getCardsIn(ZoneType.Exile)) r.add(c);
      for (Card c : p.getCardsIn(ZoneType.Graveyard)) r.add(c);
      if (p == seat.me && !p.getCardsIn(ZoneType.Library).isEmpty())
        r.add(p.getCardsIn(ZoneType.Library).get(0));
    }
    return new ArrayList<>(r);
  }

  /**
   * The mana abilities that can sacrifice or exile a permanent of this player before an opponent's
   * item on top of the stack reaches it. That is an answer even if nothing needs the mana. A source
   * that would use up itself, such as a Treasure, counts only if the opponent gains from it.
   */
  List<Act> sacrifices(List<Act> acts) {
    SpellAbilityStackInstance si = MtgTable.game.getStack().peek();
    if (si == null || si.getActivatingPlayer() == seat.me) return List.of();
    try {
      Reach r = Reach.of(si, seat.me);
      return acts.stream()
          .filter(x ->
              (r.gain().stream().anyMatch(x::manaFrom)
                      || r.hit().stream()
                          .anyMatch(c -> !c.equals(x.sa.getHostCard()) && x.manaFrom(c)))
                  && affordable(x.sa))
          .toList();
    } catch (RuntimeException e) {
      Transcript.checkFailed("what could be sacrificed in response", e);
    }
    return List.of();
  }

  /** Whether this player has something to respond with if they watch every spell. */
  boolean canWatch(List<Act> acts) {
    return acts.stream().anyMatch(x -> x.manaAtACost() && affordable(x.sa));
  }

  private boolean affordable(SpellAbility sa) {
    boolean[] r = {true};
    try {
      seat.me.runWithController(
          () -> {
            r[0] =
                (sa.getPayCosts() == null
                        || !sa.getPayCosts().hasManaCost()
                        || ComputerUtilMana.canPayManaCost(sa, seat.me, 0, false))
                    && ComputerUtilAbility.isFullyTargetable(sa);
          },
          new PlayerControllerAi(MtgTable.game, seat.me, seat.me.getOriginalLobbyPlayer()));
    } catch (RuntimeException e) {
      Transcript.checkFailed("the cost of " + sa.getHostCard().getName(), e);
    }
    return r[0];
  }

  /**
   * The cards that automatic payment would tap for what is left of the cost, or null if it cannot
   * pay. Forge's own list is made once, before the first payment, so it misses mana that was added
   * since.
   */
  Collection<Card> autoPay() {
    SpellAbility sa = seat.me.getPaidForSA();
    ManaCostBeingPaid left = sa == null ? null : sa.getManaCostBeingPaid();
    if (left == null) return null;
    List<Collection<Card>> r = new ArrayList<>();
    try {
      seat.me.runWithController(
          () ->
              r.add(
                  ComputerUtilMana.getManaSourcesToPayCost(
                      new ManaCostBeingPaid(left), sa, seat.me, false)),
          new PlayerControllerAi(MtgTable.game, seat.me, seat.me.getOriginalLobbyPlayer()));
    } catch (RuntimeException e) {
      Transcript.checkFailed("automatic payment for " + sa.getHostCard().getName(), e);
    }
    return r.isEmpty() ? null : r.get(0);
  }

  /** The mana abilities of a card that can pay now. Forge also lists those that a card forbids. */
  List<SpellAbility> payAbilities(Card c) {
    return InputPayMana.getAllManaAbilities(c, seat.me).stream()
        .filter(sa -> blocker(sa) == null)
        .toList();
  }

  /** The card that forbids every mana ability of this one, or null. */
  String payBlocker(Card c) {
    List<SpellAbility> all = InputPayMana.getAllManaAbilities(c, seat.me);
    return all.isEmpty() || !payAbilities(c).isEmpty() ? null : blocker(all.get(0));
  }

  /** What can forbid a cost: to pay life, sacrifice, discard, exile or put counters. */
  private static final Set<StaticAbilityMode> COST_BANS =
      EnumSet.of(
          StaticAbilityMode.CantPayLife,
          StaticAbilityMode.CantLoseLife,
          StaticAbilityMode.CantChangeLife,
          StaticAbilityMode.CantSacrifice,
          StaticAbilityMode.CantDiscard,
          StaticAbilityMode.CantExile,
          StaticAbilityMode.CantPutCounter);

  private static List<StaticAbility> costBans() {
    List<StaticAbility> r = new ArrayList<>();
    for (Card c : MtgTable.game.getCardsIn(ZoneType.STATIC_ABILITIES_SOURCE_ZONES))
      for (StaticAbility st : c.getStaticAbilities())
        if (COST_BANS.stream().anyMatch(st::checkMode) && st.checkConditions()) r.add(st);
    return r;
  }

  /** What the engine would answer without these static abilities. */
  private static <T> T without(List<StaticAbility> l, Supplier<T> answer) {
    l.forEach(st -> st.setSuppressed(true));
    try {
      return answer.get();
    } finally {
      l.forEach(st -> st.setSuppressed(false));
    }
  }

  /**
   * The card that forbids a cost of this, or null if it can be played or fails for other reasons.
   */
  private static String costBlocker(SpellAbility sa) {
    List<StaticAbility> bans = costBans();
    if (bans.isEmpty() || sa.canPlay(true) || !without(bans, () -> sa.canPlay(true))) return null;
    for (StaticAbility st : bans) {
      List<StaticAbility> others = bans.stream().filter(x -> x != st).toList();
      if (!without(others, () -> sa.canPlay(true))) return st.getHostCard().getName();
    }
    return bans.get(0).getHostCard().getName(); // only several together forbid it
  }

  /**
   * The card that forbids casting or activating this now, or null. The engine tests this only after
   * the costs are chosen. With X in the cost, a ban counts only if another X does not avoid it.
   */
  private String blocker(SpellAbility sa) {
    Card h = sa.getHostCard();
    boolean spell = sa.isSpell();
    if (!spell && !sa.isActivatedAbility() || h.isInZone(ZoneType.Stack)) return null;
    try {
      Card as = h;
      if (spell) {
        as =
            ComputerUtilAbility.asCastFromCurrentZone(
                Objects.requireNonNullElse(sa.getAlternateHost(h), h));
        as.setCastFrom(h.getZone());
        as.setCastSA(sa);
      }
      List<Card> src = new ArrayList<>();
      MtgTable.game.getCardsIn(ZoneType.STATIC_ABILITIES_SOURCE_ZONES).forEach(src::add);
      if (spell) src.add(as);
      for (Card c : src)
        for (StaticAbility st : c.getStaticAbilities())
          if (spell
              ? st.checkConditions(StaticAbilityMode.CantBeCast) && cantCast(st, sa, as)
              : st.checkConditions(StaticAbilityMode.CantBeActivated)
                  && StaticAbilityCantBeCast.applyCantBeActivatedAbility(st, sa, h, seat.me))
            return c.getName();
      return costBlocker(sa);
    } catch (RuntimeException e) {
      Transcript.checkFailed("what forbids " + h.getName(), e);
    }
    return null;
  }

  private boolean cantCast(StaticAbility st, SpellAbility sa, Card as) {
    if (!StaticAbilityCantBeCast.applyCantBeCastAbility(st, sa, as, seat.me)) return false;
    if (!sa.costHasManaX()) return true;
    as.setLKICMC(as.getCMC() + sa.getPayCosts().getCostMana().getAmountOfX());
    try {
      return StaticAbilityCantBeCast.applyCantBeCastAbility(st, sa, as, seat.me);
    } finally {
      as.setLKICMC(-1);
    }
  }

  void notPlayed(SpellAbility sa) {
    String no = blocker(sa),
        what =
            sa.getHostCard().getName()
                + (sa.isSpell() ? " was not cast" : " was not activated")
                + ", and everything was put back: ";
    seat.view.tell(
        what
            + (no != null
                ? no + " forbids it."
                : "you cancelled, a cost or target was not completed"
                    + (sa.isSpell() && sa.costHasManaX()
                        ? ", or a card forbids it with this X."
                        : ", or a card forbids it.")));
  }

  /**
   * A generous upper limit on the mana this player could make now. The engine's own estimate misses
   * some sources (for example "tap an untapped legendary creature"), so it must not decide alone
   * whether a player is asked.
   */
  int mostMana(List<Act> a) {
    int n = seat.me.getManaPool().totalMana(), creatures = 0;
    for (Card c : seat.me.getCardsIn(ZoneType.Battlefield))
      if (c.isCreature() && !c.isTapped()) creatures++;
    int doubler = 1;
    for (Card c : seat.me.getCardsIn(ZoneType.Battlefield))
      if (c.getName().equals("Kinnan, Bonder Prodigy") || c.getName().equals("Badgermole Cub"))
        doubler++;
      else if (c.getName().equals("Nyxbloom Ancient")) doubler += 2;
    for (Act x : a)
      if (x.mana && x.no == null) {
        int k;
        try {
          k = Integer.parseInt(x.sa.getParamOrDefault("Amount", "1"));
        } catch (NumberFormatException e) {
          k = 10;
        }
        String c = CardText.costOf(x.sa).toLowerCase();
        n +=
            k
                * doubler
                * (c.contains("untapped") && !c.contains("{t}") ? Math.max(1, creatures) : 1);
      }
    return n;
  }

  /** Letters of the colours this player could make; anything unclear counts as every colour. */
  String colours(List<Act> a) {
    StringBuilder b = new StringBuilder();
    for (String x : BoardView.pool(seat.me).split(" ")) b.append(x);
    for (Act x : a)
      if (x.mana && x.no == null)
        for (var m : x.sa.getAllManaParts()) {
          String o;
          try {
            o = m.isAnyMana() ? "WUBRG" : m.getOrigProduced();
          } catch (RuntimeException e) {
            o = "WUBRG";
          }
          b.append(o.matches("[WUBRGC ]+") ? o : "WUBRG");
        }
    return b.toString().toUpperCase();
  }

  boolean couldPay(SpellAbility sa, int most, String cols) {
    try {
      if (sa.getPayCosts() == null || !sa.getPayCosts().hasManaCost()) return false;
      boolean[] t = {true};
      seat.me.runWithController(
          () -> t[0] = ComputerUtilAbility.isFullyTargetable(sa),
          new PlayerControllerAi(MtgTable.game, seat.me, seat.me.getOriginalLobbyPlayer()));
      if (!t[0]
          || sa.getPayCosts().getTotalMana().getCMC()
                  - sa.getPayCosts().getTotalMana().getPhyrexianCount()
              > most) return false;
      String c = sa.getPayCosts().getTotalMana().toString();
      for (char q : "WUBRG".toCharArray())
        if (c.contains("{" + q + "}") && cols.indexOf(q) < 0) return false;
      return true;
    } catch (RuntimeException e) {
      return true;
    }
  }

  Collection<Card> payCards() {
    LinkedHashSet<Card> r = new LinkedHashSet<>();
    for (ZoneType z :
        new ZoneType[] {ZoneType.Battlefield, ZoneType.Hand, ZoneType.Graveyard, ZoneType.Exile})
      seat.me.getCardsIn(z).forEach(r::add);
    return r;
  }
}
