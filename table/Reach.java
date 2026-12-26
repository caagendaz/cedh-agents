import forge.game.ability.*;
import forge.game.card.*;
import forge.game.player.*;
import forge.game.replacement.*;
import forge.game.spellability.*;
import forge.game.trigger.*;
import forge.game.zone.*;
import java.util.*;

/**
 * What an item on the stack would do with the permanents of one player. gain: those from which its
 * owner profits as long as they are there, because it steals, copies or counts them, or pays for
 * each one it destroys, and those of which the player would have to sacrifice one. hit: the others
 * that it targets or wipes.
 */
record Reach(Set<Card> hit, Set<Card> gain) {
  private static final Set<ApiType> TAKES =
      EnumSet.of(
          ApiType.GainControl,
          ApiType.GainControlVariant,
          ApiType.ExchangeControl,
          ApiType.ExchangeControlVariant,
          ApiType.Clone,
          ApiType.CopyPermanent);

  static Reach of(SpellAbilityStackInstance si, Player p) {
    Reach r = new Reach(new HashSet<>(), new HashSet<>());
    CardCollectionView own = p.getCardsIn(ZoneType.Battlefield);
    List<SpellAbility> parts = parts(si);
    // such as Culling Ritual, which makes mana for each permanent it destroys
    boolean paid =
        parts.stream()
            .flatMap(sa -> amounts(sa).stream())
            .anyMatch(n -> n.startsWith("Remembered$Amount"));
    for (SpellAbility sa : parts) {
      boolean takes = TAKES.contains(sa.getApi());
      TargetChoices aim = sa.getTargets();
      for (Card c : own) if (aim.contains(c)) (takes ? r.gain : r.hit).add(c);
      String all = untargeted(sa);
      if (all != null && (!aim.isTargetingAnyPlayer() || aim.contains(p)))
        for (Card c : AbilityUtils.filterListByType(own, all, sa))
          (takes || paid ? r.gain : r.hit).add(c);
      if (sa.getApi() == ApiType.Sacrifice && sa.hasParam("SacValid") && !sa.hasParam("Optional"))
        if (aim.isTargetingAnyPlayer()
            ? aim.contains(p)
            : AbilityUtils.getDefinedPlayers(sa.getHostCard(), sa.getParam("Defined"), sa)
                .contains(p))
          for (Card c :
              AbilityUtils.filterListByType(own, sa.getParam("SacValid").replace(" & ", ","), sa))
            r.gain.add(c);
      if (sa.getApi() == ApiType.RepeatEach && sa.getSubAbility() != null)
        (sa.getSubAbility().getApi() == ApiType.SacrificeAll ? r.gain : r.hit)
            .addAll(chosen(sa, p, own));
      for (String n : amounts(sa))
        if (n.startsWith("Count$Valid ")) {
          String what = n.substring("Count$Valid ".length()).split("[/$]")[0];
          for (Card c : AbilityUtils.filterListByType(own, what, sa)) r.gain.add(c);
        }
    }
    return r;
  }

  /**
   * What could be chosen where a card first goes round the players to choose permanents and then
   * removes those, such as Flare of Malice. Until it resolves, nothing is chosen. The choice is
   * written for the player whose turn it is to choose, whom the card remembers.
   */
  private static Collection<Card> chosen(SpellAbility each, Player p, CardCollectionView own) {
    SpellAbility pick = each.getAdditionalAbility("RepeatSubAbility");
    String then = untargeted(each.getSubAbility());
    if (pick == null
        || pick.getApi() != ApiType.ChooseCard
        || !pick.hasParam("Choices")
        || then == null
        || !then.contains(".IsRemembered")) return List.of();
    Card host = each.getHostCard();
    if (host.isRemembered(p)
        || !AbilityUtils.getDefinedPlayers(host, each.getParam("RepeatPlayers"), each).contains(p))
      return List.of();
    host.addRemembered(p);
    try {
      return new ArrayList<>(AbilityUtils.filterListByType(own, pick.getParam("Choices"), pick));
    } finally {
      host.removeRemembered(p);
    }
  }

  /** What the item does, step by step, and what its card does as it enters, such as a clone's. */
  private static List<SpellAbility> parts(SpellAbilityStackInstance si) {
    SpellAbility root = si.getSpellAbility();
    if (root instanceof WrappedAbility w) root = w.getWrappedAbility(); // a trigger
    List<SpellAbility> starts = new ArrayList<>(List.of(root));
    if (si.isSpell() && si.getSourceCard().isPermanent())
      for (ReplacementEffect re : si.getSourceCard().getReplacementEffects())
        if (re.getMode() == ReplacementType.Moved
            && re.getParamOrDefault("ValidCard", "").startsWith("Card.Self")
            && "Battlefield".equals(re.getParam("Destination"))
            && re.ensureAbility() != null) {
          re.ensureAbility().setActivatingPlayer(si.getActivatingPlayer());
          starts.add(re.ensureAbility());
        }
    List<SpellAbility> r = new ArrayList<>();
    for (SpellAbility sa : starts) for (; sa != null; sa = sa.getSubAbility()) r.add(sa);
    return r;
  }

  /** The formulas behind its numbers. Those that limit its targets were used when it was cast. */
  private static List<String> amounts(SpellAbility sa) {
    return sa.getMapParams().entrySet().stream()
        .filter(e -> !e.getKey().startsWith("Target"))
        .map(e -> sa.getSVar(e.getValue().replaceFirst("^[+-]", "")))
        .toList();
  }

  /** What it reaches without a target, in Forge's words such as Creature.OppCtrl, or null. */
  private static String untargeted(SpellAbility sa) {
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
      case GainControl, GainControlVariant -> sa.getParam("AllValid");
      case Clone, CopyPermanent ->
          "Battlefield".equals(sa.getParamOrDefault("ChoiceZone", "Battlefield"))
              ? sa.getParam("Choices")
              : null;
      // with overload, as on Cyclonic Rift
      case Destroy, ChangeZone, DealDamage ->
          each.startsWith("Valid ") ? each.substring("Valid ".length()) : null;
      default -> null;
    };
  }
}
