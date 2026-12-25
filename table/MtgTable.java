import com.sun.net.httpserver.*;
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
import forge.game.undo.*;
import forge.game.zone.*;
import forge.gamemodes.match.*;
import forge.gamemodes.match.input.*;
import forge.gui.*;
import forge.interfaces.*;
import forge.item.*;
import forge.localinstance.properties.ForgePreferences.FPref;
import forge.localinstance.skin.FSkinProp;
import forge.model.FModel;
import forge.player.*;
import forge.trackable.*;
import forge.util.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.stream.*;

/**
 * Four-seat Commander table. Each seat is driven over local HTTP with a secret token and is shown
 * only what that player may see.
 */
public class MtgTable {
  static final Map<String, Seat> SEATS = new LinkedHashMap<>(); // token -> seat
  static volatile Game game;
  static volatile String over = null, summary = null;
  static Path out;
  static final long START = System.currentTimeMillis();
  static long seatTimeoutMs = 25 * 60_000L;
  static int maxTurns = 1000;

  static synchronized void log(String s) {
    try {
      Files.writeString(
          out.resolve("transcript.log"),
          String.format("[%6.1f] %s%n", (System.currentTimeMillis() - START) / 1000.0, s),
          StandardOpenOption.CREATE,
          StandardOpenOption.APPEND);
    } catch (IOException e) {
      e.printStackTrace();
    }
  }

  static String clean(Object o) {
    return o == null
        ? ""
        : String.valueOf(o)
            .replaceAll("<[^>]+>", "")
            .replace("\\r\\n", " ")
            .replaceAll("[\\r\\n]+", " / ")
            .trim();
  }

  /** A question that blocks the engine until answered. */
  static class Ask {
    String msg;
    List<String> opts;
    int min, max;
    boolean ordered, text, integer, yesNo;
    final CompletableFuture<List<Integer>> ans = new CompletableFuture<>();
    String textAns;
    Runnable note;
  }

  static class Seat extends AbstractGuiGame {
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
      if (over != null) return defaults(a);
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
        return clean(
            (s.getHostCard() == null ? "" : s.getHostCard().getName() + ": ") + s.getDescription());
      return clean(o);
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
                  + (c.getController().equals(me.getView())
                      ? ""
                      : ", " + c.getController().getName())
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
      a.msg = clean(msg);
      a.min = min;
      a.max = max;
      a.ordered = ordered;
      a.opts =
          l.stream()
              .map(x -> {
                String s = null;
                try {
                  if (d != null) s = clean(d.apply(x));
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
      a.msg = clean(msg);
      a.min = a.max = 1;
      a.yesNo = true;
      a.opts = List.of(y, n);
      return ask(a).get(0) == 0;
    }

    void note(String s) {
      synchronized (notes) {
        notes.add(clean(s));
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
      prompt = clean(m);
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

    public void updateButtons(
        PlayerView o, String l1, String l2, boolean e1, boolean e2, boolean f) {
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

    public SpellAbilityView getAbilityToPlay(
        CardView h, List<SpellAbilityView> l, ITriggerEvent t) {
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
      a.msg = clean(t + ": " + m);
      a.min = a.max = 1;
      a.yesNo = o.size() == 2;
      a.opts = o;
      return ask(a).get(0);
    }

    public String showInputDialog(
        String m, String t, FSkinProp i, String init, List<String> o, boolean num) {
      if (o != null && !o.isEmpty()) return o.get(showOptionDialog(m, t, i, o, 0));
      Ask a = new Ask();
      a.msg = clean(m);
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
      a.msg = clean(m);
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
      return game.getRegisteredPlayers().indexOf(p);
    }

    String text(Card c) {
      StringBuilder s = new StringBuilder();
      String mc =
          c.getManaCost() == null || c.getManaCost().isNoCost() ? "" : " " + c.getManaCost();
      s.append(c.getName()).append(mc).append(" | ").append(c.getType());
      if (c.isCreature())
        s.append(" ").append(c.getNetPower()).append("/").append(c.getNetToughness());
      String o = c.getRules() == null ? "" : oracle(c.getRules());
      return s.append(" | ").append(o).toString();
    }

    void learn(Collection<Card> cs, StringBuilder b) {
      for (Card c : cs)
        if (sees(c)
            && (!c.isFaceDown() || c.getController() == me)
            && !c.isToken()
            && !c.isBasicLand()
            && seenText.add(c.getName())) b.append("  ").append(text(c)).append("\n");
    }

    String board() {
      StringBuilder s = new StringBuilder();
      PhaseHandler ph = game.getPhaseHandler();
      s.append("TURN ")
          .append(ph.getTurn())
          .append(" - active: P")
          .append(pi(ph.getPlayerTurn()))
          .append(" - ")
          .append(ph.getPhase() == null ? "pregame" : ph.getPhase().nameForUi)
          .append("\n");
      for (Player p : game.getRegisteredPlayers()) {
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
                .append(
                    p.getCommanderCast(c) > 0 ? " (tax " + 2 * p.getCommanderCast(c) + ")" : "");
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
      if (!game.getStack().isEmpty()) {
        s.append("STACK (top first):\n");
        Map<String, List<Integer>> g = new LinkedHashMap<>();
        for (SpellAbilityStackInstance si : game.getStack())
          g.computeIfAbsent(
                  "[P" + pi(si.getActivatingPlayer()) + "] " + copyText(si), k -> new ArrayList<>())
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
      Combat cb = game.getCombat();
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
                  .map(c ->
                      c.getName() + "#" + c.getId() + (c.isLand() ? "" : " " + c.getManaCost()))
                  .collect(Collectors.joining(", ")))
          .append("\n");
      return s.toString();
    }

    /**
     * Copies differ only by their card number, so leave it out and let the stack list group them.
     */
    static String copyText(SpellAbilityStackInstance si) {
      String t = clean(si.getStackDescription());
      Card c = si.getSourceCard();
      return c != null && c.isCopiedSpell()
          ? t.replace(c.getName() + " (" + c.getId() + ")", c.getName() + " (copy)")
          : t;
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
          new ZoneType[] {
            ZoneType.Hand, ZoneType.Command, ZoneType.Battlefield, ZoneType.Flashback
          }) for (Card c : me.getCardsIn(z)) r.add(c);
      for (Player p : game.getPlayers())
        if (p != me) for (Card c : p.getCardsIn(ZoneType.Battlefield)) r.add(c);
      for (Player p : game.getPlayers()) {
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
            new PlayerControllerAi(game, me, me.getOriginalLobbyPlayer()));
      } catch (RuntimeException e) {
      }
      return r[0];
    }

    /**
     * The card that forbids casting or activating this now, or null. The engine tests this only
     * after the costs are chosen. With X in the cost, a ban counts only if another X does not avoid
     * it.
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
        game.getCardsIn(ZoneType.STATIC_ABILITIES_SOURCE_ZONES).forEach(src::add);
        if (spell) src.add(as);
        for (Card c : src)
          for (StaticAbility st : c.getStaticAbilities())
            if (spell
                ? st.checkConditions(StaticAbilityMode.CantBeCast) && cantCast(st, sa, as)
                : st.checkConditions(StaticAbilityMode.CantBeActivated)
                    && StaticAbilityCantBeCast.applyCantBeActivatedAbility(st, sa, h, me))
              return c.getName();
      } catch (RuntimeException e) {
        log("BLOCKER CHECK FAILED for " + h.getName() + ": " + e);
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

    static String costOf(SpellAbility sa) {
      return sa.getPayCosts() == null
          ? ""
          : clean(sa.getPayCosts().toSimpleString())
              .replace("CARDNAME", "this")
              .replace("NICKNAME", "this");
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
      for (SpellAbilityStackInstance si : game.getStack())
        if (si.getActivatingPlayer() != me) m = Math.max(m, si.getId());
      return m;
    }

    /** Null if this priority should be passed without asking; otherwise the actions on offer. */
    List<Act> priorityActions() {
      PhaseHandler ph = game.getPhaseHandler();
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
      boolean mine = ph.getPlayerTurn() == me, empty = game.getStack().isEmpty();
      if (mode.equals("yield")
          && mine
          && empty
          && ph.getPhase() == PhaseType.MAIN1
          && modePhase != null
          && modePhase.isBefore(PhaseType.MAIN1)) mode = "";
      if (mode.equals("yield") && modeTurn != turn || mode.equals("resolve") && empty) mode = "";
      if (mode.equals("yield") && (empty || oppStackMax() <= stackMark)) return null;
      if (mode.equals("resolve") && oppStackMax() <= stackMark) return null;
      if (!empty && ignored.contains(key(game.getStack().peek()))) return null;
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
                              && costOf(x.sa).toLowerCase().contains("unblocked attacker"))))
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
      if (any
          && !main
          && Boolean.getBoolean("debugAsk")
          && a.stream().noneMatch(x -> !x.mana && x.can))
        System.out.println(
            "ASKED ONLY BECAUSE OF THE LOOSE TEST: P"
                + idx
                + " "
                + ph.getPhase()
                + " most="
                + most
                + " "
                + a.stream()
                    .filter(x -> !x.mana && x.no == null && couldPay(x.sa, most, cols))
                    .map(x -> x.sa.getHostCard().getName() + costOf(x.sa))
                    .toList());
      String key = keySpell();
      if (key != null && Talk.left() > 0 && keyAsked.add(turn + "|" + key)) any = true;
      Take tk = take;
      if (tk != null
          && tk.hits(this)
          && Take.cannot(this) == null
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
        if (game.getStack().isEmpty()) return null;
        SpellAbilityStackInstance si = game.getStack().peek();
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
     * A generous upper limit on the mana this player could make now. The engine's own estimate
     * misses some sources (for example "tap an untapped legendary creature"), so it must not decide
     * alone whether a player is asked.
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
          String c = costOf(x.sa).toLowerCase();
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
            new PlayerControllerAi(game, me, me.getOriginalLobbyPlayer()));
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
      Combat c = game.getCombat();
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
      List<GameLogEntry> le = game.getGameLog().getAllEntries();
      List<GameLogEntry> l = new ArrayList<>(le);
      Collections.sort(l, (x, y) -> 0);
      int n = l.size();
      if (n > logSeen) {
        String e =
            squash(
                chron(l).subList(Math.min(logSeen, n), n).stream()
                    .filter(g -> !g.message().startsWith(TALK))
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
        for (Player p : game.getRegisteredPlayers()) {
          p.getCardsIn(ZoneType.Command)
              .forEach(c -> {
                if (c.isCommander()) cs.add(c);
              });
          p.getCardsIn(ZoneType.Battlefield).forEach(cs::add);
        }
        for (SpellAbilityStackInstance si : game.getStack()) cs.add(si.getSourceCard());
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
                  ? (a.min == 0
                      ? "Answer with one number, or none.\n"
                      : "Answer with one number.\n")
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
            .append(game.getStack().peek().getSourceCard().getName())
            .append(
                " is a key card. You can talk to the table before you answer: mtg TOKEN say"
                    + " \"TEXT\", also with show= or draw (")
            .append(Talk.clock(Talk.left()))
            .append(" of talk left for this interaction).\n");
      if (in instanceof InputPassPriority && Talk.left() > 0 && Take.cannot(this) == null) {
        Take t = take;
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
                .map(x -> x.tok + " " + x.sa.getHostCard().getName() + " {" + costOf(x.sa) + "}")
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
                .map(x -> x.tok + " " + x.sa.getHostCard().getName() + " (" + shortMana(x.sa) + ")")
                .collect(Collectors.joining("; "));
        if (!m.isEmpty())
          s.append(
                  "  Mana abilities (usually not needed; costs are paid after you choose a spell):"
                      + " ")
              .append(m)
              .append("\n");
        s.append("  pass = pass priority once")
            .append(
                game.getStack().isEmpty()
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
                    + shortMana(ma.get(i))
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
            seen.add("s" + v.getId() + " " + clean(v.getText()));
        if (in instanceof InputLondonMulligan)
          me.getCardsIn(ZoneType.Hand).forEach(c -> seen.add("#" + c.getId() + " " + c.getName()));
        if (in instanceof InputAttack) {
          for (GameEntity g : game.getCombat().getDefenders())
            seen.add(
                g instanceof Player p
                    ? "p" + pi(p) + " attack " + p.getName() + " with the creatures you name next"
                    : "#"
                        + g.getId()
                        + " attack "
                        + g.getName()
                        + " with the creatures you name next");
          for (CardView c : sel.actionable())
            seen.add(
                "#" + c.getId() + " declare " + c.getCurrentState().getName() + " as attacker");
        }
        if (in instanceof InputBlock) {
          for (Card c : game.getCombat().getAttackers())
            seen.add("#" + c.getId() + " choose attacker " + c.getName() + " to block");
          for (CardView c : sel.actionable())
            seen.add("#" + c.getId() + " block with " + c.getCurrentState().getName());
        }
        if (!(in instanceof InputLondonMulligan
            || in instanceof InputAttack
            || in instanceof InputBlock))
          for (CardView c : sel.actionable()) seen.add("#" + c.getId() + " " + cv(c));
        for (Card c : offered(in))
          seen.add("#" + c.getId() + " " + c.getName() + " - " + clean(in.getActivateAction(c)));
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
                      .map(o -> o instanceof CardView c ? cv(c) : clean(o))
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
      int t = game.getPhaseHandler().getTurn();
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

    static List<GameLogEntry> chron(List<GameLogEntry> l) {
      return l;
    }

    int pidx(PlayerView p) {
      for (Player q : game.getRegisteredPlayers()) if (q.getId() == p.getId()) return pi(q);
      return -1;
    }

    Collection<Card> payCards() {
      LinkedHashSet<Card> r = new LinkedHashSet<>();
      for (ZoneType z :
          new ZoneType[] {ZoneType.Battlefield, ZoneType.Hand, ZoneType.Graveyard, ZoneType.Exile})
        me.getCardsIn(z).forEach(r::add);
      return r;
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

    String label(SpellAbility sa) {
      Card h = sa.getHostCard();
      String where =
          h.isInZone(ZoneType.Hand) || h.isInZone(ZoneType.Battlefield)
              ? ""
              : " [from " + (h.getZone() == null ? "?" : h.getZone().getZoneType()) + "]";
      if (sa.isLandAbility()) return "Play land " + h.getName() + where;
      String d = clean(sa.toString());
      if (d.length() > 260) d = d.substring(0, 260) + "...";
      return (sa.isSpell() ? "Cast " : "Activate ")
          + h.getName()
          + where
          + " {cost: "
          + costOf(sa)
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
        SpellAbilityStackInstance top = game.getStack().isEmpty() ? null : game.getStack().peek();
        if (top == null && (t.equals("resolve") || t.equals("ignore")))
          return seqLen > 1 ? null : "The stack is already empty. Use pass or yield to move on.";
        if (top == null && seqLen > 1 && t.equals("ok")) return null;
        if (top == null && seqLen > 1 && t.equals("pass"))
          return "Your sequence's pass was not used: the stack is already empty, so passing would"
              + " have moved to the next step. Send pass alone if you want that.";
        if (top == null
            && (t.equals("pass") || t.equals("ok"))
            && unseenResolve()
            && game.getPhaseHandler().getPlayerTurn() == me
            && (game.getPhaseHandler().getPhase() == PhaseType.MAIN1
                || game.getPhaseHandler().getPhase() == PhaseType.MAIN2))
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
            modePhase = game.getPhaseHandler().getPhase();
            modeTurn = game.getPhaseHandler().getTurn();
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
            if (t.equals("#" + c.getId() + ".m" + i)
                || ma.size() == 1 && t.equals("#" + c.getId())) {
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
          Player p = game.getRegisteredPlayers().get(Integer.parseInt(t.substring(1)));
          onEdt(() -> in.selectPlayer(p, null));
          return null;
        }
        if (t.matches("s\\d+")) {
          int id = Integer.parseInt(t.substring(1));
          for (SpellAbilityStackInstance si : game.getStack())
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
          for (Card x : game.getCardsInGame()) if (x.getId() == id) c = x;
          if (c == null) c = game.findById(id);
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
     * Runs one answer. "p3+" answers this prompt and every next prompt of the same kind; "any3"
     * picks three listed cards that are not being kept.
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
        Loop l = loop != null && loop.owner == this ? loop : null;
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
      Loop l = loop;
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
      while (over == null) {
        try {
          step();
        } catch (InterruptedException e) {
          return;
        } catch (Throwable t) {
          t.printStackTrace();
          log("HARNESS ERROR P" + idx + ": " + t);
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
      Loop l = loop;
      Game g = game;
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
          Loop lp = loop;
          if (lp != null && lp.passes(this)) {
            onEdt(pp::passPriority);
            while (!edt.isDone()) nap(1);
            return;
          }
          boolean looping = lp != null && lp.owner == this && !queue.isEmpty();
          acts =
              looping ? List.of() : !queue.isEmpty() && in == pubIn ? pubActs : priorityActions();
          if (acts == null) {
            onEdt(pp::passPriority);
            while (!edt.isDone()) Thread.sleep(1);
            return;
          }
        }
        if (prompt.contains("won the coin toss")) {
          onEdt(() -> input.selectPlayer(game.getRegisteredPlayers().get(0), null));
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
            && modeTurn == game.getPhaseHandler().getTurn()) {
          onEdt(input::selectButtonOK);
          waitDone();
          return;
        }
      } else if (a.ans.isDone()) {
        Thread.sleep(2);
        return;
      }
      if (loop != null && loop.owner == this) {
        if (loop.step(in)) return;
        if (in instanceof InputPassPriority && acts != null && acts.isEmpty()) {
          acts = priorityActions();
          if (acts == null) acts = acts();
        }
      } else if (!queue.isEmpty() && oppActs.get() != null && seqMark != oppCount()) {
        err =
            "An opponent acted, so the rest of your sequence was dropped: "
                + String.join(" ", queue);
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
      log("P" + idx + " ASKED (" + deckName + ")\n" + txt.indent(4));
      synchronized (mon) {
        published = txt;
        publishedAt = System.currentTimeMillis();
        mon.notifyAll();
        while (queue.isEmpty() && over == null) {
          mon.wait(1000);
          if (talk != null) publishedAt = System.currentTimeMillis();
          if (System.currentTimeMillis() - publishedAt > seatTimeoutMs) {
            timeouts++;
            log("P" + idx + " TIMED OUT; harness gave the default answer");
            note("You took too long, so the harness answered for you.");
            queue.add(fallback(in));
          }
        }
        published = null;
        seqMark = oppCount();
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

    final ThreadLocal<Object> oppActs = ThreadLocal.withInitial(Object::new);

    int oppCount() {
      int n = 0;
      for (int i = 0; i < castBy.length; i++) if (i != idx) n += castBy[i];
      return n;
    }

    String await(long ms) throws InterruptedException {
      long end = System.currentTimeMillis() + ms;
      synchronized (mon) {
        while (over == null) {
          if (talk != null) {
            if (talkMsg != null) return talkMsg;
          } else if (published != null) return talkHeard() + published;
          long w = end - System.currentTimeMillis();
          if (w <= 0)
            return "STILL WAITING for other players"
                + (talk != null ? " (a table conversation is going on)" : "")
                + ". Run wait again.\n";
          mon.wait(Math.min(w, 1000));
        }
        return talkHeard() + "GAME OVER\n" + over + "\n";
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
     * player has read any of their output. A shell that stays open sends the same name every time,
     * so a command only counts as chained if it comes right after the last reply.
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
        ownAtShell = ownCast[idx];
        ownWaiting = false;
        try {
          for (SpellAbilityStackInstance si : game.getStack())
            if (si.getActivatingPlayer() == me && !si.isTrigger()) ownWaiting = true;
        } catch (RuntimeException e) {
        }
      }
    }

    /**
     * True if a spell or ability of this player went on the stack during the current chained
     * command, so its outcome has not been read yet.
     */
    boolean unseenResolve() {
      return shell != null && (ownWaiting || ownCast[idx] > ownAtShell);
    }

    String act(List<String> toks) throws InterruptedException {
      if (over == null && talk != null)
        return "!! A table conversation is open, so the game is paused and your act was not used."
            + " Answer with: mtg TOKEN say ...\n"
            + await(540_000);
      if (over == null && sayShell != null && sayShell.equals(shell))
        return "!! Not used: this act came from the same command as your say, before you could read"
            + " the replies. Send it again in a new command.\n"
            + await(540_000);
      synchronized (mon) {
        if (over != null) return "GAME OVER\n" + over + "\n";
        if (published == null) return "It is not your decision right now. Run wait.\n";
        List<String> q;
        if (loop != null && loop.owner == this && !toks.isEmpty() && toks.get(0).equals("loop"))
          return "!! Your loop is still running and waits for an answer to this question. Answer"
              + " it, or send endloop first.\n";
        if (loop != null && !toks.isEmpty() && toks.get(0).equals("loop"))
          return "!! P"
              + loop.owner.idx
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
          loop = l;
        } else q = expand(toks);
        if (q.isEmpty()) return "Give at least one answer.\n";
        log("P" + idx + " ANSWERED " + String.join(" ", toks));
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

  static volatile Talk talk;
  static final Object TALKING = new Object();
  static final String TALK = "TALK ";
  static final long CAP_MS = Long.getLong("talkCapMs", 600_000L),
      REPLY_MS = Long.getLong("talkReplyMs", 180_000L);
  static final Map<String, Long> talkUsed = new ConcurrentHashMap<>();
  static volatile int stackNo = 0;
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

  /**
   * A conversation at the table. The game stands still while it is open, because the player who
   * opened it still owes the engine an answer. It goes in rounds: everyone who has heard something
   * new is asked once, replies are read out when the round is complete, and it ends when nobody
   * adds anything. All conversations about one interaction (one stack, from first spell to empty)
   * share CAP_MS; outside a stack, each turn has its own CAP_MS.
   */
  static class Talk {
    static class Offer {
      Take take; /* null for a draw */
      Seat by;
      boolean heard; /* read out to the table; before that nobody can vote on it */
      Set<Seat> need = new LinkedHashSet<>();
      Map<Seat, Boolean> votes = new LinkedHashMap<>();
      String what;
    }

    static final Map<String, Integer> offers = new HashMap<>();
    static final Set<String> shownText = new HashSet<>();
    final Seat opener;
    final String key;
    final long opened = System.currentTimeMillis(), deadline;
    final Map<Seat, Long> due = new LinkedHashMap<>();
    final Map<Seat, Integer> seen = new HashMap<>();
    final List<Seat> spoke = new ArrayList<>();
    final Set<Seat> gone = new HashSet<>();
    final List<Runnable> later = new ArrayList<>();
    Offer offer;

    Talk(Seat s) {
      opener = s;
      key = interaction();
      deadline = opened + left();
      seen.put(s, 0);
    }

    static String interaction() {
      try {
        return game.getStack().isEmpty()
            ? "turn " + game.getPhaseHandler().getTurn()
            : "stack " + stackNo;
      } catch (RuntimeException e) {
        return "turn 0";
      }
    }

    static long left() {
      Talk t = talk;
      return t != null
          ? Math.max(0, t.deadline - System.currentTimeMillis())
          : CAP_MS - talkUsed.getOrDefault(interaction(), 0L);
    }

    static String clock(long ms) {
      long s = Math.max(0, ms) / 1000;
      return String.format("%d:%02d", s / 60, s % 60);
    }

    static List<Seat> alive() {
      return SEATS.values().stream().filter(s -> s.me != null && s.me.isInGame()).toList();
    }

    static String who(Collection<Seat> l) {
      return l.stream()
          .sorted(Comparator.comparingInt(s -> s.idx))
          .map(s -> "P" + s.idx)
          .collect(Collectors.joining(", "));
    }

    static String say(Seat s, List<String> toks) throws InterruptedException {
      String bad;
      synchronized (TALKING) {
        bad = over != null ? null : reply(s, toks);
      }
      return (bad == null ? "" : "!! " + bad + "\n") + s.await(540_000);
    }

    /** Handles one say command. Returns what is wrong with it, or null. */
    static String reply(Seat s, List<String> toks) {
      List<Card> show = new ArrayList<>();
      String kind = "", text;
      List<String> words = new ArrayList<>();
      for (String t : toks) {
        String l = t.toLowerCase();
        if (l.startsWith("show=")) {
          String n = t.substring(5).trim();
          Card f = null;
          for (Card c : s.me.getCardsIn(ZoneType.Hand))
            if (!show.contains(c) && (c.getName().equalsIgnoreCase(n) || n.equals("#" + c.getId())))
              f = c;
          if (f == null)
            return "Nothing was said: you have no "
                + n
                + " in your hand to show. You may only claim to have it, in words.";
          show.add(f);
        } else if (l.startsWith("pact="))
          return "Nothing was said: there are no binding pacts under the tournament rules, because"
              + " a draw needs a yes from every player. You can still promise something in"
              + " words.";
        else if (l.matches("draw|takeback|agree|refuse|nothing|leave")) {
          if (!kind.isEmpty())
            return "Nothing was said: use only one of draw, takeback, agree, refuse, nothing and"
                + " leave.";
          kind = l;
        } else words.add(t);
      }
      if (!kind.isEmpty() && words.size() > 1)
        return "Nothing was said: put your words in one pair of double quotes, so that \""
            + kind
            + "\" in a sentence is not taken as a command. For example: say \"TEXT\" "
            + kind;
      text = clean(String.join(" ", words));
      if (text.length() > 1200) text = text.substring(0, 1200) + "...";
      Talk t = talk;
      if (!s.me.isInGame()) {
        if (t == null || !t.owes(s))
          return "You are out of the game, so you cannot take part in table talk. You only vote"
              + " when a draw is proposed.";
        if (!kind.equals("agree") && !kind.equals("refuse") && !kind.equals("nothing"))
          return "You are out of the game, so you only vote: say agree or say refuse.";
        text = "";
      }
      boolean quiet = kind.equals("nothing") || kind.equals("leave"),
          vote = kind.equals("agree") || kind.equals("refuse");
      if (show.isEmpty() && kind.isEmpty() && text.isEmpty())
        return "Say what? For example: mtg TOKEN say \"TEXT\", or say nothing.";
      if (t == null) {
        if (s.published == null)
          return "Nothing was said: you can speak when you have a decision, or when another player"
              + " has opened a conversation.";
        if (quiet || vote) return "No conversation is open, so there is nothing to answer.";
        if (left() <= 0)
          return "Nothing was said: the "
              + clock(CAP_MS)
              + " of talk for this interaction are used up. Make your decision now.";
        if (alive().size() < 2) return "Nobody is left to talk to.";
      } else if (vote && (t.offer == null || !t.offer.heard))
        return "Nothing was said: no proposal is waiting for a vote.";
      else if (vote && t.offer.by == s && kind.equals("agree"))
        return "It is your own proposal; your yes already counts.";
      else if (vote && !t.offer.need.contains(s))
        return "Nothing was said: only "
            + who(t.offer.need)
            + " can answer "
            + t.offer.what
            + ". You can still talk.";
      Offer o = null;
      if (kind.equals("draw") || kind.equals("takeback")) {
        if (t != null && t.offer != null)
          return "Nothing was said: "
              + (t.offer.heard
                  ? t.offer.what + " is still open. Vote on it first."
                  : t.offer.what
                      + " came in just before yours. You will hear it and can vote in the next"
                      + " round, so answer something else for now, or say nothing.");
        o = new Offer();
        o.by = s;
        o.votes.put(s, true);
        if (kind.equals("takeback")) {
          String no = Take.cannot(s);
          if (no == null && !((t == null ? s : t.opener).pubIn instanceof InputPassPriority))
            no = "a spell can be taken back only while the player who has to decide has priority";
          if (no != null) return "Nothing was said: " + no + ".";
          o.take = take;
          o.take.asked.add(s.idx);
          o.need.add(o.take.caster);
          o.what =
              "P" + s.idx + "'s request that P" + o.take.caster.idx + " take back " + o.take.card;
        } else {
          o.need.addAll(SEATS.values());
          o.what = "P" + s.idx + "'s proposal of a draw";
        }
        if (o.take == null && offers.merge(s.idx + "|" + interaction(), 1, Integer::sum) > 3)
          return "Nothing was said: you have already made 3 proposals during this interaction.";
      }
      if (t == null) {
        talk = t = new Talk(s);
        line(null, "P" + s.idx + " " + s.deckName + " opens a conversation (" + where() + ").");
      }
      Talk c = t;
      boolean counts = !show.isEmpty() || !text.isEmpty() || o != null || vote;
      List<String> out = new ArrayList<>();
      for (Card x : show)
        out.add(
            "P"
                + s.idx
                + " SHOWS "
                + x.getName()
                + " from their hand (the table confirms it is real)."
                + (shownText.add(x.getName()) ? " [" + s.text(x) + "]" : ""));
      if (!text.isEmpty()) out.add("P" + s.idx + " " + s.deckName + ": \"" + text + "\"");
      if (o != null && o.take != null) {
        c.offer = o;
        out.add(
            "P"
                + s.idx
                + " ASKS P"
                + o.take.caster.idx
                + " TO TAKE BACK "
                + o.take.card
                + ". Only P"
                + o.take.caster.idx
                + " decides.");
      } else if (o != null) {
        c.offer = o;
        out.add(
            "P"
                + s.idx
                + " PROPOSES A DRAW. It needs a yes from every player in the match, those knocked"
                + " out included: "
                + who(o.need.stream().filter(x -> x != s).toList())
                + ".");
      }
      if (vote) {
        c.offer.votes.put(s, kind.equals("agree"));
        out.add(
            "P"
                + s.idx
                + (kind.equals("agree") ? " AGREES to " : " REFUSES ")
                + c.offer.what
                + ".");
      }
      if (quiet
          && c.offer != null
          && c.offer.heard
          && c.offer.need.contains(s)
          && !c.offer.votes.containsKey(s)) {
        c.offer.votes.put(s, false);
        out.add("P" + s.idx + " does not take up " + c.offer.what + ".");
        counts = true;
      }
      if (kind.equals("leave")) c.gone.add(s);
      else if (!quiet) c.gone.remove(s);
      boolean n = counts;
      c.later.add(() -> {
        for (String x : out) line(s, x);
        if (n) c.spoke.add(s);
      });
      c.due.remove(s);
      synchronized (s.mon) {
        s.talkMsg = null;
      }
      if (c.due.isEmpty()) c.round();
      return null;
    }

    /**
     * Reads out the round that has just finished, settles the vote, and starts the next round or
     * ends the conversation. Call with TALKING held.
     */
    void round() {
      later.forEach(Runnable::run);
      later.clear();
      if (settle()) return;
      if (offer != null) offer.heard = true;
      for (Seat s : SEATS.values()) {
        int from = seen.getOrDefault(s, 0);
        boolean
            fresh =
                s.me.isInGame() && spoke.subList(from, spoke.size()).stream().anyMatch(x -> x != s),
            owes = owes(s);
        if (fresh && (!gone.contains(s) || owes) || owes && !s.me.isInGame())
          due.put(s, System.currentTimeMillis() + REPLY_MS);
      }
      if (due.isEmpty()) {
        close("nobody has more to say");
        return;
      }
      for (Seat s : due.keySet()) {
        seen.put(s, spoke.size());
        boolean owes = owes(s);
        String news;
        try {
          news = s.news(true).toString();
        } catch (RuntimeException e) {
          news = "";
        }
        synchronized (s.mon) {
          String m =
              news
                  + s.talkHeard()
                  + "--- TABLE TALK --- the game is paused; "
                  + clock(left())
                  + " left to talk about this interaction\n"
                  + (offer == null
                      ? ""
                      : offer.take != null
                          ? "Open request: "
                              + offer.what
                              + ".\n"
                              + (owes
                                  ? "  say agree \"TEXT\" | say refuse \"TEXT\" = your answer (TEXT"
                                      + " is optional). If you agree, "
                                      + offer.take.card
                                      + " and everything you paid for it come back to you and you"
                                      + " have priority again, as before you cast it. Everyone"
                                      + " still knows that you have it. You can do this once a turn"
                                      + " for each card. Talking without an answer leaves the"
                                      + " request open; say nothing counts as no.\n"
                                  : "")
                          : "Open vote: "
                              + offer.what
                              + ". Yes so far: "
                              + who(offer.votes.keySet())
                              + ".\n"
                              + (owes
                                  ? "  say agree \"TEXT\" | say refuse \"TEXT\" = your vote (TEXT"
                                      + " is optional); if everyone agrees the game ends now as a"
                                      + " draw. Talking without voting leaves your vote open; say"
                                      + " nothing counts as no.\n"
                                  : ""))
                  + (!s.me.isInGame()
                      ? "  You are out of the game, so you only vote. A draw gives you 1 point as"
                          + " well.\n"
                      : "  say \"TEXT\" = answer the table | add show=\"Card Name\" to show a card"
                          + " from your hand"
                          + (offer == null
                              ? " | add draw to propose a draw"
                                  + (Take.cannot(s) == null
                                          && opener.pubIn instanceof InputPassPriority
                                      ? " | add takeback to ask P"
                                          + take.caster.idx
                                          + " to take back "
                                          + take.card
                                      : "")
                              : "")
                          + " | say nothing = no reply | say leave = stay out of the rest\n");
          s.talkMsg = m;
          log("P" + s.idx + " ASKED TO TALK (" + s.deckName + ")\n" + m.indent(4));
          s.mon.notifyAll();
        }
      }
    }

    boolean owes(Seat s) {
      return offer != null && offer.heard && offer.need.contains(s) && !offer.votes.containsKey(s);
    }

    /** Closes the vote if it is decided. True if that also ended the conversation. */
    boolean settle() {
      Offer o = offer;
      if (o == null) return false;
      if (o.votes.containsValue(false)) {
        offer = null;
        line(
            null,
            "NO DEAL: "
                + o.what
                + " fails, because "
                + who(
                    o.votes.entrySet().stream()
                        .filter(e -> !e.getValue())
                        .map(Map.Entry::getKey)
                        .toList())
                + " did not agree. The game goes on.");
        return false;
      }
      if (!o.votes.keySet().containsAll(o.need)) return false;
      offer = null;
      if (o.take != null) {
        line(
            null,
            "TAKEN BACK: P"
                + o.take.caster.idx
                + " takes back "
                + o.take.card
                + ". The card and everything paid for it are returned.");
        talkUsed.merge(key, System.currentTimeMillis() - opened, Long::sum);
        line(
            null,
            "The conversation ends. P"
                + o.take.caster.idx
                + " has priority again, as before casting it.");
        undo = o.take;
        synchronized (opener.mon) {
          opener.published = null;
          opener.queue.clear();
          opener.queue.add(Seat.UNDO);
          opener.mon.notifyAll();
        }
        wake();
        return true;
      }
      line(null, "DRAW: every player agreed.");
      finish(
          "Draw by agreement", "All four players agreed to a draw proposed by P" + o.by.idx + ".");
      wake();
      return true;
    }

    void close(String why) {
      if (offer != null) {
        line(null, "NO DEAL: " + offer.what + " lapses, because not everyone answered.");
        offer = null;
      }
      talkUsed.merge(key, System.currentTimeMillis() - opened, Long::sum);
      line(null, "The conversation ends (" + why + "). P" + opener.idx + " now has to decide.");
      if (Take.cannot(opener) != null)
        synchronized (opener.mon) {
          if (opener.published != null)
            opener.published = opener.published.replaceAll("(?m)^.*: say takeback \"TEXT\"\n", "");
        }
      wake();
    }

    void wake() {
      due.clear();
      talk = null;
      for (Seat s : SEATS.values())
        synchronized (s.mon) {
          s.talkMsg = null;
          s.mon.notifyAll();
        }
    }

    /** Ends silences and conversations that run out of time. */
    static void tick() {
      synchronized (TALKING) {
        Talk t = talk;
        if (t == null) return;
        if (over != null) {
          t.wake();
          return;
        }
        long now = System.currentTimeMillis();
        if (now >= t.deadline) {
          t.later.forEach(Runnable::run);
          t.later.clear();
          if (!t.settle()) t.close("the " + clock(CAP_MS) + " for this interaction are up");
          return;
        }
        List<Seat> late =
            t.due.entrySet().stream()
                .filter(e -> e.getValue() <= now)
                .map(Map.Entry::getKey)
                .toList();
        for (Seat s : late) {
          log("P" + s.idx + " did not answer the table in time; counted as saying nothing");
          // A knocked-out player only gains from a draw, and one that no longer answers must not
          // block it.
          if (talk == t) reply(s, List.of(s.me.isInGame() ? "nothing" : "agree"));
        }
      }
    }

    static String where() {
      try {
        PhaseHandler ph = game.getPhaseHandler();
        return "turn "
            + ph.getTurn()
            + ", "
            + (ph.getPhase() == null ? "pregame" : ph.getPhase().nameForUi)
            + (game.getStack().isEmpty()
                ? ""
                : ", " + game.getStack().peek().getSourceCard().getName() + " on the stack");
      } catch (RuntimeException e) {
        return "pregame";
      }
    }

    /** Says something out loud: to every other player, to the logs and to the public game log. */
    static void line(Seat from, String x) {
      for (Seat s : SEATS.values())
        if (s != from)
          synchronized (s.mon) {
            s.heard.add(x);
          }
      log(TALK + x);
      game.getGameLog().add(GameLogEntryType.INFORMATION, TALK + x);
      try {
        Files.writeString(
            out.resolve("talk.log"),
            (x.contains(" opens a conversation (") ? "\n" : "") + x + "\n",
            StandardOpenOption.CREATE,
            StandardOpenOption.APPEND);
      } catch (IOException e) {
        e.printStackTrace();
      }
    }
  }

  /**
   * One line per seat for the results. win is the winning seat, or -1 for a draw, which counts as a
   * draw for all four seats, those already knocked out included.
   */
  static String outcomes(int win) {
    return SEATS.values().stream()
        .map(s ->
            "OUTCOME P"
                + s.idx
                + " "
                + s.deckName
                + ": "
                + (s.idx == win ? "win" : win < 0 ? "draw" : "loss")
                + "\n")
        .collect(Collectors.joining());
  }

  /** Ends the game. Only the first result counts. */
  static synchronized void end(String result, String text) {
    if (over != null) return;
    summary = result;
    over = text;
  }

  /** Ends the game as a draw, unless the engine has already decided it. */
  static void finish(String how, String detail) {
    if (game.isGameOver()) return;
    int tn = game.getPhaseHandler().getTurn();
    String s =
        how
            + ". Turn "
            + (called != 0 ? Math.min(tn, finalTurn) : tn)
            + ".\n"
            + detail
            + "\n"
            + outcomes(-1);
    end(s, s);
  }

  /**
   * Time limit as in TopDeck's rules (MTRA 2.4): when time is called the active player finishes the
   * turn and there are no additional turns. If time is called in the end step, the next turn is the
   * final one. Without a winner by the end of the final turn, or 20 minutes after the call, it is a
   * draw.
   */
  static final long LIMIT_MS = Long.getLong("timeLimitMs", 80 * 60_000L),
      OVERTIME_MS = Long.getLong("overtimeMs", 20 * 60_000L);

  static long gameStart, called;
  static int finalTurn;

  static void clock() {
    Game g = game;
    if (over != null || g == null || g.isGameOver()) return;
    long now = System.currentTimeMillis();
    if (gameStart == 0) gameStart = now;
    int turn = g.getPhaseHandler().getTurn();
    if (called == 0 && now - gameStart >= LIMIT_MS) {
      called = now;
      PhaseType p = g.getPhaseHandler().getPhase();
      finalTurn =
          Math.max(1, turn + (p == PhaseType.END_OF_TURN || p == PhaseType.CLEANUP ? 1 : 0));
      synchronized (TALKING) {
        Talk.line(
            null,
            "TIME IS CALLED. "
                + (finalTurn == turn ? "This is the final turn" : "The next turn is the final turn")
                + ": there are no additional turns, extra turns included. If nobody has won when"
                + " turn "
                + finalTurn
                + " ends, the game is a draw.");
      }
    }
    if (called != 0 && (turn > finalTurn || now - called >= OVERTIME_MS))
      finish(
          "Draw by time limit",
          turn > finalTurn
              ? "Time was called and nobody won by the end of the final turn."
              : "Time was called and the final turn was not finished 20 minutes later.");
  }

  static volatile Take take, undo;
  static final Set<String> tookBack = ConcurrentHashMap.newKeySet();

  /**
   * The last spell cast, for as long as its caster can still take it back: it is on the stack with
   * nothing above it but triggers, nobody has cast or activated anything since, nothing has
   * resolved, and no library has changed. The game is restored in place from a snapshot made just
   * before the cast. If the caster tapped mana by hand for it, the snapshot is from before that.
   */
  static class Take {
    final Seat caster;
    final GameMemento before;
    final int si, cardId, turn;
    final String card, libs;
    final Set<Integer> asked = ConcurrentHashMap.newKeySet(),
        prompted = ConcurrentHashMap.newKeySet();
    final Map<Seat, Object[]> modes = new HashMap<>();

    Take(Seat s, Before b, SpellAbilityStackInstance i) {
      caster = s;
      before = b.m;
      libs = b.libs;
      si = i.getId();
      card = i.getSourceCard().getName();
      cardId = i.getSourceCard().getId();
      turn = game.getPhaseHandler().getTurn();
      for (Seat q : SEATS.values())
        modes.put(q, new Object[] {q.mode, q.modePhase, q.modeTurn, q.stackMark});
    }

    record Before(GameMemento m, String libs) {
      static Before now() {
        return new Before(GameMemento.capture(game), libraries());
      }
    }

    static String libraries() {
      StringBuilder b = new StringBuilder();
      for (Player p : game.getRegisteredPlayers()) {
        for (Card c : p.getCardsIn(ZoneType.Library)) b.append(c.getId()).append(',');
        b.append(';');
      }
      return b.toString();
    }

    /**
     * True if the spell targets this player, or a spell, ability or permanent of theirs. They are
     * then asked once even with nothing to cast, so that they can speak up.
     */
    boolean hits(Seat s) {
      try {
        for (SpellAbilityStackInstance i : game.getStack())
          if (i.getId() == si)
            for (TargetChoices t : i.getSpellAbility().getAllTargetChoices())
              for (GameObject o : t)
                if (o == s.me
                    || o instanceof Card c && c.getController() == s.me
                    || o instanceof SpellAbility a && a.getActivatingPlayer() == s.me) return true;
      } catch (RuntimeException e) {
      }
      return false;
    }

    /** Why this player cannot ask for the last spell to be taken back now, or null if they can. */
    static String cannot(Seat s) {
      Take t = take;
      if (t == null || loop != null)
        return "no spell can be taken back now. It must be the last thing anyone cast or activated,"
            + " and nothing may have resolved since";
      if (t.caster == s)
        return "it is your own spell. Another player has to ask you to take it back";
      if (!t.caster.me.isInGame()) return "its caster is out of the game";
      if (tookBack.contains(t.turn + "|" + t.cardId))
        return t.card + " was already taken back once this turn";
      if (t.asked.contains(s.idx))
        return "you have already asked for " + t.card + " to be taken back";
      try {
        boolean there = false;
        for (SpellAbilityStackInstance i : game.getStack()) {
          if (i.getId() == t.si) {
            there = true;
            break;
          }
          if (!i.isTrigger()) break;
        }
        if (!there) return "somebody has already responded to " + t.card;
        if (!libraries().equals(t.libs))
          return "a library has changed since " + t.card + " was cast";
      } catch (RuntimeException e) {
        return "the stack is changing";
      }
      return null;
    }

    /** Game thread. */
    void restore() {
      if (Boolean.getBoolean("checkTakeback")) {
        before.restore();
        log("TAKEBACK CHECK " + before.diff(GameMemento.capture(game)) + " " + before.problems);
      }
      long t0 = System.nanoTime();
      boolean ok =
          game.getUndoManager()
              .rollbackTo(game, new UndoManager.Mark(before, game.getGameLog().size()));
      long ms = (System.nanoTime() - t0) / 1_000_000;
      take = null;
      tookBack.add(turn + "|" + cardId);
      for (Seat q : SEATS.values()) {
        Object[] m = modes.get(q);
        q.keyAsked.removeIf(k -> k.endsWith("|" + card));
        if (q != caster) {
          q.mode = (String) m[0];
          q.modePhase = (PhaseType) m[1];
          q.modeTurn = (int) m[2];
          q.stackMark = (int) m[3];
        }
      }
      synchronized (caster.mon) {
        caster.queue.clear();
        caster.mode = "";
        caster.ignored.clear();
        caster.mustAsk = true;
      }
      log(
          (ok ? "" : "HARNESS ERROR: ")
              + "TAKEBACK of "
              + card
              + " by P"
              + caster.idx
              + (ok ? " restored in " : " was not clean, ")
              + ms
              + " ms");
    }
  }

  /**
   * The engine's own controller, plus a snapshot before each spell so that it can be taken back.
   */
  static class Ctl extends PlayerControllerHuman {
    static Take.Before tapped; // from before the mana abilities a player has just activated by hand

    Ctl(Game g, Player p, LobbyPlayer lp) {
      super(g, p, lp);
    }

    @Override
    public List<SpellAbility> chooseSpellAbilityToPlay() {
      List<SpellAbility> r = super.chooseSpellAbilityToPlay();
      Take u = undo;
      if (u != null) {
        undo = null;
        tapped = null;
        u.restore();
        return Collections.emptyList();
      }
      if (r == null) tapped = null;
      return r;
    }

    @Override
    public boolean playChosenSpellAbility(SpellAbility sa) {
      boolean mana = sa.isManaAbility(), spell = sa.isSpell() && loop == null;
      Take.Before b = null;
      if (!mana) take = null;
      try {
        if (mana
            ? tapped == null && loop == null
            : spell && (tapped == null || !tapped.libs.equals(Take.libraries())))
          b = Take.Before.now();
        else if (spell) b = tapped;
      } catch (RuntimeException e) {
        log("NO TAKEBACK SNAPSHOT: " + e);
      }
      if (mana) {
        if (b != null) tapped = b;
        return super.playChosenSpellAbility(sa);
      }
      int top = 0;
      for (SpellAbilityStackInstance i : game.getStack()) top = Math.max(top, i.getId());
      boolean ok = super.playChosenSpellAbility(sa);
      if (!ok) {
        for (Seat s : SEATS.values()) if (s.me == getPlayer()) s.notPlayed(sa);
        return false;
      }
      tapped = null;
      if (b != null)
        for (Seat s : SEATS.values())
          if (s.me == getPlayer())
            for (SpellAbilityStackInstance i : game.getStack())
              if (i.getId() > top
                  && i.isSpell()
                  && i.getActivatingPlayer() == s.me
                  && !i.getSourceCard().isCopiedSpell()) {
                take = new Take(s, b, i);
                break;
              }
      return true;
    }
  }

  static class Human extends LobbyPlayerHuman {
    Human(String n) {
      super(n);
    }

    @Override
    public Player createIngamePlayer(Game g, int id) {
      Player p = new Player(getName(), g, id);
      p.setFirstController(new Ctl(g, p, this));
      return p;
    }
  }

  static volatile Loop loop;
  static final Set<String> spentStops = ConcurrentHashMap.newKeySet();

  /**
   * A demonstrated loop. The owner's sequence is played twice for real, with everyone getting
   * priority as usual. Then each opponent agrees to the shortcut or names the repetition after
   * which they want to act (the choice the rules give them, CR 732.2). The rest is played by the
   * engine at full speed with the agreeing players passing, so the end position is always one the
   * engine really reached.
   */
  static class Loop {
    static final int MAX = 1000, SHOWN = 2;
    final Seat owner;
    int count, done, base = -1, mark;
    List<String> body;
    String goal;
    final Set<String> keep = new LinkedHashSet<>(), keepIds = new HashSet<>();
    final Map<Seat, Integer> votes = new ConcurrentHashMap<>();
    final Map<Seat, String> hands = new ConcurrentHashMap<>();
    volatile boolean run, ended;
    final Set<Seat> stoppers = ConcurrentHashMap.newKeySet();
    int goalStart, tries; /* a prompt can appear a moment before its choices do */
    Map<String, Integer> last;
    Map<String, Integer> d1, d2;
    long t0;

    Loop(Seat o) {
      owner = o;
    }

    /** COUNT [until GOAL] [keep NAME]... ANSWERS */
    String parse(List<String> t) {
      if (t.isEmpty() || !t.get(0).matches("\\d+"))
        return "Write loop COUNT, then optional until and keep, then the answers of one"
            + " repetition.";
      count = new java.math.BigInteger(t.get(0)).min(java.math.BigInteger.valueOf(MAX)).intValue();
      if (count <= SHOWN)
        return "A loop needs more than " + SHOWN + " repetitions. For fewer, just play it.";
      int i = 1;
      while (i + 1 < t.size() && (t.get(i).equals("until") || t.get(i).equals("keep"))) {
        if (t.get(i).equals("keep")) keep.add(t.get(i + 1).toLowerCase());
        else {
          if (goal != null) return "Use one until.";
          goal = t.get(i + 1);
        }
        i += 2;
      }
      if (goal != null && value() == null)
        return "Unknown goal '"
            + goal
            + "'. Use for example p2.library:0, p2.life:0, me.graveyard:60, mana:200, u:50,"
            + " storm:40 or 'hand:Card Name'.";
      if (goal != null && met()) return "The goal " + goal + " is already met.";
      body = Seat.times(t.subList(i, t.size()));
      if (body.isEmpty()) return "Give the answers of one repetition after the count.";
      for (String b : body)
        if (b.matches("x\\d+|loop|yield|ignore"))
          return "'" + b + "' cannot be used inside a loop.";
      java.util.regex.Matcher m =
          java.util.regex.Pattern.compile("#(\\d+)").matcher(String.join(" ", body));
      while (m.find()) keepIds.add(m.group(1));
      return null;
    }

    boolean kept(String opt) {
      String o = opt.toLowerCase();
      for (String k : keep)
        if (o.equals(k) || o.startsWith(k + " #") || o.startsWith(k + " (")) return true;
      java.util.regex.Matcher m = java.util.regex.Pattern.compile("#(\\d+)").matcher(opt);
      return m.find() && keepIds.contains(m.group(1));
    }

    List<String> first() {
      base = game.getStack().size();
      mark = acted();
      last = measure();
      Integer v = goal == null ? null : value();
      goalStart = v == null ? 0 : v;
      List<String> q = new ArrayList<>();
      for (int i = 0; i < SHOWN; i++) {
        q.addAll(body);
        q.add("\2");
      }
      return q;
    }

    int acted() {
      int n = 0;
      for (int i = 0; i < ownCast.length; i++) if (i != owner.idx) n += ownCast[i];
      return n;
    }

    // goals
    int target() {
      return Integer.parseInt(goal.substring(goal.lastIndexOf(':') + 1));
    }

    boolean named() {
      return goal.matches("(?i)(hand|graveyard|battlefield):\\D.*");
    }

    /**
     * Present value of what the goal counts; for a card goal, 1 if the card is there. Null if the
     * goal cannot be read.
     */
    Integer value() {
      try {
        String g = goal.toLowerCase();
        Player me = owner.me;
        if (named()) {
          String z = g.substring(0, g.indexOf(':')), n = g.substring(g.indexOf(':') + 1).trim();
          for (Card c :
              me.getCardsIn(
                  z.equals("hand")
                      ? ZoneType.Hand
                      : z.equals("graveyard") ? ZoneType.Graveyard : ZoneType.Battlefield))
            if (c.getName().equalsIgnoreCase(n)) return 1;
          return 0;
        }
        if (!g.matches("((p[0-3]|me)\\.(life|library|hand|graveyard)|mana|storm|[wubrgc]):\\d+"))
          return null;
        target();
        if (g.startsWith("mana")) return me.getManaPool().totalMana();
        if (g.startsWith("storm")) return game.getStack().getSpellsCastThisTurn().size();
        if (g.charAt(1) == ':')
          return me.getManaPool()
              .getAmountOfColor(
                  g.charAt(0) == 'c'
                      ? (byte) ManaAtom.COLORLESS
                      : MagicColor.fromName(g.substring(0, 1)));
        Player p = g.startsWith("me") ? me : game.getRegisteredPlayers().get(g.charAt(1) - '0');
        String w = g.substring(g.indexOf('.') + 1, g.indexOf(':'));
        return w.equals("life")
            ? p.getLife()
            : p.getCardsIn(
                    w.equals("library")
                        ? ZoneType.Library
                        : w.equals("hand") ? ZoneType.Hand : ZoneType.Graveyard)
                .size();
      } catch (RuntimeException e) {
        return null;
      }
    }

    boolean met() {
      if (goal == null) return false;
      Integer v = value();
      if (v == null) return true;
      if (named()) return v == 1;
      int t = target();
      return base < 0 ? v == t : goalStart < t ? v >= t : v <= t;
    }

    // what one repetition changes
    Map<String, Integer> measure() {
      Map<String, Integer> m = new LinkedHashMap<>();
      var mp = owner.me.getManaPool();
      for (byte c : ManaAtom.MANATYPES)
        m.put("floating " + MagicColor.toShortString(c), mp.getAmountOfColor(c));
      m.put("spells cast this turn", game.getStack().getSpellsCastThisTurn().size());
      for (Player p : game.getRegisteredPlayers()) {
        if (!p.isInGame()) continue;
        String n = "P" + owner.pi(p) + " ";
        m.put(n + "life", p.getLife());
        for (ZoneType z :
            new ZoneType[] {ZoneType.Library, ZoneType.Hand, ZoneType.Graveyard, ZoneType.Exile})
          m.put(n + z.name().toLowerCase(), p.getCardsIn(z).size());
        int per = 0, tap = 0, pow = 0, cnt = 0;
        for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
          per++;
          if (c.isTapped()) tap++;
          if (c.isCreature()) pow += c.getNetPower();
          for (var e : c.getCounters().entrySet()) cnt += e.getCount();
        }
        m.put(n + "permanents", per);
        m.put(n + "tapped permanents", tap);
        m.put(n + "total power", pow);
        m.put(n + "counters on permanents", cnt);
      }
      return m;
    }

    static Map<String, Integer> diff(Map<String, Integer> a, Map<String, Integer> b) {
      Map<String, Integer> r = new LinkedHashMap<>();
      b.forEach((k, v) -> {
        int d = v - a.getOrDefault(k, 0);
        if (d != 0) r.put(k, d);
      });
      return r;
    }

    static String say(Map<String, Integer> d) {
      return d.isEmpty()
          ? "nothing"
          : d.entrySet().stream()
              .map(e -> e.getKey() + " " + (e.getValue() > 0 ? "+" : "") + e.getValue())
              .collect(Collectors.joining(", "));
    }

    // votes
    /**
     * An agreeing player passes only until an opponent of the owner acts. Then everyone is asked.
     */
    boolean passes(Seat s) {
      return run
          && !ended
          && acted() == mark
          && s != owner
          && !stoppers.contains(s)
          && hand(s).equals(hands.get(s));
    }

    String hand(Seat s) {
      StringBuilder b = new StringBuilder();
      for (Card c : s.me.getCardsIn(ZoneType.Hand)) b.append(c.getId()).append(',');
      return b.toString();
    }

    String key() {
      return owner.idx + "|" + game.getPhaseHandler().getTurn() + "|" + String.join(" ", body);
    }

    /**
     * A player who stopped this loop, then passed, and still holds the same cards has nothing new
     * to stop it with, and is not asked again.
     */
    String spent(Seat s) {
      return s.idx + "|" + hand(s) + "|" + key();
    }

    void agree(Seat s, int k) {
      hands.put(s, hand(s));
      votes.put(s, k);
    }

    String words() {
      StringBuilder s = new StringBuilder();
      for (String t : body) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("#(\\d+)(.*)").matcher(t);
        Card c = null;
        if (m.matches())
          for (Card x : game.getCardsInGame()) if (x.getId() == Integer.parseInt(m.group(1))) c = x;
        s.append(s.length() > 0 ? ", " : "")
            .append(c != null && !c.isFaceDown() ? c.getName() : "")
            .append(c != null ? " " : "")
            .append(t);
      }
      return s.toString();
    }

    void propose() throws InterruptedException {
      String per =
          d1.equals(d2)
              ? "Each repetition changed: " + say(d2)
              : "First repetition changed: " + say(d1) + "\nSecond repetition changed: " + say(d2);
      for (Seat s : SEATS.values()) {
        if (s == owner || !s.me.isInGame()) continue;
        if (spentStops.contains(spent(s))) {
          agree(s, Integer.MAX_VALUE);
          s.note(
              "P"
                  + owner.idx
                  + " repeats the loop you stopped earlier this turn without acting, so you were"
                  + " not asked again.");
          continue;
        }
        Ask a = new Ask();
        a.text = true;
        a.opts = List.of();
        a.msg =
            "P"
                + owner.idx
                + " "
                + owner.me.getName()
                + " demonstrates a loop and proposes a shortcut.\nOne repetition: "
                + words()
                + "\nIt has now been done "
                + done
                + " times. "
                + per
                + "\nProposed: repeat it "
                + (goal == null
                    ? "to a total of " + count + " times."
                    : "until " + goal + ", at most " + count + " times in total.")
                + "\n"
                + "  agree = the loop runs to that point, and you pass priority throughout. You get"
                + " priority as usual afterwards.\n"
                + "  stop:K = the loop runs until it has been done K times in total (K is "
                + done
                + " or more; stop:"
                + done
                + " = now). You then get priority in the next repetition and are expected to"
                + " respond. If you do not, the loop ends there and you cannot stop it again this"
                + " turn with the same hand.";
        s.vote = a;
      }
      for (; ; ) {
        boolean open = false;
        for (Seat s : SEATS.values()) if (s.vote != null) open = true;
        if (!open || over != null) break;
        Thread.sleep(5);
      }
      int k = stopAt();
      String who =
          k == Integer.MAX_VALUE
              ? "everyone agreed"
              : votes.entrySet().stream()
                      .filter(e -> e.getValue() == k)
                      .map(e -> "P" + e.getKey().idx)
                      .collect(Collectors.joining(", "))
                  + " will act after repetition "
                  + k;
      log(
          "LOOP P"
              + owner.idx
              + " proposed "
              + (goal == null ? "" : "until " + goal + " ")
              + "max "
              + count
              + ": "
              + String.join(" ", body)
              + " | "
              + who);
      for (Seat s : SEATS.values()) s.note("LOOP by P" + owner.idx + ": " + who + ".");
      run = true;
      t0 = System.currentTimeMillis();
    }

    int stopAt() {
      return votes.values().stream().min(Integer::compare).orElse(Integer.MAX_VALUE);
    }

    /**
     * Runs the owner's side at one prompt. True if the prompt was dealt with; false hands it back
     * as an ordinary decision.
     */
    boolean step(Input in) throws InterruptedException {
      if (acted() != mark) return end("an opponent acted");
      if (owner.queue.isEmpty()) return end(null);
      String t = owner.queue.peek();
      boolean prio = owner.ask == null && in instanceof InputPassPriority;
      if (t.equals("\2")) {
        if (!prio) return pause(in, "your answers for one repetition do not cover this question");
        if (game.getStack().size() > base) {
          pass(in);
          return true;
        }
        owner.queue.poll();
        done++;
        Map<String, Integer> m = measure(), d = diff(last, m);
        last = m;
        if (done == 1) d1 = d;
        if (done == SHOWN) d2 = d;
        if (!run && done == SHOWN) {
          if (d1.isEmpty() && d2.isEmpty())
            return end("it changes nothing, so it is not a loop worth repeating");
          if (!met()) propose();
        }
        if (!stoppers.isEmpty()) {
          for (Seat s : stoppers) spentStops.add(spent(s));
          return end(
              stoppers.stream().map(s -> "P" + s.idx).sorted().collect(Collectors.joining(" and "))
                  + " stopped it here but did not act");
        }
        if (met()) return end("the goal " + goal + " is reached");
        if (done >= count) return end("all repetitions are done");
        if (run && done == stopAt())
          for (var e : votes.entrySet())
            if (e.getValue() == done) {
              stoppers.add(e.getKey());
              e.getKey().mode = "";
              e.getKey().ignored.clear();
            }
        if (run) {
          owner.queue.addAll(body);
          owner.queue.add("\2");
        }
        return true;
      }
      if (!prio || t.startsWith("\1") || t.endsWith("+")) return answer(in, t);
      boolean above = game.getStack().size() > base;
      switch (t) {
        case "pass":
        case "ok":
        case "none":
          owner.queue.poll();
          if (above) pass(in);
          return true;
        case "resolve":
          if (above) pass(in);
          else owner.queue.poll();
          return true;
        default:
      }
      Seat.Act x = owner.find(t);
      if (x != null) {
        owner.queue.poll();
        owner.onEdt(() -> ((InputPassPriority) in).selectAbility(x.sa));
        owner.waitDone();
        owner.decisions++;
        if (owner.err != null) return end(owner.err);
        return true;
      }
      if (above) {
        pass(in);
        return true;
      }
      return end("'" + t + "' was not available");
    }

    boolean answer(Input in, String t) throws InterruptedException {
      owner.queue.poll();
      String e = owner.many(in, List.of(), t);
      if (e != null && tries++ < 100) {
        Thread.sleep(3);
        owner.queue.addFirst(t);
        return true;
      }
      tries = 0;
      if (e != null) {
        owner.queue.addFirst(t);
        return pause(
            in,
            "the next answer in your loop, "
                + t.replaceAll("\1.*", "")
                + ", does not fit this question");
      }
      owner.waitDone();
      owner.decisions++;
      if (owner.err != null) return end(owner.err);
      return true;
    }

    /**
     * A question the loop's answers do not cover, such as a land entering along the way: the owner
     * answers it and the loop goes on.
     */
    boolean pause(Input in, String why) throws InterruptedException {
      List<String> rest = new ArrayList<>(owner.queue);
      owner.queue.clear();
      owner.err =
          "LOOP paused in repetition "
              + (done + 1)
              + ": "
              + why
              + ". Answer it and the loop goes on, or send endloop to stop the loop here.";
      owner.publish(in, List.of());
      if (over != null) return true;
      if (owner.queue.peek().equals("endloop")) {
        owner.queue.clear();
        return !end("you ended it");
      }
      owner.queue.addAll(rest);
      return true;
    }

    void pass(Input in) throws InterruptedException {
      owner.onEdt(((InputPassPriority) in)::passPriority);
      owner.waitDone();
    }

    boolean end(String why) {
      ended = true;
      loop = null;
      owner.queue.clear();
      for (Seat s : SEATS.values()) s.vote = null;
      owner.err = null;
      owner.seqMark = owner.oppCount();
      String m =
          "LOOP by P"
              + owner.idx
              + " ended after "
              + done
              + " complete repetitions: "
              + (why == null ? "stopped" : why)
              + ".";
      for (Seat s : SEATS.values()) s.note(m);
      log(m + (run ? " (" + (System.currentTimeMillis() - t0) + " ms)" : ""));
      return false;
    }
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

  static final int[] castBy = new int[4], ownCast = new int[4];

  /** The thread that runs the game. It dies if the engine throws. */
  static volatile Thread gameThread;

  static class Watcher {
    @com.google.common.eventbus.Subscribe
    public void on(forge.game.event.GameEvent e) {
      if (gameThread == null && ThreadUtil.isGameThread()) gameThread = Thread.currentThread();
    }

    @com.google.common.eventbus.Subscribe
    public void on(GameEventSpellAbilityCast e) {
      try {
        SpellAbilityStackInstance si = game.getStack().peek();
        if (si != null) {
          if (game.getStack().size() <= 1) stackNo++;
          int w = game.getRegisteredPlayers().indexOf(si.getActivatingPlayer());
          castBy[w]++;
          if (!si.isTrigger()) {
            ownCast[w]++;
            take = null;
          }
        }
      } catch (RuntimeException x) {
      }
    }

    @com.google.common.eventbus.Subscribe
    public void on(GameEventSpellResolved e) {
      take = null;
    }
  }

  static Deck deck(Path f) throws IOException {
    Deck d = new Deck(f.getFileName().toString().replace(".txt", ""));
    DeckSection s = DeckSection.Main;
    for (String l : Files.readAllLines(f)) {
      l = l.trim();
      if (l.isEmpty() || l.startsWith("#")) continue;
      if (l.equals("[Commander]")) {
        s = DeckSection.Commander;
        continue;
      }
      if (l.equals("[Main]")) {
        s = DeckSection.Main;
        continue;
      }
      int n = Integer.parseInt(l.substring(0, l.indexOf(' ')));
      PaperCard c = FModel.getMagicDb().getCommonCards().getCard(l.substring(l.indexOf(' ') + 1));
      if (c == null) throw new IOException("Unknown card " + l);
      d.getOrCreate(s).add(c, n);
    }
    return d;
  }

  /** Arguments: port outDir decksDir deck:name:token x4 (seat order) */
  public static void main(String[] a) throws Exception {
    if (a.length == 4 && a[3].startsWith("@")) {
      Path sf = Path.of(a[3].substring(1));
      List<String> z = new ArrayList<>(List.of(a[0], a[1], a[2]));
      z.addAll(Files.readAllLines(sf));
      Files.delete(sf);
      a = z.toArray(new String[0]);
    }
    int port = Integer.parseInt(a[0]);
    out = Path.of(a[1]);
    Files.createDirectories(out);
    Path dd = Path.of(a[2]);
    if (System.getProperty("seatTimeoutMin") != null)
      seatTimeoutMs = Long.getLong("seatTimeoutMin") * 60_000L;
    if (System.getProperty("maxTurns") != null) maxTurns = Integer.getInteger("maxTurns");
    GuiBase.setInterface(new GuiDesktop());
    FModel.initialize(
        null,
        p -> {
          p.setPref(FPref.LOAD_CARD_SCRIPTS_LAZILY, true);
          p.setPref(FPref.UI_LANGUAGE, "en-US");
          p.setPref(FPref.UI_ENABLE_SOUNDS, false);
          p.setPref(FPref.UI_ENABLE_MUSIC, false);
          p.setPref(
              FPref.UI_UNDO_MODE, forge.localinstance.properties.ForgeConstants.UNDO_MODE_OFF);
          p.setPref(FPref.UI_RECORD_REPLAYS, false);
          p.setPref(FPref.UI_SELECT_FROM_CARD_DISPLAYS, false);
          p.setPref(FPref.UI_SHOW_ACTIONABLE_HIGHLIGHTS, true);
          p.setPref(FPref.UI_SHOW_AUTOTAP_PREVIEW, true);
          p.setPref(FPref.YIELD_AVAILABLE_ACTIONS_BUDGET_MS, "1");
          p.setPref(FPref.PLAYER_NAME, "table");
          return null;
        });
    List<RegisteredPlayer> ps = new ArrayList<>();
    Map<RegisteredPlayer, forge.gui.interfaces.IGuiGame> guis = new LinkedHashMap<>();
    int i = 0;
    for (int k = 3; k < a.length; k++) {
      String[] x = a[k].split(":");
      Seat s = new Seat(i++, x[1], x[2]);
      RegisteredPlayer rp =
          RegisteredPlayer.forCommander(
                  deck((x[0].startsWith("/") ? Path.of(x[0]) : dd.resolve(x[0] + ".txt"))))
              .setPlayer(new Human(x[1]));
      ps.add(rp);
      guis.put(rp, s);
      SEATS.put(x[2], s);
    }
    HostedMatch hm = new HostedMatch();
    GameRules r = new GameRules(GameType.Commander);
    r.setGamesPerMatch(1);
    r.setManaBurn(false);
    r.setAppliedVariants(EnumSet.of(GameType.Commander));
    CountDownLatch done = new CountDownLatch(1);
    hm.setEndGameHook(done::countDown);
    // For test positions only. Never set for real games.
    if (System.getProperty("devState") != null) {
      List<String> dl = Files.readAllLines(Path.of(System.getProperty("devState")));
      hm.setStartGameHook(() -> {
        GameState gs = new GameState();
        gs.parse(dl);
        gs.applyToGame(hm.getGame());
      });
    }
    HttpServer h =
        HttpServer.create(new InetSocketAddress(System.getProperty("bind", "127.0.0.1"), port), 0);
    h.setExecutor(Executors.newCachedThreadPool());
    h.createContext("/", MtgTable::http);
    h.start();
    // The game thread inherits its random source from this thread, so a seed set anywhere earlier
    // does not reach the game.
    FThreads.invokeInEdtLater(() -> {
      if (Long.getLong("seed") != null)
        forge.util.MyRandom.setRandom(new Random(Long.getLong("seed")));
      hm.startMatch(r, EnumSet.of(GameType.Commander), ps, guis, null);
      game = hm.getGame();
      game.subscribeToEvents(new Watcher());
      for (Seat s : SEATS.values()) {
        Thread t = new Thread(s::pump, "seat" + s.idx);
        t.setDaemon(true);
        t.start();
      }
    });
    System.out.println("table open");
    String fault = "";
    while (!done.await(100, TimeUnit.MILLISECONDS)) {
      try {
        Talk.tick();
        clock();
        if (over == null && game != null && game.getPhaseHandler().getTurn() > maxTurns)
          finish("Draw by turn limit", "The game reached the turn limit.");
      } catch (RuntimeException e) {
        if (!fault.equals("" + e)) {
          log("HARNESS ERROR in the table's clock: " + e);
          e.printStackTrace();
        }
        fault = "" + e;
      }
      if (over == null
          && gameThread != null
          && !gameThread.isAlive()
          && !done.await(1, TimeUnit.SECONDS)) {
        log("HARNESS ERROR: the engine stopped. The error is in stdout.txt.");
        String t =
            "Aborted by an engine error. Turn "
                + game.getPhaseHandler().getTurn()
                + ".\nThis game has no result. Tell the person who runs the league.\n";
        end(t, t);
      }
      if (over != null) break;
    }
    if (over == null) {
      GameOutcome o = game.getOutcome();
      StringBuilder s = new StringBuilder();
      if (o != null) {
        String wn =
            o.isDraw() || o.getWinningLobbyPlayer() == null
                ? null
                : o.getWinningLobbyPlayer().getName();
        int win = -1;
        for (Seat q : SEATS.values()) if (q.deckName.equals(wn)) win = q.idx;
        s.append(o.isDraw() ? "Draw." : "Winner: " + (wn == null ? "?" : wn))
            .append(" Turn ")
            .append(game.getPhaseHandler().getTurn())
            .append(".\n");
        for (String x : o.getOutcomeStrings()) s.append(x).append("\n");
        s.append(outcomes(o.isDraw() ? -1 : win));
      }
      List<GameLogEntry> gl = game.getGameLog().getAllEntries();
      int from = 0;
      for (int q = 0; q < gl.size(); q++) if (gl.get(q).type() == GameLogEntryType.TURN) from = q;
      String last = Seat.squash(gl.subList(from, gl.size()));
      end(
          s.toString(),
          s
              + "LAST TURN, public log:\n"
              + (last.length() > 14000 ? "  ...\n" + last.substring(last.length() - 14000) : last));
    }
    Files.write(
        out.resolve("game.log"),
        game.getGameLog().getAllEntries().stream()
            .map(e -> e.type() + ": " + clean(e.message()))
            .toList());
    StringBuilder st = new StringBuilder(summary).append("\n");
    for (Seat s : SEATS.values())
      st.append(
          "P"
              + s.idx
              + " "
              + s.deckName
              + ": decisions "
              + s.decisionNo
              + ", tokens executed "
              + s.decisions
              + ", timeouts "
              + s.timeouts
              + "\n");
    Files.writeString(out.resolve("result.txt"), st);
    log("GAME OVER " + st);
    System.out.println(st);
    Thread.sleep(Long.getLong("linger", 3600_000L));
    System.exit(0);
  }

  static void http(HttpExchange x) throws IOException {
    String resp;
    String[] p = x.getRequestURI().getPath().split("/", -1);
    String cmd = p.length > 2 ? p[2] : "";
    Seat s = SEATS.get(p[1]);
    try {
      String body = new String(x.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
      if (s == null) resp = "Unknown token.\n";
      else if (over == null && (game == null || s.me == null) && !cmd.equals("card")) {
        Thread.sleep(3000);
        resp = "STILL WAITING: the table is being set up. Run wait again.\n";
      } else
        resp =
            switch (cmd) {
              case "wait" -> s.await(540_000);
              case "act" -> {
                s.from(x.getRequestHeaders().getFirst("X-Shell"));
                yield s.act(
                    Arrays.stream(body.split("\n"))
                        .map(String::trim)
                        .filter(t -> !t.isEmpty())
                        .toList());
              }
              case "say" -> {
                s.sayShell = x.getRequestHeaders().getFirst("X-Shell");
                yield Talk.say(
                    s,
                    Arrays.stream(body.split("\n"))
                        .map(String::trim)
                        .filter(t -> !t.isEmpty())
                        .toList());
              }
              case "note" -> {
                log("P" + s.idx + " REASON: " + clean(body));
                yield "Noted (private).\n";
              }
              case "table" ->
                  over != null
                      ? s.await(0)
                      : s.published == null ? "Not your decision; run wait.\n" : s.board();
              case "card" -> {
                PaperCard c = FModel.getMagicDb().getCommonCards().getCard(body.trim());
                yield c == null
                    ? "No such card.\n"
                    : c.getName()
                        + " "
                        + c.getRules().getManaCost()
                        + " | "
                        + c.getRules().getType()
                        + " | "
                        + oracle(c.getRules())
                        + "\n";
              }
              default ->
                  "Unknown command \""
                      + cmd
                      + "\". Use wait, act, say, note, table or card after your token.\n";
            };
    } catch (Throwable t) {
      t.printStackTrace();
      resp = "Server error: " + t + "\n";
    }
    if (s != null && cmd.matches("wait|act|say")) s.replied = System.currentTimeMillis();
    byte[] b = resp.getBytes(StandardCharsets.UTF_8);
    x.sendResponseHeaders(200, b.length);
    x.getResponseBody().write(b);
    x.close();
  }
}
