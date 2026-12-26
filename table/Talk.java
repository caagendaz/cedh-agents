import forge.game.*;
import forge.game.card.*;
import forge.game.phase.*;
import forge.game.player.*;
import forge.game.zone.*;
import forge.gamemodes.match.input.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.stream.*;

/**
 * A conversation at the table. The game stands still while it is open, because the player who
 * opened it still owes the engine an answer. It goes in rounds: everyone who has heard something
 * new is asked once, replies are read out when the round is complete, and it ends when nobody adds
 * anything. All conversations about one interaction (one stack, from first spell to empty) share
 * CAP_MS; outside a stack, each player's turn has its own CAP_MS.
 *
 * <p>When one player answers another, the table itself opens the conversation and asks everyone at
 * once. The player whose priority it is then waits for the end of it.
 */
final class Talk {
  /** The conversation that is open now. */
  static volatile Talk current;

  /** Held for every change to a conversation. Take it before a seat's own lock. */
  static final Object LOCK = new Object();

  /** How table talk starts in the public game log. */
  static final String MARK = "TALK ";

  private static final long CAP_MS = Long.getLong("talkCapMs", 600_000L),
      REPLY_MS = Long.getLong("talkReplyMs", 180_000L);

  /** Talk time used so far, by interaction. */
  private static final Map<String, Long> used = new ConcurrentHashMap<>();

  static class Offer {
    Takeback take; /* null for a draw or a deal */
    String terms; /* of a deal, otherwise null */
    int until; /* the last turn of a deal */
    Seat by;
    boolean heard; /* read out to the table; before that nobody can vote on it */
    Set<Seat> need = new LinkedHashSet<>();
    Map<Seat, Boolean> votes = new LinkedHashMap<>();
    String what;
  }

  private static final int MAX_TEXT = 500;
  private int rounds;

  private static final Map<String, Integer> offers = new HashMap<>();
  private static final Set<String> shownText = new HashSet<>();
  private final Seat opener;
  private final String key;
  private final long opened = System.currentTimeMillis(), deadline;
  private final Map<Seat, Long> due = new LinkedHashMap<>();
  private final Map<Seat, Integer> seen = new HashMap<>();
  private final List<Seat> spoke = new ArrayList<>();
  private final Set<Seat> gone = new HashSet<>();
  private final List<Runnable> later = new ArrayList<>();
  private Offer offer;

  /** What happened, if the table opened this conversation because of a fight. */
  private String fight;

  /** Whether anyone has said something, read out or not. */
  private boolean said;

  /** The stack item that players who had passed were asked about again. */
  private static int reopened = -1;

  Talk(Seat s) {
    opener = s;
    key = interaction();
    deadline = opened + left();
    seen.put(s, 0);
  }

  private static String interaction() {
    try {
      return MtgTable.game.getStack().isEmpty()
          ? "turn " + PlayerTurn.now()
          : "stack " + StackWatch.stackNo;
    } catch (RuntimeException e) {
      return "turn 0";
    }
  }

  static long left() {
    Talk t = current;
    return t != null
        ? Math.max(0, t.deadline - System.currentTimeMillis())
        : CAP_MS - used.getOrDefault(interaction(), 0L);
  }

  static String formatTime(long ms) {
    long s = Math.max(0, ms) / 1000;
    return String.format("%d:%02d", s / 60, s % 60);
  }

  private static List<Seat> alive() {
    return MtgTable.SEATS.values().stream().filter(s -> s.me != null && s.me.isInGame()).toList();
  }

  static String who(Collection<Seat> l) {
    return l.stream()
        .sorted(Comparator.comparingInt(s -> s.idx))
        .map(s -> "P" + s.idx)
        .collect(Collectors.joining(", "));
  }

  static String say(Seat s, String code, List<String> toks, long waitMs)
      throws InterruptedException {
    String bad;
    synchronized (LOCK) {
      bad = GameEnd.over != null ? null : s.refuse(code);
      if (bad != null) return bad;
      bad = GameEnd.over != null ? null : reply(s, toks);
    }
    return (bad == null ? "" : "!! " + bad + "\n") + s.await(waitMs);
  }

  /** Handles one say command. Returns what is wrong with it, or null. */
  private static String reply(Seat s, List<String> toks) {
    List<Card> show = new ArrayList<>();
    String kind = "", text, partners = "", until = "";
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
      } else if (l.startsWith("text=")) words.add(t.substring(5)); // never a command
      else if (l.startsWith("pact="))
        return "Nothing was said: there are no binding pacts under the tournament rules, because"
            + " a draw needs a yes from every player. You can still promise something in"
            + " words, or offer a deal, which the table records but does not enforce: say"
            + " deal=p1 \"TERMS\".";
      else if (l.startsWith("until=")) until = l.substring(6);
      else if (l.startsWith("deal=")
          || l.matches("draw|takeback|agree|refuse|nothing|leave|resume")) {
        if (!kind.isEmpty())
          return "Nothing was said: use only one of draw, takeback, deal, agree, refuse, nothing"
              + ", leave and resume.";
        if (l.startsWith("deal=")) partners = l.substring(5);
        kind = l.startsWith("deal=") ? "deal" : l;
      } else words.add(t);
    }
    if (!kind.isEmpty() && words.size() > 1)
      return "Nothing was said: put your words in one pair of double quotes, so that \""
          + kind
          + "\" in a sentence is not taken as a command. For example: say \"TEXT\" "
          + kind;
    // Quotes and line breaks could make words look like lines of the table.
    text =
        CardText.clean(String.join(" ", words))
            .replace('"', '\'')
            .replaceAll("[\\p{Cc}\\p{Zl}\\p{Zp}]+", " ");
    // Count Unicode code points, not UTF-16 units; the ellipsis is part of the limit.
    if (text.codePointCount(0, text.length()) > MAX_TEXT)
      text = text.substring(0, text.offsetByCodePoints(0, MAX_TEXT - 1)) + "\u2026";
    Talk t = current;
    if (t != null && !t.due.containsKey(s))
      return "Nothing was said: it is not your turn to reply to the table.";
    if (kind.equals("resume")) {
      if (toks.size() != 1)
        return "Nothing was said: say resume takes no words, cards, or other arguments.";
      if (t == null || s != t.opener)
        return "Only the player whose engine decision is pending can resume gameplay.";
      if (!t.initialRepliesComplete())
        return "Everyone must have their first opportunity to reply before gameplay resumes.";
      if (t.offer != null)
        return "A formal proposal is still open. Finish the vote before resuming.";
      s.talkResumed = true;
      s.dropTalkHint();
      s.dropTakebackHint();
      t.readOut();
      t.close("P" + s.idx + " chose to resume gameplay");
      return null;
    }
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
      return "Say what? For example: say \"TEXT\", or say nothing.";
    if (t == null) {
      if (!s.deciding())
        return "Nothing was said: you can speak when you have a decision, or when another player"
            + " has opened a conversation.";
      if (quiet || vote) return "No conversation is open, so there is nothing to answer.";
      if (s.talkResumed)
        return "You resumed gameplay; make your pending decision before opening more talk.";
      if (left() <= 0)
        return "Nothing was said: the "
            + formatTime(CAP_MS)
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
    if (!until.isEmpty() && !kind.equals("deal"))
      return "Nothing was said: until= belongs to a deal, for example: say deal=p1 until="
          + (PlayerTurn.now().number() + Deal.USUAL)
          + " \"TERMS\".";
    if (kind.equals("draw") || kind.equals("takeback") || kind.equals("deal")) {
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
        String no = Takeback.whyNot(s);
        if (no == null && !(t == null ? s.pubIn instanceof InputPassPriority : t.hasPriority()))
          no = "a spell can be taken back only while the player who has to decide has priority";
        if (no != null) return "Nothing was said: " + no + ".";
        o.take = Takeback.last;
        o.take.asked.add(s.idx);
        o.need.add(o.take.caster);
        o.what =
            "P" + s.idx + "'s request that P" + o.take.caster.idx + " take back " + o.take.card;
      } else if (kind.equals("deal")) {
        String no = terms(o, partners, until, text);
        if (no != null) return "Nothing was said: " + no + ".";
      } else {
        o.need.addAll(MtgTable.SEATS.values());
        o.what = "P" + s.idx + "'s proposal of a draw";
      }
      if (o.take == null && offers.merge(s.idx + "|" + interaction(), 1, Integer::sum) > 3)
        return "Nothing was said: you have already made 3 proposals during this interaction.";
    }
    if (t == null) {
      current = t = new Talk(s);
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
              + (shownText.add(x.getName()) ? " [" + CardText.text(x) + "]" : ""));
    if (!text.isEmpty() && (o == null || o.terms == null))
      out.add("P" + s.idx + " " + s.deckName + ": \"" + text + "\"");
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
    } else if (o != null && o.terms != null) {
      c.offer = o;
      out.add(
          "P"
              + s.idx
              + " OFFERS "
              + who(o.need)
              + " A DEAL until the end of turn "
              + o.until
              + ": \""
              + o.terms
              + "\". Only "
              + who(o.need)
              + (o.need.size() == 1 ? " decides." : " decide, and all of them have to agree."));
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
          "P" + s.idx + (kind.equals("agree") ? " AGREES to " : " REFUSES ") + c.offer.what + ".");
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
    if (!text.isEmpty()
        || !show.isEmpty()
        || kind.equals("agree") && c.offer != null && c.offer.terms != null) s.passing.spoke();
    if (kind.equals("leave")) c.gone.add(s);
    else if (!quiet) c.gone.remove(s);
    boolean n = counts;
    c.said |= n;
    c.later.add(() -> {
      for (String x : out) line(s, x);
      if (n) c.spoke.add(s);
    });
    c.due.remove(s);
    s.clearTalk();
    if (c.due.isEmpty()) c.round();
    return null;
  }

  /** Fills in the offer of a deal. Returns what is wrong with it, or null. */
  private static String terms(Offer o, String partners, String until, String text) {
    int now = PlayerTurn.now().number();
    if (!partners.matches("p[0-3](,p[0-3])*"))
      return "name the players you offer the deal to, for example deal=p1 or deal=p1,p2";
    for (String p : partners.split(","))
      for (Seat s : MtgTable.SEATS.values()) if (p.equals("p" + s.idx)) o.need.add(s);
    if (o.need.contains(o.by)) return "you cannot offer a deal to yourself";
    if (o.need.stream().anyMatch(x -> !x.me.isInGame()))
      return "a player who is out of the game cannot make a deal";
    if (text.isEmpty()) return "a deal needs its terms in words";
    if (!until.isEmpty() && !until.matches("\\d{1,4}"))
      return "until= needs the number of a turn. This is turn " + now;
    o.until = until.isEmpty() ? now + Deal.USUAL : Integer.parseInt(until);
    if (o.until < now || o.until > now + Deal.MOST)
      return "a deal can last until turn " + (now + Deal.MOST) + " at most. This is turn " + now;
    o.terms = text;
    o.what = "P" + o.by.idx + "'s offer of a deal to " + who(o.need);
    return null;
  }

  /**
   * Reads out the round that has just finished, settles the vote, and starts the next round or ends
   * the conversation. Call with LOCK held.
   */
  private void round() {
    rounds++;
    readOut();
    if (settle()) return;
    if (offer != null) offer.heard = true;
    for (Seat s : MtgTable.SEATS.values()) {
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
    // The owner must have a chance to resume even if only other seats have fresh speech.
    if (initialRepliesComplete()
        && offer == null
        && !gone.contains(opener)
        && !due.containsKey(opener)) due.put(opener, System.currentTimeMillis() + REPLY_MS);
    ask("");
  }

  private boolean initialRepliesComplete() {
    // An ordinary conversation starts with the opener's message; a fight starts
    // with the simultaneous invitation to the table.
    return rounds >= (fight == null ? 2 : 1);
  }

  /** Reads out what was said in this round. A fight nobody talks about leaves no trace. */
  private void readOut() {
    if (fight != null && spoke.isEmpty() && said)
      line(null, fight + " This opens a conversation (" + where() + ").");
    later.forEach(Runnable::run);
    later.clear();
  }

  /** Whether the player who has to decide has priority. */
  private boolean hasPriority() {
    return fight != null || opener.pubIn instanceof InputPassPriority;
  }

  /**
   * Opens a conversation if there is a fight on the stack that somebody has not been asked about.
   * The answering player has priority first and may still hold it, so the next one opens it.
   * Returns null if there is nothing to talk about.
   */
  static Talk fight(Seat s) {
    synchronized (LOCK) {
      if (current != null || GameEnd.over != null) return null;
      PassPolicy.Fight f = PassPolicy.fight();
      if (f == null || f.by() == s.idx || left() <= 0) return null;
      List<Seat> l = alive().stream().filter(x -> x.passing.unasked(f)).toList();
      if (l.isEmpty()) return null;
      Talk t = new Talk(s);
      t.fight = f.text();
      current = t;
      for (Seat x : l) {
        x.passing.asked();
        if (Takeback.last != null) Takeback.last.prompted.add(x.idx);
        t.due.put(x, System.currentTimeMillis() + REPLY_MS);
      }
      t.ask(f.text() + " Everyone is asked now, before anyone passes.\n");
      return t;
    }
  }

  /** Asks everyone who is due. */
  private void ask(String why) {
    for (Seat s : due.keySet()) {
      seen.put(s, spoke.size());
      boolean owes = owes(s);
      String news;
      try {
        news = s.view.news(true).toString();
      } catch (RuntimeException e) {
        Transcript.checkFailed("the news for P" + s.idx, e);
        news = "";
      }
      s.askToTalk(
          news,
          "--- TABLE TALK --- the game is paused; "
              + formatTime(left())
              + " left to talk about this interaction. Answer within "
              + formatTime(Math.min(REPLY_MS, left()))
              + (s.me.isInGame()
                  ? ", or you count as saying nothing\n"
                  : ", or you count as agreeing\n")
              + why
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
                                  + " and everything you paid for it come back to you and you have"
                                  + " priority again, as before you cast it. Everyone still knows"
                                  + " that you have it. You can do this once in each player's turn"
                                  + " for each card. Talking without an answer leaves the request"
                                  + " open; say nothing counts as no.\n"
                              : "")
                      : offer.terms != null
                          ? "Open offer: "
                              + offer.what
                              + " until the end of turn "
                              + offer.until
                              + ": \""
                              + offer.terms
                              + "\"\n"
                              + (owes
                                  ? "  say agree \"TEXT\" | say refuse \"TEXT\" = your answer"
                                      + " (TEXT is optional). Nothing enforces a deal, so ask what"
                                      + " you lose if it is broken. For other terms, refuse and"
                                      + " then make your own offer. Talking without an answer"
                                      + " leaves the offer open; say nothing counts as no.\n"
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
                          ? " | add deal=pN until=TURN to offer PN a deal, with TEXT as its"
                              + " terms | add draw to propose a draw"
                              + (Takeback.whyNot(s) == null && hasPriority()
                                  ? " | add takeback to ask P"
                                      + Takeback.last.caster.idx
                                      + " to take back "
                                      + Takeback.last.card
                                  : "")
                          : "")
                      + " | say nothing = no reply | say leave = stay out of the rest"
                      + (s == opener && initialRepliesComplete() && offer == null
                          ? " | say resume = end optional discussion and return to gameplay"
                          : "")
                      + "\n  Each message is limited to 500 characters.\n"));
    }
  }

  private boolean owes(Seat s) {
    return offer != null && offer.heard && offer.need.contains(s) && !offer.votes.containsKey(s);
  }

  /** Closes the vote if it is decided. True if that also ended the conversation. */
  private boolean settle() {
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
    if (o.terms != null) {
      Set<Seat> parties = new LinkedHashSet<>(o.need);
      parties.add(o.by);
      Deal.made(parties, o.terms, o.until);
      return false;
    }
    if (o.take != null) {
      line(
          null,
          "TAKEN BACK: P"
              + o.take.caster.idx
              + " takes back "
              + o.take.card
              + ". The card and everything paid for it are returned.");
      used.merge(key, System.currentTimeMillis() - opened, Long::sum);
      line(
          null,
          "The conversation ends. P"
              + o.take.caster.idx
              + " has priority again, as before casting it.");
      Takeback.agreed = o.take;
      opener.cancelDecision();
      wake();
      return true;
    }
    line(null, "DRAW: every player agreed.");
    GameEnd.draw(
        "Draw by agreement", "All four players agreed to a draw proposed by P" + o.by.idx + ".");
    wake();
    return true;
  }

  void close(String why) {
    if (offer != null) {
      line(null, "NO DEAL: " + offer.what + " lapses, because not everyone answered.");
      offer = null;
    }
    long duration = System.currentTimeMillis() - opened;
    used.merge(key, duration, Long::sum);
    if (!spoke.isEmpty())
      line(
          null,
          "The conversation ends ("
              + why
              + "). "
              + (fight != null ? "The game goes on." : "P" + opener.idx + " now has to decide."));
    boolean timeUp = left() <= 0;
    if (timeUp || Takeback.whyNot(opener) != null) opener.dropTakebackHint();
    if (timeUp) opener.dropTalkHint();
    if (fight == null && !spoke.isEmpty()) reopen();
    wake();
  }

  /**
   * After talk about something on the stack, players who had already passed on it can act on it
   * once more. The engine then goes round the table again, starting with the player who decides
   * now.
   */
  private void reopen() {
    int top = PassPolicy.top();
    PhaseHandler ph = MtgTable.game.getPhaseHandler();
    if (top < 0
        || top == reopened
        || Loop.current != null
        || !hasPriority()
        || ph.getPriorityPlayer() != opener.me) return;
    Player caster = MtgTable.game.getStack().peek().getActivatingPlayer();
    List<Seat> l = alive().stream().filter(s -> s != opener && s.passing.hasPassedOn(top)).toList();
    if (l.stream().allMatch(s -> s.me == caster)) return;
    reopened = top;
    ph.setPriority(opener.me);
    for (Seat s : l) s.passing.askAgain();
  }

  private void wake() {
    Transcript.log(
        "PACE talk owner=P"
            + opener.idx
            + " wall_ms="
            + (System.currentTimeMillis() - opened)
            + " rounds="
            + rounds);
    due.clear();
    current = null;
    for (Seat s : MtgTable.SEATS.values()) s.endTalk();
  }

  /** Ends silences and conversations that run out of time. */
  static void tick() {
    synchronized (LOCK) {
      Talk t = current;
      if (t == null) return;
      if (GameEnd.over != null) {
        t.wake();
        return;
      }
      long now = System.currentTimeMillis();
      if (now >= t.deadline) {
        t.readOut();
        if (!t.settle()) t.close("the " + formatTime(CAP_MS) + " for this interaction are up");
        return;
      }
      List<Seat> late =
          t.due.entrySet().stream()
              .filter(e -> e.getValue() <= now)
              .map(Map.Entry::getKey)
              .toList();
      for (Seat s : late) {
        if (current != t || t.due.getOrDefault(s, Long.MAX_VALUE) > now) continue;
        Transcript.log(
            "P" + s.idx + " did not answer the table in time; counted as saying nothing");
        // A knocked-out player only gains from a draw, and one that no longer answers must not
        // block it.
        reply(s, List.of(s.me.isInGame() ? "nothing" : "agree"));
      }
    }
  }

  private static String where() {
    try {
      PhaseHandler ph = MtgTable.game.getPhaseHandler();
      if (ph.getPhase() == null) return "pregame";
      return "P"
          + MtgTable.seatOf(ph.getPlayerTurn())
          + "'s turn "
          + PlayerTurn.now().number()
          + ", "
          + ph.getPhase().nameForUi
          + (MtgTable.game.getStack().isEmpty()
              ? ""
              : ", " + MtgTable.game.getStack().peek().getSourceCard().getName() + " on the stack");
    } catch (RuntimeException e) {
      return "pregame";
    }
  }

  /** Says something out loud: to every other player, to the logs and to the public game log. */
  static void line(Seat from, String x) {
    for (Seat s : MtgTable.SEATS.values()) if (s != from) s.hear(x);
    Transcript.log(MARK + x);
    MtgTable.game.getGameLog().add(GameLogEntryType.INFORMATION, MARK + x);
    try {
      Files.writeString(
          Transcript.out.resolve("talk.log"),
          (x.contains(" opens a conversation (") ? "\n" : "") + x + "\n",
          StandardOpenOption.CREATE,
          StandardOpenOption.APPEND);
    } catch (IOException e) {
      e.printStackTrace();
    }
  }
}
