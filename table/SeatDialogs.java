import forge.*;
import forge.card.*;
import forge.deck.*;
import forge.game.*;
import forge.game.card.*;
import forge.game.event.*;
import forge.game.phase.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.zone.*;
import forge.gamemodes.match.*;
import forge.gamemodes.match.input.Input;
import forge.interfaces.*;
import forge.item.*;
import forge.localinstance.skin.FSkinProp;
import forge.player.*;
import forge.trackable.*;
import forge.util.*;
import java.util.*;
import java.util.stream.*;

/**
 * The window Forge thinks this player has. Its dialogs become questions that wait for the player's
 * answer, and its messages become notes.
 */
final class SeatDialogs extends AbstractGuiGame {
  private final Seat seat;

  /** The open question, and the open vote on a loop. A question comes first. */
  volatile Ask ask, vote;

  volatile String prompt = "";
  private volatile CardView about;
  private volatile List<CardView> affected = List.of();
  String okL = "OK", caL = "Cancel";
  boolean okE, caE;

  /** The prompt that the text and the buttons belong to. A newer one may be open already. */
  volatile Input shown;

  SeatDialogs(Seat s) {
    seat = s;
  }

  List<Integer> ask(Ask a) {
    if (GameEnd.over != null) return a.defaults();
    ask = a;
    try {
      return a.ans.get();
    } catch (Exception e) {
      return a.defaults();
    } finally {
      ask = null;
    }
  }

  Ask cur() {
    Ask a = ask;
    return a != null ? a : vote;
  }

  private String str(Object o) {
    if (o instanceof CardView c) return cv(c);
    if (o instanceof PaperCard c) return c.getName();
    if (o instanceof ICardFace c) return c.getName();
    if (o instanceof SpellAbilityView s)
      return CardText.clean(
          (s.getHostCard() == null ? "" : s.getHostCard().getName() + ": ") + s.getDescription());
    return CardText.clean(o);
  }

  String cv(CardView c) {
    String n =
        c.canBeShownTo(seat.me.getView())
                || c.getCurrentState() != null && !c.getCurrentState().getName().isEmpty()
            ? c.getCurrentState().getName()
            : "face-down card";
    // Decks are numbered in alphabetical order, so the number of a hidden card gives it away.
    return n
        + (n.equals("face-down card") && c.getZone() != ZoneType.Battlefield
            ? ""
            : " #" + c.getId())
        + (c.getZone() != null && c.getController() != null && c.getZone() != ZoneType.Library
            ? " ("
                + c.getZone()
                + (c.getController().equals(seat.me.getView())
                    ? ""
                    : ", " + c.getController().getName())
                + ")"
            : "");
  }

  /** A card as a line of a list. Its number is not its code here if cv() leaves it out. */
  CardText.Line line(CardView c) {
    String t = cv(c), code = "#" + c.getId();
    return new CardText.Line(t.contains(code) ? code : "?", t);
  }

  private String grouped(List<CardView> l) {
    return String.join(", ", CardText.groupedNamingSome(l.stream().map(this::line).toList()));
  }

  /**
   * Blockers in the order damage is dealt to them. Identical ones are one entry only if no other
   * stands between them, which the entry would move.
   */
  private String inOrder(List<CardView> b) {
    List<String> kinds = b.stream().map(c -> cv(c).replace("#" + c.getId(), "#")).toList();
    for (int i = 1; i < kinds.size(); i++)
      if (!kinds.get(i).equals(kinds.get(i - 1))
          && kinds.subList(0, i).contains(kinds.get(i))
          && Collections.frequency(kinds, kinds.get(i)) > CardText.MANY)
        return b.stream().map(this::cv).collect(Collectors.joining(", "));
    return grouped(b);
  }

  private <T> List<T> pick(
      String msg,
      int min,
      int max,
      List<T> l,
      boolean ordered,
      FSerializableFunction<T, String> d) {
    if (l == null || l.isEmpty()) return new ArrayList<>();
    if (max < 0 || max > l.size()) max = l.size();
    if (min < 0) min = 0;
    if (min > max) min = max;
    if (min == l.size() && (!ordered || l.size() == 1)) return new ArrayList<>(l);
    Ask a = new Ask();
    a.msg = CardText.clean(msg);
    a.min = min;
    a.max = max;
    a.ordered = ordered;
    a.opts =
        l.stream()
            .map(x -> {
              String s = null;
              try {
                if (d != null) s = CardText.clean(d.apply(x));
              } catch (RuntimeException e) {
              }
              return s == null || s.isEmpty() ? str(x) : s;
            })
            .collect(Collectors.toList());
    List<T> r = new ArrayList<>();
    for (int i : ask(a)) r.add(l.get(i));
    return r;
  }

  private boolean yes(String msg, String y, String n) {
    Ask a = new Ask();
    a.msg = CardText.clean(msg);
    a.min = a.max = 1;
    a.yesNo = true;
    a.opts = List.of(y, n);
    return ask(a).get(0) == 0;
  }

  @Override
  public void setOriginalGameController(PlayerView p, IGameController c) {
    seat.pc = (PlayerControllerHuman) c;
    seat.me = seat.pc.getPlayer();
    super.setOriginalGameController(p, c);
  }

  protected void updateCurrentPlayer(PlayerView p) {}

  public void openView(TrackableCollection<PlayerView> p) {}

  public void afterGameEnd() {}

  public void showCombat() {}

  public void finishGame() {}

  public void showPromptMessage(PlayerView o, String m, CardView c) {
    prompt = CardText.clean(m);
    about = c;
    shown = seat.pc.getInputQueue().getInput();
  }

  /** The cards a yes-or-no question is about, if Forge names them only in its window. */
  public void showAffectedCards(PlayerView o, CardView host, List<CardView> cards, String q) {
    affected = cards;
  }

  public void hideAffectedCards() {
    affected = List.of();
  }

  /** What Forge shows next to a prompt and the prompt itself does not say. */
  String beside() {
    CardView c = about;
    List<CardView> l = affected;
    String n = c == null ? "face-down card" : cv(c);
    return (n.startsWith("face-down card") || prompt.contains(c.getCurrentState().getName())
            ? ""
            : "  This is about " + n + ".\n")
        + (l.isEmpty() ? "" : "  Cards affected: " + grouped(l) + "\n");
  }

  /** Whether the prompt asks if the player will pay life for this card's ability, or give it up. */
  boolean asksPrice(Card c) {
    CardView v = about;
    return v != null
        && v.getId() == c.getId()
        && prompt.matches("(Pay|Sacrifice|Exile) .*\\?")
        && okE;
  }

  public void updateButtons(PlayerView o, String l1, String l2, boolean e1, boolean e2, boolean f) {
    okL = l1;
    caL = l2;
    okE = e1;
    caE = e2;
    shown = seat.pc.getInputQueue().getInput();
  }

  /**
   * Forge's window says "Waiting for opponent" here, and disables the buttons of the next prompt.
   */
  public void awaitNextInput() {}

  public void flashIncorrectAction() {
    seat.err = "The engine rejected that selection.";
  }

  public void alertUser() {}

  public void handleGameEvent(GameEvent e) {}

  public void setPanelSelection(CardView c) {}

  public SpellAbilityView getAbilityToPlay(CardView h, List<SpellAbilityView> l, ITriggerEvent t) {
    if (l.isEmpty()) return null;
    if (l.size() == 1) return l.get(0);
    List<SpellAbilityView> r = pick("Choose an ability of " + h, 0, 1, l, false, null);
    return r.isEmpty() ? null : r.get(0);
  }

  public Map<CardView, Integer> assignCombatDamage(
      CardView a, List<CardView> b, int dmg, GameEntityView def, boolean ov, boolean skip) {
    // As in Forge's own dialog: Forge names a defender for every attacker, but only trample or a
    // "divided as you choose" ability lets damage through to it.
    CardView.CardStateView st = a.getCurrentState();
    if (dmg <= 0) return Map.of();
    boolean divide = st.hasDivideDamage() && ov,
        through = def != null && (st.hasTrample() || divide);
    int[] lethal = new int[b.size()];
    for (int i = 0; i < lethal.length; i++) {
      CardView.CardStateView t = b.get(i).getCurrentState();
      int l = Math.max(0, b.get(i).getLethalDamage());
      lethal[i] = t.isPlaneswalker() ? loyalty(t) : st.hasDeathtouch() ? Math.min(l, 1) : l;
    }
    boolean own =
        b.size() > 1
            && !yes(
                cv(a)
                    + " deals "
                    + dmg
                    + " combat damage among "
                    + inOrder(b)
                    + (through ? " and " + str(def) : "")
                    + ".",
                "lethal damage to each in this order, the rest to "
                    + (through ? "the player or permanent attacked" : "the last one"),
                "divide it yourself");
    Map<CardView, Integer> r = new LinkedHashMap<>();
    int left = dmg;
    boolean dead = true; // everything so far has lethal damage, so trample damage may go through
    for (int i = 0; i < lethal.length; i++) {
      boolean last = i == lethal.length - 1, rest = last && !(through && (dead || divide));
      int min = rest ? left : last && !divide ? Math.min(left, lethal[i]) : 0;
      int v =
          own
              ? getInteger("Damage to " + cv(b.get(i)) + " (" + left + " left)", min, left, false)
              : rest ? left : Math.min(left, lethal[i]);
      r.put(b.get(i), v);
      left -= v;
      dead &= v >= lethal[i];
    }
    if (left > 0) r.put(null, left);
    if (!own)
      seat.view.tell("Combat damage was assigned automatically (lethal to each blocker in order).");
    return r;
  }

  private int loyalty(CardView.CardStateView c) {
    try {
      return Integer.parseInt(c.getLoyalty());
    } catch (NumberFormatException e) {
      return 0;
    }
  }

  public Map<Object, Integer> assignGenericAmount(
      CardView src, Map<Object, Integer> t, int amount, boolean one, String label) {
    Map<Object, Integer> r = new LinkedHashMap<>();
    List<Object> ks = new ArrayList<>(t.keySet());
    int left = amount;
    for (int i = 0; i < ks.size(); i++) {
      if (i == ks.size() - 1) {
        r.put(ks.get(i), left);
        break;
      }
      // Forge gives a maximum for each target, such as 1 for "mana of different colors".
      int rest = 0, room = 0;
      for (Object k : ks.subList(i + 1, ks.size())) {
        rest += one ? 1 : 0;
        room += most(t, k, amount);
      }
      Integer v =
          getInteger(
              "Distribute "
                  + amount
                  + " "
                  + label
                  + ": how many to "
                  + str(ks.get(i))
                  + " ("
                  + left
                  + " left)",
              Math.max(one ? 1 : 0, left - room),
              Math.min(most(t, ks.get(i), amount), left - rest),
              false);
      r.put(ks.get(i), v);
      left -= v;
    }
    return r;
  }

  private static int most(Map<Object, Integer> t, Object k, int amount) {
    return t.get(k) == null ? amount : Math.min(amount, t.get(k));
  }

  public void message(String m, String t) {
    seat.view.tell(m);
  }

  public void showErrorDialog(String m, String t) {
    seat.view.tell("ERROR: " + m);
  }

  public boolean showConfirmDialog(String m, String t, String y, String n, boolean d) {
    return yes(m, y, n);
  }

  public int showOptionDialog(String m, String t, FSkinProp i, List<String> o, int d) {
    Ask a = new Ask();
    a.msg = CardText.clean(t + ": " + m);
    a.min = a.max = 1;
    a.yesNo = o.size() == 2;
    a.opts = o;
    return ask(a).get(0);
  }

  public String showInputDialog(
      String m, String t, FSkinProp i, String init, List<String> o, boolean num) {
    if (o != null && !o.isEmpty()) return o.get(showOptionDialog(m, t, i, o, 0));
    Ask a = new Ask();
    a.msg = CardText.clean(m);
    a.opts = List.of();
    a.text = true;
    ask(a);
    return a.textAns == null ? init : a.textAns;
  }

  public boolean confirm(CardView c, String q, boolean d, List<String> o) {
    return yes(
        (c == null ? "" : cv(c) + " - ") + q,
        o != null && o.size() > 1 ? o.get(0) : "Yes",
        o != null && o.size() > 1 ? o.get(1) : "No");
  }

  public <T> List<T> getChoices(
      String m, int min, int max, List<T> c, List<T> sel, FSerializableFunction<T, String> d) {
    return pick(m, min, max, c, false, d);
  }

  public Integer getInteger(String m, int min, int max, boolean desc) {
    if (min >= max) return min;
    Ask a = new Ask();
    a.msg = CardText.clean(m);
    a.min = min;
    a.max = max;
    a.integer = true;
    a.opts = List.of();
    return ask(a).get(0);
  }

  public Integer getInteger(String m, int min, int max, int cut) {
    return getInteger(m, min, max, false);
  }

  public <T> T one(String m, List<T> c, FSerializableFunction<T, String> d) {
    List<T> r = pick(m, 1, 1, c, false, d);
    return r.isEmpty() ? null : r.get(0);
  }

  public <T> void reveal(String m, List<T> items) {
    seat.view.tell(
        "REVEALED to you: "
            + m
            + " -> "
            + (items == null
                ? ""
                : items.stream().map(this::str).collect(Collectors.joining(", "))));
  }

  public <T> List<T> many(
      String t, String top, int min, int max, List<T> src, List<T> dest, CardView c) {
    List<T> r = dest == null ? new ArrayList<>() : new ArrayList<>(dest);
    r.addAll(
        pick(
            t + (top == null ? "" : " [" + top + "]") + (c == null ? "" : " (for " + cv(c) + ")"),
            min,
            max,
            src,
            false,
            null));
    return r;
  }

  public <T> forge.gui.interfaces.IGuiGame.OrderResult<T> order(
      String t,
      String top,
      int rmin,
      int rmax,
      List<T> src,
      List<T> dest,
      CardView c,
      boolean sb,
      boolean rem) {
    int n = src == null ? 0 : src.size();
    if (rmin == 0
        && rmax == 0
        && dest == null
        && t != null
        && t.toLowerCase().matches(".*(exile|graveyard).*"))
      return new forge.gui.interfaces.IGuiGame.OrderResult<>(new ArrayList<>(src), false);
    List<T> r = dest == null ? new ArrayList<>() : new ArrayList<>(dest);
    int min = rmax < 0 ? 0 : n - rmax;
    // Forge also uses this dialog to choose only some cards, such as which attackers to exert.
    boolean all = min == n;
    r.addAll(
        pick(
            t
                + (top == null || !all ? "" : " [first in your list = " + top + "]")
                + (c == null ? "" : " (for " + cv(c) + ")"),
            min,
            n - Math.max(0, rmin),
            src,
            all,
            null));
    return new forge.gui.interfaces.IGuiGame.OrderResult<>(r, false);
  }

  public <T> List<T> insertInList(String t, T n, List<T> old) {
    int i =
        old.isEmpty()
            ? 0
            : getInteger(
                t
                    + ": position for "
                    + str(n)
                    + " (0=first) among "
                    + old.stream().map(this::str).collect(Collectors.joining(", ")),
                0,
                old.size(),
                false);
    List<T> r = new ArrayList<>(old);
    r.add(i, n);
    return r;
  }

  public List<PaperCard> sideboard(CardPool s, CardPool m, String g) {
    return null;
  }

  public GameEntityView chooseSingleEntityForEffect(
      String t, List<? extends GameEntityView> o, DelayedReveal dr, boolean opt) {
    List<GameEntityView> r = chooseEntitiesForEffect(t, o, opt ? 0 : 1, 1, dr);
    return r.isEmpty() ? null : r.get(0);
  }

  public List<GameEntityView> chooseEntitiesForEffect(
      String t, List<? extends GameEntityView> o, int min, int max, DelayedReveal dr) {
    if (dr != null && dr.getCards().size() > o.size()) look(dr);
    return pick(t, min, max, new ArrayList<GameEntityView>(o), false, null);
  }

  /**
   * Shows all the cards a player looks at while choosing, not only those that may be chosen. They
   * are sorted, because their order is not the player's to know. A later look replaces an earlier
   * one that was not read yet, for example in a loop.
   */
  private void look(DelayedReveal dr) {
    Map<String, Integer> n = new TreeMap<>();
    for (CardView c : dr.getCards()) n.merge(c.getCurrentState().getName(), 1, Integer::sum);
    String zones = dr.getZone().stream().map(z -> z.name().toLowerCase()).sorted().toList() + "",
        start =
            "You look at "
                + (dr.getOwner().equals(seat.me.getView())
                    ? "your"
                    : dr.getOwner().getName() + "'s")
                + " "
                + zones.replaceAll("[\\[\\]]", "").replace(", ", " and ");
    seat.view.retell(
        start,
        ", "
            + dr.getCards().size()
            + " cards: "
            + n.entrySet().stream()
                .map(e -> (e.getValue() > 1 ? e.getValue() + " " : "") + e.getKey())
                .collect(Collectors.joining("; ")));
  }

  public List<CardView> manipulateCardList(
      String t, Iterable<CardView> cards, Iterable<CardView> man, ZoneType z) {
    List<CardView> m = new ArrayList<>();
    man.forEach(m::add);
    List<CardView> rest = new ArrayList<>();
    cards.forEach(x -> {
      if (!m.contains(x)) rest.add(x);
    });
    List<CardView> top =
        pick(
            t + ": list the cards to keep on TOP in order (first = top); the others go to " + z,
            0,
            m.size(),
            m,
            true,
            null);
    List<CardView> r = new ArrayList<>(top);
    r.addAll(rest);
    for (CardView x : m) if (!top.contains(x)) r.add(x);
    return r;
  }

  public void setCard(CardView c) {}

  public void setPlayerAvatar(LobbyPlayer p, IHasIcon i) {}

  public boolean isUiSetToSkipPhase(PlayerView p, PhaseType ph) {
    return false;
  }

  public boolean canPickStackTargets() {
    return true;
  }

  public void showRevealedCards(Iterable<CardView> c) {}
}
