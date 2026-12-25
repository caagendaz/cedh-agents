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
}
