import forge.game.ability.*;
import forge.game.card.*;
import forge.game.player.*;
import forge.game.spellability.*;
import forge.game.trigger.*;
import forge.game.zone.*;
import java.util.*;

/** Which permanents of one player an item on the stack is about. */
final class Reach {
  private Reach() {}

  /**
   * Those it targets, and those it would destroy, damage, move, shrink or take without a target.
   */
  static Set<Card> hits(SpellAbilityStackInstance si, Player p) {
    Set<Card> r = new LinkedHashSet<>();
    CardCollectionView own = p.getCardsIn(ZoneType.Battlefield);
    for (SpellAbility sa : parts(si)) {
      if (sa.usesTargeting()) for (Card c : own) if (sa.getTargets().contains(c)) r.add(c);
      String all = wiped(sa);
      if (all != null && reaches(sa, p))
        for (Card c : AbilityUtils.filterListByType(own, all, sa)) r.add(c);
    }
    return r;
  }

  /** Those it counts as it resolves, such as artifacts for Dockside Extortionist. */
  static Set<Card> counts(SpellAbilityStackInstance si, Player p) {
    Set<Card> r = new LinkedHashSet<>();
    CardCollectionView own = p.getCardsIn(ZoneType.Battlefield);
    for (SpellAbility sa : parts(si))
      for (Map.Entry<String, String> e : sa.getMapParams().entrySet()) {
        if (e.getKey().startsWith("Target")) continue; // counted when it was cast
        String n = sa.getSVar(e.getValue().replaceFirst("^[+-]", ""));
        if (n.startsWith("Count$Valid "))
          for (Card c :
              AbilityUtils.filterListByType(
                  own, n.substring("Count$Valid ".length()).split("[/$]")[0], sa)) r.add(c);
      }
    return r;
  }

  /** The item and what it does after that. */
  private static List<SpellAbility> parts(SpellAbilityStackInstance si) {
    List<SpellAbility> r = new ArrayList<>();
    SpellAbility sa = si.getSpellAbility();
    if (sa instanceof WrappedAbility w) sa = w.getWrappedAbility(); // a trigger
    for (; sa != null; sa = sa.getSubAbility()) r.add(sa);
    return r;
  }

  /** What a board wipe is for, in Forge's words such as Creature.OppCtrl, or null. */
  private static String wiped(SpellAbility sa) {
    if (sa.getApi() == null) return null;
    String each = sa.getParamOrDefault("Defined", "");
    return switch (sa.getApi()) {
      case DestroyAll, DamageAll, SacrificeAll -> sa.getParam("ValidCards");
      case PumpAll ->
          sa.getParamOrDefault("NumDef", "").startsWith("-") ? sa.getParam("ValidCards") : null;
      case ChangeZoneAll ->
          ZoneType.listValueOf(sa.getParam("Origin")).contains(ZoneType.Battlefield)
              ? sa.getParam("ChangeType")
              : null;
      case GainControl -> sa.getParam("AllValid");
      // with overload, as on Cyclonic Rift
      case Destroy, ChangeZone, DealDamage ->
          each.startsWith("Valid ") ? each.substring("Valid ".length()) : null;
      default -> null;
    };
  }

  /** False if the wipe is only for the permanents of other players. */
  private static boolean reaches(SpellAbility sa, Player p) {
    if (sa.usesTargeting() && sa.getTargets().isTargetingAnyPlayer())
      return sa.getTargets().contains(p);
    boolean named =
        (sa.getApi() == ApiType.ChangeZoneAll || sa.getApi() == ApiType.PumpAll)
            && sa.hasParam("Defined");
    return !named
        || AbilityUtils.getDefinedPlayers(sa.getHostCard(), sa.getParam("Defined"), sa).contains(p);
  }
}
