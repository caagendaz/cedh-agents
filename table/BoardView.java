import forge.card.*;
import forge.card.mana.*;
import forge.game.*;
import forge.game.card.*;
import forge.game.combat.*;
import forge.game.keyword.*;
import forge.game.phase.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.zone.*;
import java.util.*;
import java.util.stream.*;

/** What one player may see: the table, and what is new since that player last looked. */
final class BoardView {
  private final Seat seat;
  private final List<String> notes = new ArrayList<>();
  private int logSeen = 0;
  private PlayerTurn fullAt;
  private String lastBoard = "";
  private final Set<String> seenText = new HashSet<>();

  BoardView(Seat s) {
    seat = s;
  }

  /** Tells this player something with their next prompt. Nobody else sees it. */
  void tell(String s) {
    synchronized (notes) {
      notes.add(CardText.clean(s));
    }
  }

  /** The same, in place of an unread note that starts with these words. */
  void retell(String start, String s) {
    synchronized (notes) {
      notes.removeIf(x -> x.startsWith(start));
    }
    tell(start + s);
  }

  /**
   * What happened since this player last looked: public log, private notes, and the table if it
   * changed.
   */
  StringBuilder news(boolean withBoard) {
    StringBuilder s = new StringBuilder();
    List<GameLogEntry> l = new ArrayList<>(MtgTable.game.getGameLog().getAllEntries());
    int n = l.size();
    if (n > logSeen) {
      String e =
          CardText.squash(
              l.subList(Math.min(logSeen, n), n).stream()
                  .filter(g -> !g.message().startsWith(Talk.MARK))
                  .toList());
      if (e.length() > 0)
        s.append("SINCE YOUR LAST DECISION:\n")
            .append(e.length() > 14000 ? "  ...\n" + e.substring(e.length() - 14000) : e);
      logSeen = n;
    }
    synchronized (notes) {
      for (String x : notes) s.append("NOTE: ").append(x).append("\n");
      notes.clear();
    }
    if (withBoard) {
      String b = board();
      if (!b.equals(lastBoard)) {
        s.append(boardDiff(b));
        lastBoard = b;
      }
      StringBuilder t = new StringBuilder();
      List<Card> cs = new ArrayList<>();
      seat.me.getCardsIn(ZoneType.Hand).forEach(cs::add);
      for (Player p : MtgTable.game.getRegisteredPlayers()) {
        p.getCardsIn(ZoneType.Command)
            .forEach(c -> {
              if (c.isCommander()) cs.add(c);
            });
        p.getCardsIn(ZoneType.Battlefield).forEach(cs::add);
      }
      for (SpellAbilityStackInstance si : MtgTable.game.getStack()) cs.add(si.getSourceCard());
      learn(cs, t);
      if (t.length() > 0) s.append("CARD TEXT (first time seen):\n").append(t);
    }
    return s;
  }

  /**
   * The whole table at the first prompt of each of this player's own turns, and otherwise the lines
   * that changed. A pilot reads every prompt again with each later one, so what it has already seen
   * costs it again and again.
   */
  private String boardDiff(String b) {
    PlayerTurn t = PlayerTurn.now();
    boolean mine = MtgTable.game.getPhaseHandler().getPlayerTurn() == seat.me;
    if (lastBoard.isEmpty() || mine && !t.equals(fullAt)) {
      fullAt = t;
      return "--- TABLE ---\n" + b;
    }
    Map<String, List<String>> old = new HashMap<>();
    for (List<String> x : blocks(lastBoard)) old.put(owner(x), x);
    StringBuilder s = new StringBuilder("--- TABLE (changed lines only) ---\n");
    for (List<String> x : blocks(b)) {
      if (x.get(0).matches("P\\d .*")) s.append(changes(old.get(owner(x)), x));
      else if (x.get(0).matches("(TURN|STACK) .*") || !x.equals(old.get(owner(x))))
        s.append(String.join("\n", x)).append("\n");
    }
    return s.toString();
  }

  /**
   * The lines of one player that changed, under their name. A line that is gone, such as an empty
   * graveyard, is named as empty.
   */
  private static String changes(List<String> old, List<String> now) {
    if (old == null) old = List.of("");
    List<String> r = new ArrayList<>();
    for (String l : now.subList(1, now.size())) if (!old.contains(l)) r.add(l);
    Set<String> left = new HashSet<>();
    for (String l : now) left.add(zone(l));
    for (String l : old.subList(1, old.size()))
      if (!left.contains(zone(l))) r.add(zone(l) + ": none");
    boolean same = old.get(0).equals(now.get(0));
    if (same && r.isEmpty()) return "";
    r.add(0, same ? now.get(0).split(" \\| ")[0] : now.get(0));
    return String.join("\n", r) + "\n";
  }

  /** What a line of a player lists, such as " graveyard". */
  private static String zone(String line) {
    return line.split(":")[0];
  }

  /** What a block is about: a player, or the turn, the stack, the combat or the hand. */
  private static String owner(List<String> block) {
    return block.get(0).split("[ :]")[0];
  }

  /** The lines of the table, each player's and the stack's together. */
  private static List<List<String>> blocks(String b) {
    List<List<String>> r = new ArrayList<>();
    for (String l : b.split("\n")) {
      if (!l.startsWith("   ") || r.isEmpty()) r.add(new ArrayList<>());
      r.get(r.size() - 1).add(l);
    }
    return r;
  }

  String board() {
    StringBuilder s = new StringBuilder();
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    s.append("TURN ")
        .append(PlayerTurn.now().number())
        .append(" - active: P")
        .append(MtgTable.seatOf(ph.getPlayerTurn()))
        .append(" - ")
        .append(ph.getPhase() == null ? "pregame" : ph.getPhase().nameForUi)
        .append("\n");
    for (Player p : MtgTable.game.getRegisteredPlayers()) {
      s.append(p == seat.me ? p.getName().replaceFirst(" ", " (YOU) ") : p.getName());
      if (!p.isInGame()) {
        s.append(" - OUT\n");
        continue;
      }
      s.append(" | life ")
          .append(p.getLife())
          .append(" | hand ")
          .append(p.getCardsIn(ZoneType.Hand).size())
          .append(" | library ")
          .append(p.getCardsIn(ZoneType.Library).size());
      for (var e : p.getCounters().entrySet())
        if (e.getCount() > 0)
          s.append(" | ")
              .append(e.getCount())
              .append(" ")
              .append(((CounterType) e.getElement()).getName().toLowerCase());
      if (p.isMonarch()) s.append(" | monarch");
      if (p.hasInitiative()) s.append(" | initiative");
      if (p.hasBlessing()) s.append(" | city's blessing");
      if (p.getManaPool().totalMana() > 0) s.append(" | floating ").append(pool(p));
      for (Card c : p.getCardsIn(ZoneType.Command))
        if (c.isCommander())
          s.append(" | command zone: ")
              .append(c.getName())
              .append("#")
              .append(c.getId())
              .append(p.getCommanderCast(c) > 0 ? " (tax " + 2 * p.getCommanderCast(c) + ")" : "");
      for (Map.Entry<Card, Integer> e : p.getCommanderDamage())
        if (e.getValue() > 0)
          s.append(" | cmdr dmg ")
              .append(e.getValue())
              .append(" from ")
              .append(e.getKey().getName());
      s.append("\n");
      List<Card> bf = new ArrayList<>();
      p.getCardsIn(ZoneType.Battlefield).forEach(bf::add);
      String l = String.join(", ", briefs(bf.stream().filter(Card::isLand).toList())),
          nl = String.join(", ", briefs(bf.stream().filter(c -> !c.isLand()).toList()));
      if (!nl.isEmpty()) s.append("   board: ").append(nl).append("\n");
      if (!l.isEmpty()) s.append("   lands: ").append(l).append("\n");
      String gy = names(p, ZoneType.Graveyard), ex = names(p, ZoneType.Exile);
      if (!gy.isEmpty()) s.append("   graveyard: ").append(gy).append("\n");
      if (!ex.isEmpty()) s.append("   exile: ").append(ex).append("\n");
      if (!p.getCardsIn(ZoneType.Library).isEmpty()
          && sees(p.getCardsIn(ZoneType.Library).get(0))
          && !(p.getCardsIn(ZoneType.Library).size() > 1
              && sees(p.getCardsIn(ZoneType.Library).get(1))))
        s.append("   library top (visible to you): ")
            .append(p.getCardsIn(ZoneType.Library).get(0).getName())
            .append("\n");
      if (p != seat.me) {
        String h =
            StreamSupport.stream(p.getCardsIn(ZoneType.Hand).spliterator(), false)
                .filter(this::sees)
                .map(this::brief)
                .collect(Collectors.joining(", "));
        if (!h.isEmpty()) s.append("   hand cards you can see: ").append(h).append("\n");
      }
    }
    if (!MtgTable.game.getStack().isEmpty()) {
      s.append("STACK (top first):\n");
      Map<String, List<Integer>> g = new LinkedHashMap<>();
      for (SpellAbilityStackInstance si : MtgTable.game.getStack())
        g.computeIfAbsent(
                "[P"
                    + MtgTable.seatOf(si.getActivatingPlayer())
                    + "] "
                    + CardText.copyText(si)
                    + (uncounterable(si) ? " [can't be countered]" : ""),
                k -> new ArrayList<>())
            .add(si.getId());
      g.forEach((k, v) ->
          s.append("   s")
              .append(v.get(0))
              .append(" ")
              .append(k)
              .append(
                  v.size() > 1
                      ? "  (x"
                          + v.size()
                          + " identical; others: "
                          + v.stream()
                              .skip(1)
                              .limit(5)
                              .map(q -> "s" + q)
                              .collect(Collectors.joining(","))
                          + (v.size() > 6 ? ",..." : "")
                          + ")"
                      : "")
              .append("\n"));
    }
    Combat cb = MtgTable.game.getCombat();
    if (cb != null && !cb.getAttackers().isEmpty()) {
      s.append("COMBAT: ");
      List<CardText.Line> attacks = new ArrayList<>();
      for (Card a : cb.getAttackers())
        attacks.add(
            new CardText.Line(
                "#" + a.getId(),
                brief(a)
                    + " -> "
                    + cb.getDefenderByAttacker(a)
                    + (cb.getBlockers(a).isEmpty() ? "" : " blocked by " + cb.getBlockers(a))));
      for (String x : CardText.groupedNamingSome(attacks)) s.append(x).append("; ");
      s.append("\n");
    }
    s.append("YOUR HAND: ")
        .append(
            StreamSupport.stream(seat.me.getCardsIn(ZoneType.Hand).spliterator(), false)
                .map(c -> c.getName() + "#" + c.getId() + (c.isLand() ? "" : " " + c.getManaCost()))
                .collect(Collectors.joining(", ")))
        .append("\n");
    return s.toString();
  }

  /** Whether nothing can counter this spell. It can depend on the mana that paid for it. */
  private static boolean uncounterable(SpellAbilityStackInstance si) {
    try {
      return si.isSpell() && !si.getSpellAbility().isCounterableBy(null);
    } catch (RuntimeException e) {
      Transcript.checkFailed("whether " + si.getSourceCard().getName() + " can be countered", e);
      return false;
    }
  }

  private String names(Player p, ZoneType z) {
    return StreamSupport.stream(p.getCardsIn(z).spliterator(), false)
        .map(c -> nm(c).equals("(hidden)") ? "(hidden)" : nm(c) + "#" + c.getId())
        .collect(Collectors.joining(", "));
  }

  private void learn(Collection<Card> cs, StringBuilder b) {
    for (Card c : cs)
      if (sees(c)
          && (!c.isFaceDown() || c.getController() == seat.me)
          && !c.isToken()
          && !c.isBasicLand()
          && seenText.add(c.getName())) b.append("  ").append(CardText.text(c)).append("\n");
  }

  /** These cards as the table lists them, with those that differ only by their number as one. */
  private List<String> briefs(List<Card> cs) {
    return CardText.groupedNamingSome(
        cs.stream().map(c -> new CardText.Line("#" + c.getId(), brief(c))).toList());
  }

  private String brief(Card c) {
    StringBuilder s = new StringBuilder(nm(c));
    if (!nm(c).equals("(hidden)") || c.isInZone(ZoneType.Battlefield))
      s.append("#").append(c.getId());
    if (c.isInZone(ZoneType.Battlefield)) {
      if (c.isCreature())
        s.append(" ").append(c.getNetPower()).append("/").append(c.getNetToughness());
      List<String> f = new ArrayList<>();
      if (c.isTapped()) f.add("T");
      if (c.isCreature() && c.isSick()) f.add("sick");
      if (c.isToken()) f.add("token");
      if (c.getDamage() > 0) f.add("dmg" + c.getDamage());
      if (c.isCloned()) f.add("copy");
      c.getCounters()
          .entrySet()
          .forEach(e -> {
            if (e.getCount() > 0)
              f.add(e.getCount() + " " + ((CounterType) e.getElement()).getName());
          });
      Set<String> now = keywords(c.getUnhiddenKeywords()),
          own = keywords(c.getCurrentState().getIntrinsicKeywords());
      for (String k : now) if (!own.contains(k)) f.add("has " + k);
      for (String k : own) if (!now.contains(k)) f.add("lost " + k);
      if (c.getAttachedTo() != null) f.add("on #" + c.getAttachedTo().getId());
      if (c.isPhasedOut()) f.add("phased out");
      if (c.getChosenColors() != null && c.getChosenColors().iterator().hasNext())
        f.add("chosen " + c.getChosenColors());
      if (c.hasChosenNumber()) f.add("chosen " + c.getChosenNumber());
      for (String x : new String[] {c.getChosenType(), c.getNamedCard()})
        if (x != null && !x.isEmpty()) f.add("chosen " + x);
      if (c.getOwner() != c.getController()) f.add("owner P" + MtgTable.seatOf(c.getOwner()));
      if (!f.isEmpty()) s.append("[").append(String.join(",", f)).append("]");
    }
    return s.toString();
  }

  private static Set<String> keywords(Iterable<KeywordInterface> l) {
    Set<String> r = new TreeSet<>();
    for (KeywordInterface k : l)
      if (k.getKeyword() != Keyword.UNDEFINED) r.add(k.getTitle().toLowerCase());
    return r;
  }

  private String nm(Card c) {
    return sees(c) || !c.isFaceDown() && c.isInZone(ZoneType.Battlefield)
        ? c.getName()
        : "(hidden)";
  }

  private boolean sees(Card c) {
    return c.getView().canBeShownTo(seat.me.getView());
  }

  static String pool(Player p) {
    StringBuilder s = new StringBuilder();
    for (byte c : ManaAtom.MANATYPES) {
      int n = p.getManaPool().getAmountOfColor(c);
      if (n > 0) s.append(n).append(MagicColor.toShortString(c)).append(" ");
    }
    return s.toString().trim();
  }
}
