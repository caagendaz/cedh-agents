import forge.*;
import forge.ai.*;
import forge.card.*;
import forge.card.mana.*;
import forge.deck.*;
import forge.game.*;
import forge.game.card.*;
import forge.game.combat.*;
import forge.game.event.*;
import forge.game.phase.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.staticability.*;
import forge.game.zone.*;
import forge.gamemodes.match.*;
import forge.gamemodes.match.input.*;
import forge.gui.*;
import forge.interfaces.*;
import forge.item.*;
import forge.localinstance.skin.FSkinProp;
import forge.player.*;
import forge.trackable.*;
import forge.util.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.stream.*;

/** One player at the table. */
final class Seat extends AbstractGuiGame {
  final int idx;
  final String deckName, token;
  PlayerControllerHuman pc;
  Player me;
  volatile Ask ask;
  volatile Future<?> edt = CompletableFuture.completedFuture(null);
  volatile String prompt = "";
  volatile CardView about;
  volatile List<CardView> affected = List.of();
  String okL = "OK", caL = "Cancel";
  boolean okE, caE;
  final List<String> notes = new ArrayList<>();
  int logSeen = 0;
  String lastBoard = "";
  final Set<String> seenText = new HashSet<>();
  // exchange with the client
  final Object mon = new Object();
  String talkMsg, sayShell;
  final List<String> heard = new ArrayList<>();
  final Set<String> keyAsked = new HashSet<>();
  String published;
  Deque<String> queue = new ArrayDeque<>();
  String err;
  long publishedAt;
  int decisions = 0, timeouts = 0;
  int decisionNo = 0;
  // passing policy
  String mode = "";
  PhaseType modePhase;
  int modeTurn = -1, stackMark = 0;
  static final Set<String> KEY =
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

  final Set<String> ignored = new HashSet<>();
  int ignoredTurn = -1;
  int seqMark = 0, seqLen = 1;
  // The prompt this player was last shown, and whether the next priority must be shown whatever
  // it offers.
  volatile Input pubIn;
  List<Act> pubActs;
  boolean mustAsk;

  Seat(int i, String d, String t) {
    idx = i;
    deckName = d;
    token = t;
  }

  // ---- dialogs ----
  List<Integer> ask(Ask a) {
    if (GameEnd.over != null) return defaults(a);
    ask = a;
    try {
      return a.ans.get();
    } catch (Exception e) {
      return defaults(a);
    } finally {
      ask = null;
    }
  }

  volatile Ask vote;

  Ask cur() {
    Ask a = ask;
    return a != null ? a : vote;
  }

  static List<Integer> defaults(Ask a) {
    List<Integer> r = new ArrayList<>();
    if (a.integer) {
      r.add(a.min);
      return r;
    }
    for (int i = 0; i < a.min && i < a.opts.size(); i++) r.add(i);
    return r;
  }

  String str(Object o) {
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
        c.canBeShownTo(me.getView())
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
                + (c.getController().equals(me.getView()) ? "" : ", " + c.getController().getName())
                + ")"
            : "");
  }

  <T> List<T> pick(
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

  boolean yes(String msg, String y, String n) {
    Ask a = new Ask();
    a.msg = CardText.clean(msg);
    a.min = a.max = 1;
    a.yesNo = true;
    a.opts = List.of(y, n);
    return ask(a).get(0) == 0;
  }

  void note(String s) {
    synchronized (notes) {
      notes.add(CardText.clean(s));
    }
  }

  @Override
  public void setOriginalGameController(PlayerView p, IGameController c) {
    pc = (PlayerControllerHuman) c;
    me = pc.getPlayer();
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
        + (l.isEmpty()
            ? ""
            : "  Cards affected: "
                + l.stream().map(this::cv).collect(Collectors.joining(", "))
                + "\n");
  }

  public void updateButtons(PlayerView o, String l1, String l2, boolean e1, boolean e2, boolean f) {
    okL = l1;
    caL = l2;
    okE = e1;
    caE = e2;
  }

  public void flashIncorrectAction() {
    err = "The engine rejected that selection.";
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
                    + b.stream().map(this::cv).collect(Collectors.joining(", "))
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
    if (!own) note("Combat damage was assigned automatically (lethal to each blocker in order).");
    return r;
  }

  int loyalty(CardView.CardStateView c) {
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

  static int most(Map<Object, Integer> t, Object k, int amount) {
    return t.get(k) == null ? amount : Math.min(amount, t.get(k));
  }

  public void message(String m, String t) {
    note(m);
  }

  public void showErrorDialog(String m, String t) {
    note("ERROR: " + m);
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
    note(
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
  void look(DelayedReveal dr) {
    Map<String, Integer> n = new TreeMap<>();
    for (CardView c : dr.getCards()) n.merge(c.getCurrentState().getName(), 1, Integer::sum);
    String zones = dr.getZone().stream().map(z -> z.name().toLowerCase()).sorted().toList() + "",
        start =
            "You look at "
                + (dr.getOwner().equals(me.getView()) ? "your" : dr.getOwner().getName() + "'s")
                + " "
                + zones.replaceAll("[\\[\\]]", "").replace(", ", " and ");
    synchronized (notes) {
      notes.removeIf(x -> x.startsWith(start));
    }
    note(
        start
            + ", "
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

  // ---- what this player may see ----
  boolean sees(Card c) {
    return c.getView().canBeShownTo(me.getView());
  }

  String nm(Card c) {
    return sees(c) || !c.isFaceDown() && c.isInZone(ZoneType.Battlefield)
        ? c.getName()
        : "(hidden)";
  }

  String brief(Card c) {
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
      if (c.getAttachedTo() != null) f.add("on #" + c.getAttachedTo().getId());
      if (c.isPhasedOut()) f.add("phased out");
      if (c.getChosenColors() != null && c.getChosenColors().iterator().hasNext())
        f.add("chosen " + c.getChosenColors());
      if (c.getOwner() != c.getController()) f.add("owner P" + pi(c.getOwner()));
      if (!f.isEmpty()) s.append("[").append(String.join(",", f)).append("]");
    }
    return s.toString();
  }

  int pi(Player p) {
    return MtgTable.game.getRegisteredPlayers().indexOf(p);
  }

  void learn(Collection<Card> cs, StringBuilder b) {
    for (Card c : cs)
      if (sees(c)
          && (!c.isFaceDown() || c.getController() == me)
          && !c.isToken()
          && !c.isBasicLand()
          && seenText.add(c.getName())) b.append("  ").append(CardText.text(c)).append("\n");
  }

  String board() {
    StringBuilder s = new StringBuilder();
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    s.append("TURN ")
        .append(ph.getTurn())
        .append(" - active: P")
        .append(pi(ph.getPlayerTurn()))
        .append(" - ")
        .append(ph.getPhase() == null ? "pregame" : ph.getPhase().nameForUi)
        .append("\n");
    for (Player p : MtgTable.game.getRegisteredPlayers()) {
      s.append("P").append(pi(p)).append(p == me ? " (YOU) " : " ").append(p.getName());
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
      String
          l = bf.stream().filter(Card::isLand).map(this::brief).collect(Collectors.joining(", ")),
          nl =
              bf.stream()
                  .filter(c -> !c.isLand())
                  .map(this::brief)
                  .collect(Collectors.joining(", "));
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
      if (p != me) {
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
                "[P" + pi(si.getActivatingPlayer()) + "] " + CardText.copyText(si),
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
      for (Card a : cb.getAttackers())
        s.append(brief(a))
            .append(" -> ")
            .append(cb.getDefenderByAttacker(a))
            .append(cb.getBlockers(a).isEmpty() ? "" : " blocked by " + cb.getBlockers(a))
            .append("; ");
      s.append("\n");
    }
    s.append("YOUR HAND: ")
        .append(
            StreamSupport.stream(me.getCardsIn(ZoneType.Hand).spliterator(), false)
                .map(c -> c.getName() + "#" + c.getId() + (c.isLand() ? "" : " " + c.getManaCost()))
                .collect(Collectors.joining(", ")))
        .append("\n");
    return s.toString();
  }

  String names(Player p, ZoneType z) {
    return StreamSupport.stream(p.getCardsIn(z).spliterator(), false)
        .map(c -> nm(c).equals("(hidden)") ? "(hidden)" : nm(c) + "#" + c.getId())
        .collect(Collectors.joining(", "));
  }

  String pool(Player p) {
    StringBuilder s = new StringBuilder();
    for (byte c : ManaAtom.MANATYPES) {
      int n = p.getManaPool().getAmountOfColor(c);
      if (n > 0) s.append(n).append(MagicColor.toShortString(c)).append(" ");
    }
    return s.toString().trim();
  }

  // ---- actions ----
  List<SpellAbility> all(Card c) {
    return c.getAllPossibleAbilities(me, true);
  }

  List<Card> actionCards() {
    LinkedHashSet<Card> r = new LinkedHashSet<>();
    for (ZoneType z :
        new ZoneType[] {ZoneType.Hand, ZoneType.Command, ZoneType.Battlefield, ZoneType.Flashback})
      for (Card c : me.getCardsIn(z)) r.add(c);
    for (Player p : MtgTable.game.getPlayers())
      if (p != me) for (Card c : p.getCardsIn(ZoneType.Battlefield)) r.add(c);
    for (Player p : MtgTable.game.getPlayers()) {
      for (Card c : p.getCardsIn(ZoneType.Exile)) r.add(c);
      for (Card c : p.getCardsIn(ZoneType.Graveyard)) r.add(c);
      if (p == me && !p.getCardsIn(ZoneType.Library).isEmpty())
        r.add(p.getCardsIn(ZoneType.Library).get(0));
    }
    return new ArrayList<>(r);
  }

  boolean affordable(SpellAbility sa) {
    boolean[] r = {true};
    try {
      me.runWithController(
          () -> {
            r[0] =
                (sa.getPayCosts() == null
                        || !sa.getPayCosts().hasManaCost()
                        || ComputerUtilMana.canPayManaCost(sa, me, 0, false))
                    && ComputerUtilAbility.isFullyTargetable(sa);
          },
          new PlayerControllerAi(MtgTable.game, me, me.getOriginalLobbyPlayer()));
    } catch (RuntimeException e) {
    }
    return r[0];
  }

  /**
   * The card that forbids casting or activating this now, or null. The engine tests this only after
   * the costs are chosen. With X in the cost, a ban counts only if another X does not avoid it.
   */
  String blocker(SpellAbility sa) {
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
                  && StaticAbilityCantBeCast.applyCantBeActivatedAbility(st, sa, h, me))
            return c.getName();
    } catch (RuntimeException e) {
      Transcript.log("BLOCKER CHECK FAILED for " + h.getName() + ": " + e);
    }
    return null;
  }

  boolean cantCast(StaticAbility st, SpellAbility sa, Card as) {
    if (!StaticAbilityCantBeCast.applyCantBeCastAbility(st, sa, as, me)) return false;
    if (!sa.costHasManaX()) return true;
    as.setLKICMC(as.getCMC() + sa.getPayCosts().getCostMana().getAmountOfX());
    try {
      return StaticAbilityCantBeCast.applyCantBeCastAbility(st, sa, as, me);
    } finally {
      as.setLKICMC(-1);
    }
  }

  /** no: the card that forbids this action, or null. */
  record Act(String tok, SpellAbility sa, boolean mana, boolean can, String no) {}

  List<Act> acts() {
    List<Act> r = new ArrayList<>();
    for (Card c : actionCards()) {
      int k = 0, mk = 0;
      List<SpellAbility> l;
      try {
        l = all(c);
      } catch (RuntimeException e) {
        continue;
      }
      for (SpellAbility sa : l) {
        boolean m = sa.isManaAbility();
        String no = blocker(sa);
        r.add(
            new Act(
                "#" + c.getId() + "." + (m ? "m" + (mk++) : "" + (k++)),
                sa,
                m,
                no == null && (m || affordable(sa)),
                no));
      }
    }
    return r;
  }

  void notPlayed(SpellAbility sa) {
    String no = blocker(sa),
        what =
            sa.getHostCard().getName()
                + (sa.isSpell() ? " was not cast" : " was not activated")
                + ", and everything was put back: ";
    note(
        what
            + (no != null
                ? no + " forbids it."
                : "you cancelled, a cost or target was not completed"
                    + (sa.isSpell() && sa.costHasManaX()
                        ? ", or a card forbids it with this X."
                        : ", or a card forbids it.")));
  }

  String key(SpellAbilityStackInstance si) {
    return si.getActivatingPlayer().getName()
        + "|"
        + (si.isSpell() ? "spell" : si.isTrigger() ? "trigger" : "ability")
        + "|"
        + si.getSourceCard().getName();
  }

  int oppStackMax() {
    int m = 0;
    for (SpellAbilityStackInstance si : MtgTable.game.getStack())
      if (si.getActivatingPlayer() != me) m = Math.max(m, si.getId());
    return m;
  }

  /** Null if this priority should be passed without asking; otherwise the actions on offer. */
  List<Act> priorityActions() {
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    int turn = ph.getTurn();
    if (ignoredTurn != turn) {
      ignored.clear();
      ignoredTurn = turn;
    }
    if (mustAsk) {
      mustAsk = false;
      mode = "";
      return acts();
    }
    boolean mine = ph.getPlayerTurn() == me, empty = MtgTable.game.getStack().isEmpty();
    if (mode.equals("yield")
        && mine
        && empty
        && ph.getPhase() == PhaseType.MAIN1
        && modePhase != null
        && modePhase.isBefore(PhaseType.MAIN1)) mode = "";
    if (mode.equals("yield") && modeTurn != turn || mode.equals("resolve") && empty) mode = "";
    if (mode.equals("yield") && (empty || oppStackMax() <= stackMark)) return null;
    if (mode.equals("resolve") && oppStackMax() <= stackMark) return null;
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
                && acts().stream()
                    .anyMatch(x ->
                        x.can
                            && !x.mana
                            && CardText.costOf(x.sa).toLowerCase().contains("unblocked attacker"))))
          return null;
      } else if (p != PhaseType.UPKEEP
          && p != PhaseType.END_OF_TURN
          && !(p == PhaseType.COMBAT_DECLARE_ATTACKERS && attacked())) return null;
    }
    List<Act> a = acts();
    boolean main = mine && empty && ph.getPhase() == PhaseType.MAIN1;
    int most = mostMana(a);
    String cols = colours(a);
    boolean any =
        a.stream()
            .anyMatch(
                x -> !x.mana && x.no == null && (main || x.can || couldPay(x.sa, most, cols)));
    String key = keySpell();
    if (key != null && Talk.left() > 0 && keyAsked.add(turn + "|" + key)) any = true;
    Takeback tk = Takeback.last;
    if (tk != null
        && tk.hits(this)
        && Takeback.whyNot(this) == null
        && Talk.left() > 0
        && tk.prompted.add(idx)) any = true;
    if (!any) return null;
    mode = "";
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
      return si.getActivatingPlayer() != me
              && si.getSourceCard() != null
              && KEY.contains(si.getSourceCard().getName())
          ? key(si)
          : null;
    } catch (RuntimeException e) {
      return null;
    }
  }

  /**
   * A generous upper limit on the mana this player could make now. The engine's own estimate misses
   * some sources (for example "tap an untapped legendary creature"), so it must not decide alone
   * whether a player is asked.
   */
  int mostMana(List<Act> a) {
    int n = me.getManaPool().totalMana(), creatures = 0;
    for (Card c : me.getCardsIn(ZoneType.Battlefield))
      if (c.isCreature() && !c.isTapped()) creatures++;
    int doubler = 1;
    for (Card c : me.getCardsIn(ZoneType.Battlefield))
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
    for (String x : pool(me).split(" ")) b.append(x);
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

  boolean lifePay() {
    return prompt != null && prompt.toLowerCase().contains("life total");
  }

  boolean couldPay(SpellAbility sa, int most, String cols) {
    try {
      if (sa.getPayCosts() == null || !sa.getPayCosts().hasManaCost()) return false;
      boolean[] t = {true};
      me.runWithController(
          () -> t[0] = ComputerUtilAbility.isFullyTargetable(sa),
          new PlayerControllerAi(MtgTable.game, me, me.getOriginalLobbyPlayer()));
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

  boolean attacked() {
    Combat c = MtgTable.game.getCombat();
    if (c == null) return false;
    for (Card a : c.getAttackers()) if (c.getDefenderPlayerByAttacker(a) == me) return true;
    return false;
  }

  // ---- rendering ----
  Input lastIn;

  String render(Input in, List<Act> acts) {
    try {
      return render0(in, acts);
    } finally {
      lastIn = in;
    }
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
      me.getCardsIn(ZoneType.Hand).forEach(cs::add);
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

  String render0(Input in, List<Act> acts) {
    Ask a = cur();
    StringBuilder s = news(!(a == null && in instanceof InputPayMana));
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
      else if (a == vote) {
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
    s.append(in instanceof InputPassPriority ? "You have priority." : prompt).append("\n");
    if (!(in instanceof InputPassPriority)) s.append(beside());
    if (in instanceof InputPassPriority && keySpell() != null && Talk.left() > 0)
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
      for (Act x : acts)
        if (!x.mana && x.can)
          s.append("  ").append(x.tok).append("  ").append(label(x.sa)).append("\n");
      String no =
          acts.stream()
              .filter(x -> !x.mana && !x.can && x.no == null)
              .map(x ->
                  x.tok + " " + x.sa.getHostCard().getName() + " {" + CardText.costOf(x.sa) + "}")
              .collect(Collectors.joining("; "));
      if (!no.isEmpty())
        s.append(
                "  Legal timing, but the engine estimates you cannot pay or target it now (you"
                    + " may still try, e.g. after making mana): ")
            .append(no)
            .append("\n");
      String ban =
          acts.stream()
              .filter(x -> x.no != null)
              .map(x -> x.tok + " " + x.sa.getHostCard().getName() + " (" + x.no + ")")
              .collect(Collectors.joining("; "));
      if (!ban.isEmpty())
        s.append("  You cannot cast or activate these now, because of the card in brackets: ")
            .append(ban)
            .append("\n");
      String m =
          acts.stream()
              .filter(x -> x.mana && x.no == null)
              .map(x ->
                  x.tok
                      + " "
                      + x.sa.getHostCard().getName()
                      + " ("
                      + CardText.shortMana(x.sa)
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
              me.getManaPool().totalMana() > 0 ? pool(me) + " (spend with w u b r g c)" : "none")
          .append("\n  Sources: ");
      List<String> src = new ArrayList<>();
      for (Card c : payCards()) {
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
      if (okE) {
        Set<String> auto = new LinkedHashSet<>();
        for (CardView v : getSelection().actionable())
          if (getActionableStrength(v) > 1)
            auto.add(v.getCurrentState().getName() + "#" + v.getId());
        s.append("  ok = pay automatically")
            .append(auto.isEmpty() ? "" : " using " + auto)
            .append("\n");
      }
      if (caE)
        s.append(
            "  cancel = do not pay (a spell or ability you are casting is taken back; a payment"
                + " that an effect asks you for counts as declined)\n");
    } else {
      Selection sel = getSelection();
      Set<String> seen = new LinkedHashSet<>();
      for (CardView c : sel.cards()) seen.add("#" + c.getId() + " " + cv(c));
      for (TrackableObject o : sel.targets())
        if (o instanceof PlayerView p) seen.add("p" + pidx(p) + " " + p.getName());
        else if (o instanceof StackItemView v)
          seen.add("s" + v.getId() + " " + CardText.clean(v.getText()));
      if (in instanceof InputLondonMulligan)
        me.getCardsIn(ZoneType.Hand).forEach(c -> seen.add("#" + c.getId() + " " + c.getName()));
      if (in instanceof InputAttack) {
        for (GameEntity g : MtgTable.game.getCombat().getDefenders())
          seen.add(
              g instanceof Player p
                  ? "p" + pi(p) + " attack " + p.getName() + " with the creatures you name next"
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
        for (CardView c : sel.actionable()) seen.add("#" + c.getId() + " " + cv(c));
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
                    .map(o -> o instanceof CardView c ? cv(c) : CardText.clean(o))
                    .collect(Collectors.joining(", ")))
            .append("\n");
      if (okE)
        s.append("  ok = ")
            .append(
                in instanceof InputAttack
                    ? "finish declaring attackers (attack with nothing if none declared)"
                    : in instanceof InputBlock
                        ? "finish declaring blockers"
                        : okL
                            + (declines(in)
                                ? " - you have chosen NOTHING, so this declines (inside a"
                                    + " sequence use none instead)"
                                : ""))
            .append("\n");
      if (caE && !(in instanceof InputAttack)) s.append("  cancel = ").append(caL).append("\n");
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
        && getSelection().chosen().isEmpty()
        && (!getSelection().cards().isEmpty() || !offered(in).isEmpty());
  }

  int fullAt = -99;

  static List<String> blocks(String b) {
    List<String> r = new ArrayList<>();
    StringBuilder c = new StringBuilder();
    for (String l : b.split("\n")) {
      if (!l.startsWith("   ") && c.length() > 0) {
        r.add(c.toString());
        c.setLength(0);
      }
      c.append(l).append("\n");
    }
    r.add(c.toString());
    return r;
  }

  String boardDiff(String b) {
    int t = MtgTable.game.getPhaseHandler().getTurn();
    if (lastBoard.isEmpty() || t != fullAt) {
      fullAt = t;
      return "--- TABLE ---\n" + b;
    }
    Set<String> old = new HashSet<>(blocks(lastBoard));
    StringBuilder s = new StringBuilder("--- TABLE (changed parts only) ---\n");
    int same = 0;
    for (String x : blocks(b))
      if (old.contains(x) && !x.startsWith("TURN") && !x.startsWith("STACK")) same++;
      else s.append(x);
    return s.toString();
  }

  int pidx(PlayerView p) {
    for (Player q : MtgTable.game.getRegisteredPlayers()) if (q.getId() == p.getId()) return pi(q);
    return -1;
  }

  Collection<Card> payCards() {
    LinkedHashSet<Card> r = new LinkedHashSet<>();
    for (ZoneType z :
        new ZoneType[] {ZoneType.Battlefield, ZoneType.Hand, ZoneType.Graveyard, ZoneType.Exile})
      me.getCardsIn(z).forEach(r::add);
    return r;
  }

  String label(SpellAbility sa) {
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

  String exec(Input in, List<Act> acts, String t) {
    Ask a = cur();
    if (a != null) {
      if (a == vote) return castVote(a, t);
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
          mode = "resolve";
          stackMark = oppStackMax();
          break;
        case "yield":
          mode = "yield";
          modePhase = MtgTable.game.getPhaseHandler().getPhase();
          modeTurn = MtgTable.game.getPhaseHandler().getTurn();
          stackMark = oppStackMax();
          break;
        case "ignore":
          if (top != null) ignored.add(key(top));
          break;
        default:
          List<Act> m =
              acts.stream().filter(x -> x.tok.equals(t) || x.tok.startsWith(t + ".")).toList();
          if (m.size() > 1) {
            List<Act> nm = m.stream().filter(x -> !x.mana).toList();
            if (nm.size() == 1) m = nm;
          }
          if (m.isEmpty()) return "'" + t + "' is not an available action now.";
          if (m.size() > 1)
            return t
                + " has several abilities: use "
                + m.stream().map(Act::tok).collect(Collectors.joining(" or "))
                + ".";
          SpellAbility sa = m.get(0).sa;
          onEdt(() -> pp.selectAbility(sa));
          return null;
      }
      onEdt(pp::passPriority);
      return null;
    }
    if (t.equals("ok") || t.equals("yes") || t.equals("auto")) {
      if (!okE) return "'ok' is not available now.";
      if (seqLen > 1 && declines(in))
        return "This prompt is an optional choice and you have chosen nothing, so ok would"
            + " decline it. Pick a card, or answer none to decline.";
      onEdt(in::selectButtonOK);
      return null;
    }
    if (t.equals("none") && okE && declines(in)) {
      onEdt(in::selectButtonOK);
      return null;
    }
    if (t.equals("cancel") || t.equals("no")) {
      if (!caE) return "'cancel' is not available now.";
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
      for (Card c : payCards()) {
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
            getSelection().cards().stream().anyMatch(v -> v.getId() == id)
                || getSelection().actionable().stream().anyMatch(v -> v.getId() == id)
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
    Ask a = ask;
    return (a != null ? a.msg : in == null ? "" : in.getClass().getSimpleName() + prompt)
        .replaceAll("\\d+", "");
  }

  /**
   * Runs one answer. "p3+" answers this prompt and every next prompt of the same kind; "any3" picks
   * three listed cards that are not being kept.
   */
  String many(Input in, List<Act> acts, String t) {
    if (t.startsWith("\1")) {
      int c = t.indexOf('\1', 1);
      if (!kind(in).equals(t.substring(c + 1))) return null;
      String e = exec(in, acts, t.substring(1, c));
      if (e == null) queue.addFirst(t);
      return e;
    }
    if (t.length() > 1 && t.endsWith("+")) {
      String b = t.substring(0, t.length() - 1);
      if (ask == null && in instanceof InputPassPriority) return null;
      String k = kind(in), e = many(in, acts, b);
      if (e == null) queue.addFirst("\1" + b + "\1" + k);
      return e;
    }
    if (t.matches("any\\d+")) {
      Ask a = ask;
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
      vote = null;
      return null;
    }
    if (t.equals("agree") || t.equals("yes") || t.equals("ok")) {
      l.agree(this, Integer.MAX_VALUE);
      vote = null;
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
      vote = null;
      return null;
    }
    return "Answer agree, or stop:K with a whole number K.";
  }

  Act find(String t) {
    for (Card c : actionCards())
      if (t.startsWith("#" + c.getId() + ".") || t.equals("#" + c.getId())) {
        int k = 0, mk = 0;
        List<Act> plain = new ArrayList<>(), l = new ArrayList<>();
        for (SpellAbility sa : all(c)) {
          boolean m = sa.isManaAbility();
          Act x =
              new Act("#" + c.getId() + "." + (m ? "m" + (mk++) : "" + (k++)), sa, m, true, null);
          if (x.tok.equals(t)) return x;
          l.add(x);
          if (!m) plain.add(x);
        }
        if (t.indexOf('.') < 0)
          return plain.size() == 1 ? plain.get(0) : l.size() == 1 ? l.get(0) : null;
      }
    return null;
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
        if (ask != null) return null;
        nap(1);
      }
      nap(1);
    }
    if (pc.getInputQueue().getInput() != in
        || in instanceof InputPayMana pm && pm.isActivatingManaAbility()
        || ask != null) return null;
    return in;
  }

  void step() throws InterruptedException {
    Ask a = cur();
    Input in = null;
    List<Act> acts = null;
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
        acts = looping ? List.of() : !queue.isEmpty() && in == pubIn ? pubActs : priorityActions();
        if (acts == null) {
          onEdt(pp::passPriority);
          while (!edt.isDone()) Thread.sleep(1);
          return;
        }
      }
      if (prompt.contains("won the coin toss")) {
        onEdt(() -> input.selectPlayer(MtgTable.game.getRegisteredPlayers().get(0), null));
        waitDone();
        for (int i = 0; i < 200 && pc.getInputQueue().getInput() == input; i++) {
          if (okE && i == 50) onEdt(input::selectButtonOK);
          Thread.sleep(10);
        }
        return;
      }
      if (in instanceof InputLondonMulligan && okE && prompt.contains("Return 0 card")) {
        if ("ok".equals(queue.peek())) queue.poll();
        onEdt(input::selectButtonOK);
        waitDone();
        return;
      }
      if (in instanceof InputAttack
          && okE
          && queue.isEmpty()
          && mode.equals("yield")
          && modeTurn == MtgTable.game.getPhaseHandler().getTurn()) {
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
        acts = priorityActions();
        if (acts == null) acts = acts();
      }
    } else if (!queue.isEmpty() && seqMark != StackWatch.othersPut(idx)) {
      err =
          "An opponent acted, so the rest of your sequence was dropped: " + String.join(" ", queue);
      queue.clear();
    }
    if (!queue.isEmpty()) {
      String t = queue.poll();
      String e = many(in, acts, t);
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
  void publish(Input in, List<Act> acts) throws InterruptedException {
    String txt = render(in, acts);
    pubActs = acts;
    pubIn = cur() == null ? in : null;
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
          note("You took too long, so the harness answered for you.");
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
    Ask a = cur();
    if (a != null && a == vote) return "agree";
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
        : okE
            ? "ok"
            : caE
                ? "cancel"
                : getSelection().cards().isEmpty()
                    ? "p0"
                    : "#" + getSelection().cards().get(0).getId();
  }

  void waitDone() throws InterruptedException {
    long t = System.currentTimeMillis();
    while (!edt.isDone() && ask == null && System.currentTimeMillis() - t < 5000) nap(1);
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
            cur() != null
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
