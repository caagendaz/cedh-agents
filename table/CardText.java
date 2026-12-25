import forge.card.*;
import forge.game.*;
import forge.game.card.*;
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

  /** Copies differ only by their card number, so leave it out and let the stack list group them. */
  static String copyText(SpellAbilityStackInstance si) {
    String t = clean(si.getStackDescription());
    Card c = si.getSourceCard();
    return c != null && c.isCopiedSpell()
        ? t.replace(c.getName() + " (" + c.getId() + ")", c.getName() + " (copy)")
        : t;
  }

  static String costOf(SpellAbility sa) {
    return sa.getPayCosts() == null
        ? ""
        : clean(sa.getPayCosts().toSimpleString())
            .replace("CARDNAME", "this")
            .replace("NICKNAME", "this");
  }

  /**
   * Public log lines in order; a line that repeats is shown once, where it first happened, with a
   * count.
   */
  static String squash(List<GameLogEntry> l) {
    Map<String, Integer> m = new LinkedHashMap<>();
    List<String> ms = new ArrayList<>();
    Map<String, Integer> at = new HashMap<>();
    for (GameLogEntry g : l)
      if (g.type() != GameLogEntryType.PHASE
          && g.type() != GameLogEntryType.MANA
          && !(g.type() == GameLogEntryType.GAME_OUTCOME && g.message().matches("Turn \\d+"))) {
        String t = clean(g.message());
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
        ms.add(t);
      }
    for (String t : ms) m.merge(t, 1, Integer::sum);
    StringBuilder e = new StringBuilder();
    m.forEach((k, v) ->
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
