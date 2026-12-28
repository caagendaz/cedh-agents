import forge.game.event.*;
import forge.game.spellability.*;
import forge.util.*;

/** Listens to the engine: records each turn, and counts what each player puts on the stack. */
final class StackWatch {
  static volatile int stackNo = 0;

  /** By the number of the seat, so the first place is not used. */
  static final int[] castBy = new int[5], ownCast = new int[5];

  /** The thread that runs the game. It dies if the engine throws. */
  static volatile Thread gameThread;

  /** Spells, abilities and triggers that the other players have put on the stack so far. */
  static int othersPut(int seat) {
    int n = 0;
    for (int i = 0; i < castBy.length; i++) if (i != seat) n += castBy[i];
    return n;
  }

  /** The same without triggers: only what they chose to cast or activate. */
  static int othersActed(int seat) {
    int n = 0;
    for (int i = 0; i < ownCast.length; i++) if (i != seat) n += ownCast[i];
    return n;
  }

  @com.google.common.eventbus.Subscribe
  public void on(forge.game.event.GameEvent e) {
    if (gameThread == null && ThreadUtil.isGameThread()) gameThread = Thread.currentThread();
  }

  @com.google.common.eventbus.Subscribe
  public void on(GameEventTurnBegan e) {
    PlayerTurn.now(); // records it, so that none is missed
  }

  @com.google.common.eventbus.Subscribe
  public void on(GameEventSpellAbilityCast e) {
    try {
      SpellAbilityStackInstance si = MtgTable.game.getStack().peek();
      if (si != null) {
        if (MtgTable.game.getStack().size() <= 1) stackNo++;
        int w = MtgTable.seatOf(si.getActivatingPlayer());
        castBy[w]++;
        if (!si.isTrigger()) {
          ownCast[w]++;
          Takeback.last = null;
        }
      }
    } catch (RuntimeException x) {
      Transcript.checkFailed("who has put this on the stack", x);
    }
  }

  @com.google.common.eventbus.Subscribe
  public void on(GameEventSpellResolved e) {
    Takeback.last = null;
  }
}
