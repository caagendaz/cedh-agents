import forge.card.*;
import forge.game.*;
import forge.game.card.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.zone.*;
import java.util.*;
import java.util.stream.*;

/** Cards, costs and log lines as text. */
final class CardText {
  static String clean(Object o) {
    return o == null
        ? ""
        : String.valueOf(o)
            .replaceAll("<[^>]+>", "")
            .replace("\\r\\n", " ")
            .replaceAll("[\\r\\n]+", " / ")
            .replace("untapped untapped", "untapped")
            .trim();
  }

  static String oracle(forge.card.CardRules r) {
    String o = clean(r.getOracleText());
    ICardFace b = r.getOtherPart();
    return b == null || b.getOracleText() == null || o.contains(clean(b.getOracleText()))
        ? o
        : o
            + " // other face: "
            + b.getName()
            + " | "
            + b.getType()
            + " | "
            + clean(b.getOracleText());
  }

  static String text(Card c) {
    StringBuilder s = new StringBuilder();
    String mc = c.getManaCost() == null || c.getManaCost().isNoCost() ? "" : " " + c.getManaCost();
    s.append(c.getName()).append(mc).append(" | ").append(c.getType());
    if (c.isCreature())
      s.append(" ").append(c.getNetPower()).append("/").append(c.getNetToughness());
    String o = c.getRules() == null ? "" : oracle(c.getRules());
    return s.append(" | ").append(o).toString();
  }

  /**
   * What a spell or ability on the stack does. When the target of a chosen mode changes, Forge
   * renews only the text of that mode, so such texts are written again each time.
   */
  private static String description(SpellAbilityStackInstance si) {
    for (var i = si.getSubInstance(); i != null; i = i.getSubInstance())
      if (i.getTargetChoices() != null && !i.getTargetChoices().isEmpty())
        return si.getSpellAbility().getStackDescription().replace("\u2022", "");
    return si.getStackDescription();
  }

  /** Copies differ only by their card number, so leave it out and let the stack list group them. */
  static String copyText(SpellAbilityStackInstance si) {
    String t = clean(description(si));
    Card c = si.getSourceCard();
    return c != null && c.isCopiedSpell()
        ? t.replace(c.getName() + " (" + c.getId() + ")", c.getName() + " (copy)")
        : t;
  }

  /** The targets a spell or ability has now, with the codes that prompts use. */
  static String targets(SpellAbility sa) {
    List<String> r = new ArrayList<>();
    for (GameObject o : sa.getTargets()) {
      SpellAbilityStackInstance si =
          o instanceof SpellAbility x
              ? MtgTable.game.getStack().getInstanceMatchingSpellAbilityID(x)
              : null;
      r.add(
          si != null
              ? "s" + si.getId() + " " + si.getSourceCard().getName()
              : o instanceof SpellAbility x
                  ? x.getHostCard().getName() + ", which has left the stack"
                  : o instanceof Player p
                      ? "p" + MtgTable.seatOf(p) + " " + p.getName()
                      : o instanceof Card c ? c.getName() + " #" + c.getId() : clean(o));
    }
    return String.join(", ", r);
  }

  static String costOf(SpellAbility sa) {
    return sa.getPayCosts() == null
        ? ""
        : clean(sa.getPayCosts().toSimpleString())
            .replace("CARDNAME", "this")
            .replace("NICKNAME", "this");
  }

  /** The line in Forge's result that gives its own count of turns, halved as for two players. */
  static boolean isForgeTurnTotal(GameLogEntry g) {
    return g.type() == GameLogEntryType.GAME_OUTCOME && g.message().matches("Turn \\d+");
  }

  /** A public log line, with the table's turn number in place of Forge's. */
  static String line(GameLogEntry g) {
    String t = clean(g.message());
    if (g.type() != GameLogEntryType.TURN) return t;
    String[] w = t.split(" ", 3); // Turn 9 (Name)
    PlayerTurn p = PlayerTurn.of(Integer.parseInt(w[1]));
    return "Turn " + p.number() + (p.extra() > 0 ? ", extra turn " + p.extra() + " " : " ") + w[2];
  }

  /** How many cards that differ only by their number a list names one by one. */
  static final int MANY = 6;

  private static final java.util.regex.Pattern CARD_NUMBER =
      java.util.regex.Pattern.compile(" ?\\(\\d+\\)");

  /** The code of a card whose number the player may not know. */
  static final String HIDDEN = "?";

  /** A line of a list, and the code of its card, which the line may hold more than once. */
  record Line(String code, String text) {}

  /**
   * The lines of a list, where those that differ only by their code are one once there are more
   * than MANY, which names a few of the other codes. A thousand tokens must fit in a prompt: an
   * agent does not show its model a longer one.
   */
  static List<String> groupedNamingSome(List<Line> l) {
    return grouped(l, MANY);
  }

  /** The same, with every code, for what the player picks from. */
  static List<String> groupedNamingAll(List<Line> l) {
    return grouped(l, Integer.MAX_VALUE);
  }

  private static List<String> grouped(List<Line> l, int named) {
    List<String> kinds = new ArrayList<>(), r = new ArrayList<>();
    Map<String, List<String>> same = new HashMap<>();
    Map<String, Integer> first = new HashMap<>();
    for (Line x : l) {
      String kind = x.text().replaceAll(java.util.regex.Pattern.quote(x.code()) + "(?!\\d)", "#");
      first.putIfAbsent(kind, kinds.size());
      kinds.add(kind);
      same.computeIfAbsent(kind, k -> new ArrayList<>()).add(x.code());
    }
    for (int i = 0; i < l.size(); i++) {
      List<String> g = same.get(kinds.get(i));
      if (g.size() <= MANY) r.add(l.get(i).text());
      else if (first.get(kinds.get(i)) == i) {
        List<String> others =
            g.subList(1, g.size()).stream().filter(c -> !c.equals(HIDDEN)).toList();
        r.add(
            l.get(i).text()
                + "  (x"
                + g.size()
                + " identical"
                + (others.isEmpty()
                    ? ""
                    : "; others: "
                        + String.join(",", others.subList(0, Math.min(others.size(), named - 1)))
                        + (others.size() > named - 1 ? ",..." : ""))
                + ")");
      }
    }
    return r;
  }

  /** A log line without the numbers of its cards, which Forge writes as "Squirrel Token (676)". */
  private static String alike(String t) {
    return CARD_NUMBER.matcher(t).replaceAll("");
  }

  /**
   * How often each line occurs, in the order of their first places. More than MANY different lines
   * that differ only by the number of a card are one, without it.
   */
  private static Map<String, Integer> tally(List<String> l) {
    Map<String, Set<String>> kinds = new HashMap<>();
    for (String t : l) kinds.computeIfAbsent(alike(t), k -> new HashSet<>()).add(t);
    Map<String, Integer> r = new LinkedHashMap<>();
    for (String t : l) r.merge(kinds.get(alike(t)).size() > MANY ? alike(t) : t, 1, Integer::sum);
    return r;
  }

  /**
   * One log line, whose parts Forge wrote as lines of one entry, such as who did not block each of
   * a thousand attackers. They are tallied as lines are.
   */
  private static String counted(String t) {
    return tally(List.of(t.split(" / "))).entrySet().stream()
        .map(e -> e.getKey() + (e.getValue() > 1 ? " (x" + e.getValue() + ")" : ""))
        .collect(Collectors.joining(" / "));
  }

  /**
   * Public log lines in order; a line that repeats is shown once, where it first happened, with a
   * count. So are more than MANY different lines that differ only by the number of a card.
   */
  static String squash(List<GameLogEntry> l) {
    List<String> ms = new ArrayList<>();
    Map<String, Integer> at = new HashMap<>();
    for (GameLogEntry g : l)
      if (g.type() != GameLogEntryType.PHASE
          && g.type() != GameLogEntryType.MANA
          && !isForgeTurnTotal(g)) {
        // Forge writes this line after the card has taken the name of what it copies.
        String t =
            line(g)
                .replaceAll("^You may have (.+?) enter .*as a copy of .*", "$1 entered as a copy.");
        java.util.regex.Matcher q =
            java.util.regex.Pattern.compile("Life: (.+) (\\d+) > (-?\\d+)").matcher(t);
        if (q.matches()) {
          Integer i = at.get(q.group(1));
          if (i != null && ms.get(i).endsWith("> " + q.group(2))) {
            ms.set(i, ms.get(i).replaceAll("> -?\\d+$", "> " + q.group(3)));
            continue;
          }
          at.put(q.group(1), ms.size());
        }
        ms.add(counted(t));
      }
    StringBuilder e = new StringBuilder();
    tally(ms)
        .forEach((k, v) ->
            e.append("  ")
                .append(k)
                .append(v > 1 && !k.contains(" picked {") ? "  (x" + v + " in this stretch)" : "")
                .append("\n"));
    return e.toString();
  }

  static String shortMana(SpellAbility sa) {
    String c = costOf(sa);
    String p =
        sa.getAllManaParts().stream()
            .map(m -> {
              try {
                return m.isAnyMana()
                    ? "any color"
                    : m.getOrigProduced().matches("\\d+")
                        ? "one color, chosen when you tap it"
                        : m.getOrigProduced();
              } catch (RuntimeException e) {
                return "mana";
              }
            })
            .collect(Collectors.joining("+"));
    String n = sa.hasParam("Amount") ? "x" + sa.getParam("Amount") : "";
    return (c.equals("Tap") || c.isEmpty() ? "" : c + ": ") + p + n;
  }

  static String label(SpellAbility sa) {
    Card h = sa.getHostCard();
    String where =
        h.isInZone(ZoneType.Hand) || h.isInZone(ZoneType.Battlefield)
            ? ""
            : " [from " + (h.getZone() == null ? "?" : h.getZone().getZoneType()) + "]";
    if (sa.isLandAbility()) return "Play land " + h.getName() + where;
    String d = CardText.clean(sa.toString());
    if (d.length() > 260) d = d.substring(0, 260) + "...";
    return (sa.isSpell() ? "Cast " : "Activate ")
        + h.getName()
        + where
        + " {cost: "
        + CardText.costOf(sa)
        + "}"
        + (sa.isSpell() && sa.isBasicSpell() ? "" : " - " + d);
  }
}
