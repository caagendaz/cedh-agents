import java.util.*;
import java.util.concurrent.*;

/** A question that blocks the engine until answered. */
final class Ask {
  String msg;
  List<String> opts;
  int min, max;
  boolean ordered, text, integer, yesNo;
  final CompletableFuture<List<Integer>> ans = new CompletableFuture<>();
  String textAns;

  /** The answer if the player gives none: the lowest number, or the first options. */
  List<Integer> defaults() {
    List<Integer> r = new ArrayList<>();
    if (integer) {
      r.add(min);
      return r;
    }
    for (int i = 0; i < min && i < opts.size(); i++) r.add(i);
    return r;
  }
}
