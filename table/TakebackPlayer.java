import forge.game.*;
import forge.game.player.*;
import forge.player.*;

/** A player whose spells can be taken back. */
final class TakebackPlayer extends LobbyPlayerHuman {
  TakebackPlayer(String n) {
    super(n);
  }

  @Override
  public Player createIngamePlayer(Game g, int id) {
    Player p = new Player(getName(), g, id);
    p.setFirstController(new TakebackController(g, p, this));
    return p;
  }
}
